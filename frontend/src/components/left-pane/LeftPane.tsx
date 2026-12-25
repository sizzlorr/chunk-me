import { FileText, Loader2, PanelLeftClose, Plus, UploadCloud } from "lucide-react";
import { useRef, useState, type ChangeEvent, type DragEvent } from "react";
import type { ConfigPreset, DocumentSummary, SessionRole } from "../../api/types";
import { getIndexDisplayName } from "../../utils/format";
import { ConfirmModal } from "../ui/ConfirmModal";
import { Tooltip } from "../ui/Tooltip";
import { DocumentInstructionsCard } from "./DocumentInstructionsCard";
import { DocumentSelector } from "./DocumentSelector";
import { HitlApprovalCard } from "./HitlApprovalCard";
import { IndexList } from "./IndexList";
import { ProfilerCard } from "./ProfilerCard";
import { useLeftPaneDocuments } from "./useLeftPaneDocuments";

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
  const [pendingConfirm, setPendingConfirm] = useState<PendingDeleteConfirm | null>(null);
  const [draggingFile, setDraggingFile] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);

  const docs = useLeftPaneDocuments({
    selectedDocumentId,
    onSelectDocument,
    onDocumentChange,
  });

  const { selectedDocument } = docs;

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
          <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Documents
          </h2>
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

      <div className="flex-1 space-y-4 overflow-y-auto p-3">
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

        {docs.loading && docs.documents.length === 0 ? (
          <div className="flex items-center gap-2 px-1 py-4 text-xs text-[var(--text-muted)]">
            <Loader2 className="h-4 w-4 animate-spin text-[var(--accent-primary)]" />
            <span>Loading documents...</span>
          </div>
        ) : (
          <DocumentSelector
            documents={docs.documents}
            selectedDocumentId={selectedDocumentId}
            uploading={docs.uploading}
            onTriggerUpload={() => fileInputRef.current?.click()}
            onSelect={onSelectDocument}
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

        {selectedDocument && (
          <div className="space-y-4 border-t border-[var(--border-subtle)] pt-4">
            {selectedDocument.features && (
              <ProfilerCard
                features={selectedDocument.features}
                recommendation={docs.activeRecommendation}
              />
            )}

            {selectedDocument.profiler_thread_id && (
              <HitlApprovalCard
                document={selectedDocument}
                recommendation={docs.activeRecommendation}
                approving={docs.approving}
                dismissing={docs.dismissingProfiler}
                providerAvailability={docs.providerAvailability}
                presets={chunkingPresets}
                authRole={authRole}
                onPresetsChanged={onPresetsChanged}
                onApprove={(cfg, name) => void docs.handleApprove(selectedDocument.id, cfg, name)}
                onCancel={() => void docs.handleDismissProfiler(selectedDocument.id)}
              />
            )}

            <IndexList
              document={selectedDocument}
              onIndexUpdated={docs.upsertIndexOnDocument}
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

            <DocumentInstructionsCard
              document={selectedDocument}
              onUpdated={docs.upsertDocument}
              onDemoInstructionsChange={onDemoInstructionsChange}
            />
          </div>
        )}
      </div>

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
