import {
  AlertCircle,
  Bot,
  FileText,
  Layers,
  Loader2,
  PanelLeftClose,
  Plus,
  ScrollText,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { apiClient } from "../../api/client";
import type { ConfigPreset, DocumentSummary, SessionRole } from "../../api/types";
import { getEffectiveDocumentInstructions } from "../../utils/docInstructions";
import { getIndexDisplayName } from "../../utils/format";
import { ConfirmModal } from "../ui/ConfirmModal";
import { SectionModal, SidepanelSectionButton } from "../ui/SectionModal";
import { Tooltip } from "../ui/Tooltip";
import { DocumentInstructionsCard } from "./DocumentInstructionsCard";
import { DocumentSelector } from "./DocumentSelector";
import { HitlApprovalCard } from "./HitlApprovalCard";
import { IndexList } from "./IndexList";
import {
  ProfilerCard,
  formatProfilerCompactSummary,
  formatTierLabel,
  resolveConfidenceTier,
  tierBadgeClasses,
} from "./ProfilerCard";
import { useLeftPaneDocuments } from "./useLeftPaneDocuments";

type LeftSectionKey = "documents" | "hitl" | "profiler" | "indexes" | "instructions" | null;

type PendingDeleteConfirm =
  | { kind: "document"; documentId: string; filename: string; indexCount: number }
  | {
      kind: "index";
      documentId: string;
      indexId: string;
      strategyLabel: string;
      chunkCount: number;
    };

interface LeftPaneProps {
  selectedDocumentId: string | null;
  onSelectDocument: (documentId: string | null) => void;
  onDocumentChange?: (document: DocumentSummary | null) => void;
  onDemoInstructionsChange?: () => void;
  onCollapse?: () => void;
  chunkingPresets?: ConfigPreset[];
  authRole?: SessionRole;
  onPresetsChanged?: () => void;
}

export function LeftPane({
  selectedDocumentId,
  onSelectDocument,
  onDocumentChange,
  onDemoInstructionsChange,
  onCollapse,
  chunkingPresets = [],
  authRole = "demo",
  onPresetsChanged,
}: LeftPaneProps) {
  const [openSection, setOpenSection] = useState<LeftSectionKey>(null);
  const [instructionsTick, setInstructionsTick] = useState(0);
  const [pendingConfirm, setPendingConfirm] = useState<PendingDeleteConfirm | null>(null);
  const [draggingFile, setDraggingFile] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);

  const docs = useLeftPaneDocuments({
    selectedDocumentId,
    onSelectDocument,
    onDocumentChange,
  });

  const { selectedDocument, upsertIndexOnDocument } = docs;
  const upsertIndexRef = useRef(upsertIndexOnDocument);
  upsertIndexRef.current = upsertIndexOnDocument;

  // Lift active-index polling here so live progress updates on the button badge while popup is closed.
  const activeJobIdsKey = (selectedDocument?.indexes ?? [])
    .filter((idx) => idx.status === "pending" || idx.status === "running")
    .map((idx) => idx.id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!activeJobIdsKey) {
      return;
    }
    const activeIds = activeJobIdsKey.split(",");
    let cancelled = false;
    let timerId: number | undefined;

    const pollOnce = async () => {
      await Promise.all(
        activeIds.map(async (id) => {
          try {
            const latest = await apiClient.getIndexStatus(id);
            if (!cancelled) {
              upsertIndexRef.current(latest);
            }
          } catch {
            // Keep polling silently on transient blips.
          }
        })
      );
      if (!cancelled) {
        timerId = window.setTimeout(() => {
          void pollOnce();
        }, 2000);
      }
    };

    timerId = window.setTimeout(() => {
      void pollOnce();
    }, 2000);

    return () => {
      cancelled = true;
      if (timerId !== undefined) {
        window.clearTimeout(timerId);
      }
    };
  }, [activeJobIdsKey]);

  const effectiveInstructions = useMemo(() => {
    void instructionsTick;
    return selectedDocument ? getEffectiveDocumentInstructions(selectedDocument) : "";
  }, [selectedDocument, instructionsTick]);

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    docs.validateAndUpload(event.target.files?.[0]);
    event.target.value = "";
  }

  function hasFilesPayload(event: DragEvent<HTMLElement>): boolean {
    return Array.from(event.dataTransfer.types).includes("Files");
  }

  function handleDragEnter(event: DragEvent<HTMLElement>) {
    if (!hasFilesPayload(event)) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current += 1;
    setDraggingFile(true);
  }

  function handleDragOver(event: DragEvent<HTMLElement>) {
    if (!hasFilesPayload(event)) {
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = docs.uploading ? "none" : "copy";
  }

  function handleDragLeave(event: DragEvent<HTMLElement>) {
    if (!hasFilesPayload(event)) {
      return;
    }
    dragDepthRef.current -= 1;
    if (dragDepthRef.current <= 0) {
      dragDepthRef.current = 0;
      setDraggingFile(false);
    }
  }

  function handleDrop(event: DragEvent<HTMLElement>) {
    if (!hasFilesPayload(event)) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current = 0;
    setDraggingFile(false);
    docs.validateAndUpload(event.dataTransfer.files[0]);
  }

  const anyAwaitingApproval = docs.documents.some((doc) => Boolean(doc.profiler_thread_id));
  const selectedReadyCount = selectedDocument
    ? selectedDocument.indexes.filter((idx) => idx.status === "ready").length
    : 0;
  const activeIndex = selectedDocument?.indexes.find(
    (idx) => idx.status === "pending" || idx.status === "running"
  );
  const failedIndexCount = selectedDocument
    ? selectedDocument.indexes.filter((idx) => idx.status === "failed").length
    : 0;

  const docsSummary =
    docs.loading && docs.documents.length === 0
      ? "Loading documents..."
      : selectedDocument
        ? `${selectedDocument.filename} · ${selectedReadyCount}/${selectedDocument.indexes.length} ready`
        : docs.documents.length > 0
          ? "Select a document"
          : "Upload a PDF, MD, or TXT";

  const indexesSummary = !selectedDocument
    ? ""
    : selectedDocument.indexes.length === 0
      ? selectedDocument.profiler_thread_id
        ? "Approve Profiler to start indexing"
        : "No indexes yet"
      : selectedDocument.indexes.map((idx) => getIndexDisplayName(idx)).join(" · ");

  const indexesBadge = !selectedDocument ? null : activeIndex ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-[var(--accent-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
      <Loader2 className="h-3 w-3 animate-spin" />
      <span className="font-mono tabular-nums">
        {activeIndex.total_chunks > 0
          ? `${activeIndex.embedded_chunks}/${activeIndex.total_chunks}`
          : "Indexing"}
      </span>
    </span>
  ) : failedIndexCount > 0 ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-[var(--status-danger-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--status-danger)]">
      <AlertCircle className="h-3 w-3" />
      <span className="font-mono tabular-nums">{failedIndexCount} failed</span>
    </span>
  ) : (
    <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
      {selectedReadyCount}/{selectedDocument.indexes.length}
    </span>
  );

  const profilerHeading = docs.activeRecommendation
    ? "Document structure & profiler"
    : "Document structure";
  const profilerTier = docs.activeRecommendation
    ? resolveConfidenceTier(docs.activeRecommendation)
    : null;
  const profilerBadge =
    docs.activeRecommendation && profilerTier ? (
      <span
        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${tierBadgeClasses(profilerTier)}`}
      >
        <Sparkles className="h-3 w-3 shrink-0" />
        <span>{formatTierLabel(profilerTier)}</span>
      </span>
    ) : null;

  const instructionsActive = effectiveInstructions.length > 0;
  const instructionsBadge = instructionsActive ? (
    <span className="rounded-full bg-[var(--accent-soft)] px-2 py-0.5 text-[11px] font-medium text-[var(--accent-primary)]">
      Active · <span className="font-mono tabular-nums">{effectiveInstructions.length}c</span>
    </span>
  ) : (
    <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 text-[11px] font-medium text-[var(--text-muted)]">
      Off
    </span>
  );

  return (
    <aside
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className="relative flex h-full flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-pane)] lg:border-r-0"
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,.md,.txt"
        onChange={handleFileChange}
        className="hidden"
      />

      {draggingFile && (
        <div className="pointer-events-none absolute inset-2 z-40 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-[var(--accent-primary)] bg-[var(--bg-pane)] p-6 text-center opacity-95 backdrop-blur-sm">
          <UploadCloud className="h-8 w-8 text-[var(--accent-primary)]" />
          <p className="text-sm font-semibold text-[var(--text-primary)]">Drop file to upload</p>
          <p className="text-xs text-[var(--text-muted)]">PDF, Markdown, or TXT · up to 10 MB</p>
        </div>
      )}

      <div className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-subtle)] px-3.5">
        <div className="flex items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-[var(--text-secondary)]" />
          <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">Sources</h2>
        </div>
        <div className="flex items-center gap-1">
          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content="Upload PDF, Markdown, or TXT (up to 10 MB)"
          >
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={docs.uploading}
              aria-label="Upload document"
              className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full bg-[var(--accent-soft)] text-[var(--accent-primary)] transition hover:opacity-85 disabled:cursor-wait disabled:opacity-50"
            >
              {docs.uploading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
            </button>
          </Tooltip>
          {onCollapse && (
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Hide Documents panel"
            >
              <button
                type="button"
                onClick={onCollapse}
                aria-label="Hide Documents panel"
                className="inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <PanelLeftClose className="h-3.5 w-3.5" />
              </button>
            </Tooltip>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-2.5 overflow-y-auto p-3">
        {docs.error && (
          <div
            role="alert"
            className="rounded-xl bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]"
          >
            {docs.error}
          </div>
        )}

        {docs.uploading && (
          <div className="flex items-center gap-2 rounded-xl bg-[var(--accent-soft)] px-3 py-2 text-xs text-[var(--accent-primary)]">
            <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
            <span>Parsing &amp; running Profiler Agent...</span>
          </div>
        )}

        <SidepanelSectionButton
          icon={<FileText className="h-4 w-4 text-[var(--accent-primary)]" />}
          title="Documents"
          active={openSection === "documents"}
          onClick={() => setOpenSection("documents")}
          badge={
            <span className="flex items-center gap-1.5">
              {anyAwaitingApproval && (
                <span
                  className="h-2 w-2 rounded-full bg-[var(--status-warning)]"
                  title="A document is awaiting Profiler approval"
                />
              )}
              <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
                {docs.documents.length}
              </span>
            </span>
          }
          summary={docsSummary}
        />

        {selectedDocument && (
          <div className="space-y-2.5 border-t border-[var(--border-subtle)] pt-3">
            <div className="px-1">
              <div className="text-[11px] font-medium text-[var(--text-muted)]">
                Selected document
              </div>
              <div
                className="truncate text-[13px] font-medium text-[var(--text-primary)]"
                title={selectedDocument.filename}
              >
                {selectedDocument.filename}
              </div>
            </div>

            {selectedDocument.profiler_thread_id && (
              <SidepanelSectionButton
                tone="warning"
                icon={<Sparkles className="h-4 w-4 text-[var(--status-warning)]" />}
                title="Human-in-the-loop approval"
                active={openSection === "hitl"}
                onClick={() => setOpenSection("hitl")}
                badge={
                  <span className="rounded-full bg-[var(--bg-pane)] px-2 py-0.5 text-[11px] font-medium text-[var(--status-warning)]">
                    Action
                  </span>
                }
                summary="Review Profiler config before indexing"
              />
            )}

            {selectedDocument.features && (
              <SidepanelSectionButton
                icon={<Bot className="h-4 w-4 text-[var(--side-b)]" />}
                title={profilerHeading}
                active={openSection === "profiler"}
                onClick={() => setOpenSection("profiler")}
                badge={profilerBadge}
                summary={
                  <span className="font-mono tabular-nums">
                    {formatProfilerCompactSummary(selectedDocument.features)}
                  </span>
                }
              />
            )}

            <SidepanelSectionButton
              icon={<Layers className="h-4 w-4 text-[var(--side-a)]" />}
              title="Indexed strategies"
              active={openSection === "indexes"}
              onClick={() => setOpenSection("indexes")}
              badge={indexesBadge}
              summary={indexesSummary}
            />

            <SidepanelSectionButton
              icon={<ScrollText className="h-4 w-4 text-[var(--text-muted)]" />}
              title="Document instructions"
              active={openSection === "instructions"}
              onClick={() => setOpenSection("instructions")}
              badge={instructionsBadge}
              summary={
                instructionsActive
                  ? effectiveInstructions
                  : "Add domain rules & formatting constraints"
              }
            />
          </div>
        )}
      </div>

      {/* Documents popup */}
      <SectionModal
        open={openSection === "documents"}
        title="Documents"
        subtitle="Switch active source or upload a new file (PDF, MD, TXT up to 10 MB)"
        icon={<FileText className="h-4 w-4 text-[var(--accent-primary)]" />}
        badge={
          <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-secondary)]">
            {docs.documents.length}
          </span>
        }
        maxWidth="max-w-xl"
        onClose={() => setOpenSection(null)}
        headerActions={
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={docs.uploading}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-soft)] px-3 py-1.5 text-xs font-medium text-[var(--accent-primary)] transition hover:opacity-85 disabled:cursor-wait disabled:opacity-50"
          >
            {docs.uploading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Plus className="h-3.5 w-3.5" />
            )}
            <span>Upload</span>
          </button>
        }
      >
        {docs.loading && docs.documents.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-xs text-[var(--text-muted)]">
            <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-primary)]" />
            <span>Loading documents...</span>
          </div>
        ) : (
          <DocumentSelector
            documents={docs.documents}
            selectedDocumentId={selectedDocumentId}
            uploading={docs.uploading}
            onTriggerUpload={() => fileInputRef.current?.click()}
            onSelect={(id) => {
              onSelectDocument(id);
              setOpenSection(null);
            }}
            onDelete={(id) => {
              const targetDoc = docs.documents.find((doc) => doc.id === id);
              if (!targetDoc) {
                return;
              }
              setPendingConfirm({
                kind: "document",
                documentId: targetDoc.id,
                filename: targetDoc.filename,
                indexCount: targetDoc.indexes.length,
              });
            }}
            deletingId={docs.deletingId}
          />
        )}
      </SectionModal>

      {/* HITL approval popup */}
      <SectionModal
        open={openSection === "hitl" && Boolean(selectedDocument?.profiler_thread_id)}
        title="Human-in-the-loop approval"
        subtitle={selectedDocument?.filename}
        icon={<Sparkles className="h-4 w-4 text-[var(--status-warning)]" />}
        maxWidth="max-w-xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedDocument && selectedDocument.profiler_thread_id && (
          <HitlApprovalCard
            document={selectedDocument}
            recommendation={docs.activeRecommendation}
            approving={docs.approving}
            dismissing={docs.dismissingProfiler}
            providerAvailability={docs.providerAvailability}
            presets={chunkingPresets}
            authRole={authRole}
            onPresetsChanged={onPresetsChanged}
            onApprove={async (cfg, name) => {
              await docs.handleApprove(selectedDocument.id, cfg, name);
              setOpenSection(null);
            }}
            onCancel={async () => {
              await docs.handleDismissProfiler(selectedDocument.id);
              setOpenSection(null);
            }}
          />
        )}
      </SectionModal>

      {/* Document structure & profiler popup */}
      <SectionModal
        open={openSection === "profiler" && Boolean(selectedDocument?.features)}
        title={profilerHeading}
        subtitle={selectedDocument?.filename}
        icon={<Bot className="h-4 w-4 text-[var(--side-b)]" />}
        maxWidth="max-w-xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedDocument?.features && (
          <ProfilerCard
            features={selectedDocument.features}
            recommendation={docs.activeRecommendation}
          />
        )}
      </SectionModal>

      {/* Indexed strategies popup */}
      <SectionModal
        open={openSection === "indexes" && Boolean(selectedDocument)}
        title="Indexed strategies"
        subtitle={selectedDocument?.filename}
        icon={<Layers className="h-4 w-4 text-[var(--side-a)]" />}
        badge={indexesBadge}
        maxWidth="max-w-2xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedDocument && (
          <IndexList
            document={selectedDocument}
            onAddStrategy={(cfg, name) => docs.handleAddStrategy(selectedDocument.id, cfg, name)}
            onRenameIndex={docs.handleRenameIndex}
            addingStrategy={docs.addingStrategy}
            onDeleteIndex={(indexId) => {
              const targetIdx = selectedDocument.indexes.find((idx) => idx.id === indexId);
              if (!targetIdx) {
                return;
              }
              setPendingConfirm({
                kind: "index",
                documentId: selectedDocument.id,
                indexId: targetIdx.id,
                strategyLabel: getIndexDisplayName(targetIdx),
                chunkCount: targetIdx.total_chunks,
              });
            }}
            deletingIndexId={docs.deletingIndexId}
            onRetryIndex={(indexId) => void docs.handleRetryIndex(indexId)}
            retryingIndexId={docs.retryingIndexId}
            providerAvailability={docs.providerAvailability}
            presets={chunkingPresets}
            authRole={authRole}
            onPresetsChanged={onPresetsChanged}
          />
        )}
      </SectionModal>

      {/* Document instructions popup */}
      <SectionModal
        open={openSection === "instructions" && Boolean(selectedDocument)}
        title="Document instructions"
        subtitle={selectedDocument?.filename}
        icon={<ScrollText className="h-4 w-4 text-[var(--text-muted)]" />}
        badge={
          selectedDocument?.is_demo && instructionsActive ? (
            <span className="rounded-full bg-[var(--status-warning-soft)] px-2 py-0.5 text-[10px] font-medium text-[var(--status-warning)]">
              Session-only (Demo doc)
            </span>
          ) : (
            instructionsBadge
          )
        }
        maxWidth="max-w-xl"
        onClose={() => setOpenSection(null)}
      >
        {selectedDocument && (
          <DocumentInstructionsCard
            document={selectedDocument}
            onUpdated={docs.upsertDocument}
            onDemoInstructionsChange={() => {
              setInstructionsTick((t) => t + 1);
              onDemoInstructionsChange?.();
            }}
          />
        )}
      </SectionModal>

      <ConfirmModal
        open={pendingConfirm !== null}
        title={
          pendingConfirm?.kind === "document"
            ? "Delete document?"
            : "Delete chunking strategy?"
        }
        description={
          pendingConfirm?.kind === "document"
            ? `This permanently deletes the uploaded document, all ${pendingConfirm.indexCount} chunking ${
                pendingConfirm.indexCount === 1 ? "strategy" : "strategies"
              }, and its Arena history. This cannot be undone.`
            : pendingConfirm?.kind === "index"
              ? `This permanently deletes the ${pendingConfirm.strategyLabel} index and its ${pendingConfirm.chunkCount} embedded chunks. You will need to re-index to use it again.`
              : ""
        }
        detail={
          pendingConfirm?.kind === "document"
            ? pendingConfirm.filename
            : pendingConfirm?.kind === "index"
              ? selectedDocument?.filename
              : undefined
        }
        confirmLabel={
          pendingConfirm?.kind === "document" ? "Delete Document" : "Delete Strategy"
        }
        confirming={docs.deletingId !== null || docs.deletingIndexId !== null}
        onCancel={() => setPendingConfirm(null)}
        onConfirm={async () => {
          if (!pendingConfirm) {
            return;
          }
          if (pendingConfirm.kind === "document") {
            await docs.handleDelete(pendingConfirm.documentId);
          } else {
            await docs.handleDeleteIndex(pendingConfirm.documentId, pendingConfirm.indexId);
          }
          setPendingConfirm(null);
        }}
      />
    </aside>
  );
}
