import { FileText, Loader2, PanelLeftClose, Plus, UploadCloud } from "lucide-react";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ChunkingConfig,
  ConfigPreset,
  DocumentSummary,
  IndexJobStatus,
  ProfilerRecommendation,
  SessionRole,
} from "../../api/types";
import { getIndexDisplayName } from "../../utils/format";
import { ConfirmModal } from "../ui/ConfirmModal";
import { Tooltip } from "../ui/Tooltip";
import { DocumentSelector } from "./DocumentSelector";
import { IndexList } from "./IndexList";
import { ProfilerCard } from "./ProfilerCard";
import { StrategyForm, type EmbeddingProviderAvailability } from "./StrategyForm";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".md", ".txt"];

const CLEAN_BASELINE_CHUNKING_CONFIG: ChunkingConfig = {
  strategy: "recursive",
  chunk_size: 512,
  chunk_overlap: 64,
  separators: ["\n\n", "\n", ". ", " ", ""],
  contextual_prefix: false,
  embedding_provider: "gemini",
  strip_headers_footers: false,
  normalize_dot_leaders: false,
  table_format: "markdown",
};

function formatStrategyLabel(strategy: ChunkingConfig["strategy"]): string {
  switch (strategy) {
    case "parent_child":
      return "Parent-Child";
    case "semantic":
      return "Semantic";
    case "recursive":
      return "Recursive";
    case "markdown":
      return "Markdown";
  }
}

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
  onCollapse?: () => void;
  chunkingPresets?: ConfigPreset[];
  authRole?: SessionRole;
  onPresetsChanged?: () => void;
}

export function LeftPane({
  selectedDocumentId,
  onSelectDocument,
  onDocumentChange,
  onCollapse,
  chunkingPresets = [],
  authRole = "demo",
  onPresetsChanged,
}: LeftPaneProps) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [approving, setApproving] = useState(false);
  const [addingStrategy, setAddingStrategy] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deletingIndexId, setDeletingIndexId] = useState<string | null>(null);
  const [retryingIndexId, setRetryingIndexId] = useState<string | null>(null);
  const [pendingConfirm, setPendingConfirm] = useState<PendingDeleteConfirm | null>(null);
  const [useAlternativeConfig, setUseAlternativeConfig] = useState(false);
  const [useCleanBaseline, setUseCleanBaseline] = useState(false);
  const [draggingFile, setDraggingFile] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recommendationsByDoc, setRecommendationsByDoc] = useState<
    Record<string, ProfilerRecommendation>
  >({});
  const [providerAvailability, setProviderAvailability] = useState<EmbeddingProviderAvailability>({
    gemini: true,
    openrouter: true,
  });
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);
  const selectedDocumentIdRef = useRef(selectedDocumentId);
  selectedDocumentIdRef.current = selectedDocumentId;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void apiClient
      .listDocuments()
      .then((list) => {
        if (cancelled) {
          return;
        }
        setDocuments(list);
        const currentId = selectedDocumentIdRef.current;
        if (list.length > 0 && (!currentId || !list.some((d) => d.id === currentId))) {
          const preferred = list.find((d) => !d.is_demo) ?? list[0];
          onSelectDocument(preferred.id);
        } else if (list.length === 0) {
          onSelectDocument(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.detail : "Failed to load workspace documents.");
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    void apiClient
      .listModels()
      .then((catalog) => {
        if (cancelled) {
          return;
        }
        setProviderAvailability({
          gemini: catalog.some((m) => m.provider === "gemini" && m.available),
          openrouter: catalog.some((m) => m.provider === "openrouter" && m.available),
        });
      })
      .catch(() => {
        // Keep optimistic defaults when model catalog is temporarily unreachable
      });

    return () => {
      cancelled = true;
    };
  }, [onSelectDocument]);

  async function handleUpload(file: File) {
    setUploading(true);
    setError(null);
    try {
      const result = await apiClient.uploadDocument(file);
      setDocuments((prev) => [result.document, ...prev]);
      setRecommendationsByDoc((prev) => ({
        ...prev,
        [result.document.id]: result.recommendation,
      }));
      onSelectDocument(result.document.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Document upload failed.");
    } finally {
      setUploading(false);
    }
  }

  function validateAndUpload(file: File | undefined) {
    if (!file || uploading) {
      return;
    }
    const lowerName = file.name.toLowerCase();
    const hasAllowedExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!hasAllowedExt) {
      setError("Unsupported file type. Upload a .pdf, .md, or .txt file.");
      return;
    }
    if (file.size === 0) {
      setError("Cannot upload an empty file.");
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setError("File exceeds the 10 MB upload limit.");
      return;
    }
    void handleUpload(file);
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    validateAndUpload(event.target.files?.[0]);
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
    event.dataTransfer.dropEffect = uploading ? "none" : "copy";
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
    validateAndUpload(event.dataTransfer.files[0]);
  }

  async function handleDelete(documentId: string) {
    setDeletingId(documentId);
    setError(null);
    try {
      await apiClient.deleteDocument(documentId);
      setDocuments((prev) => {
        const next = prev.filter((doc) => doc.id !== documentId);
        if (selectedDocumentId === documentId) {
          const preferred = next.find((doc) => !doc.is_demo) ?? next[0] ?? null;
          onSelectDocument(preferred ? preferred.id : null);
        }
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to delete document.");
    } finally {
      setDeletingId(null);
    }
  }

  const upsertIndexOnDocument = useCallback((updatedIndex: IndexJobStatus) => {
    setDocuments((prev) =>
      prev.map((doc) => {
        if (doc.id !== updatedIndex.document_id) {
          return doc;
        }
        const exists = doc.indexes.some((item) => item.id === updatedIndex.id);
        const nextIndexes = exists
          ? doc.indexes.map((item) => (item.id === updatedIndex.id ? updatedIndex : item))
          : [updatedIndex, ...doc.indexes];
        return {
          ...doc,
          profiler_thread_id: null,
          indexes: nextIndexes,
        };
      })
    );
  }, []);

  async function handleApprove(documentId: string, config: ChunkingConfig, name: string | null) {
    setApproving(true);
    setError(null);
    try {
      const createdIndex = await apiClient.approveDocumentIndex(documentId, config, name);
      upsertIndexOnDocument(createdIndex);
      setUseAlternativeConfig(false);
      setUseCleanBaseline(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to approve Profiler config.");
    } finally {
      setApproving(false);
    }
  }

  async function handleAddStrategy(
    documentId: string,
    config: ChunkingConfig,
    name: string | null
  ) {
    setAddingStrategy(true);
    setError(null);
    try {
      const createdIndex = await apiClient.createDocumentIndex(documentId, config, name);
      upsertIndexOnDocument(createdIndex);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to enqueue strategy.");
    } finally {
      setAddingStrategy(false);
    }
  }

  async function handleRenameIndex(indexId: string, name: string | null): Promise<boolean> {
    setError(null);
    try {
      const updated = await apiClient.updateIndex(indexId, { name });
      upsertIndexOnDocument(updated);
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to rename strategy.");
      return false;
    }
  }

  async function handleDeleteIndex(documentId: string, indexId: string) {
    setDeletingIndexId(indexId);
    setError(null);
    try {
      await apiClient.deleteIndex(indexId);
      setDocuments((prev) =>
        prev.map((doc) =>
          doc.id === documentId
            ? { ...doc, indexes: doc.indexes.filter((idx) => idx.id !== indexId) }
            : doc
        )
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to delete strategy.");
    } finally {
      setDeletingIndexId(null);
    }
  }

  async function handleRetryIndex(indexId: string) {
    setRetryingIndexId(indexId);
    setError(null);
    try {
      const updated = await apiClient.retryIndex(indexId);
      upsertIndexOnDocument(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to retry failed strategy.");
    } finally {
      setRetryingIndexId(null);
    }
  }

  const selectedDocument = documents.find((doc) => doc.id === selectedDocumentId) ?? null;

  useEffect(() => {
    onDocumentChange?.(selectedDocument);
  }, [onDocumentChange, selectedDocument]);

  const activeRecommendation = selectedDocument
    ? recommendationsByDoc[selectedDocument.id] ?? null
    : null;

  const selectedDocId = selectedDocument?.id ?? null;
  const selectedThreadId = selectedDocument?.profiler_thread_id ?? null;
  const hasSelectedRecommendation = selectedDocId
    ? Boolean(recommendationsByDoc[selectedDocId])
    : false;

  useEffect(() => {
    setUseAlternativeConfig(false);
    setUseCleanBaseline(false);
  }, [selectedDocId]);

  useEffect(() => {
    if (!selectedDocId || !selectedThreadId || hasSelectedRecommendation) {
      return;
    }
    let cancelled = false;
    void apiClient
      .getDocumentProfilerState(selectedDocId)
      .then((state) => {
        if (!cancelled) {
          setRecommendationsByDoc((prev) => ({
            ...prev,
            [selectedDocId]: state.recommendation,
          }));
        }
      })
      .catch(() => {
        // Keep safe default StrategyForm fallback if checkpoint state is unavailable
      });
    return () => {
      cancelled = true;
    };
  }, [selectedDocId, selectedThreadId, hasSelectedRecommendation]);

  return (
    <aside
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className="relative flex h-full flex-col border-r border-slate-800/90 bg-slate-950"
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,.md,.txt"
        onChange={handleFileChange}
        className="hidden"
      />

      {draggingFile && (
        <div className="pointer-events-none absolute inset-2 z-40 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-cyan-400/80 bg-slate-950/85 p-6 text-center backdrop-blur-sm">
          <UploadCloud className="h-8 w-8 text-cyan-400" />
          <p className="text-sm font-semibold text-cyan-100">Drop file to upload</p>
          <p className="text-xs text-slate-400">PDF, Markdown, or TXT · up to 10 MB</p>
        </div>
      )}

      <div className="flex items-center justify-between border-b border-slate-800/80 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-cyan-400" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Documents
          </h2>
        </div>
        <div className="flex items-center gap-1.5">
          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content="Upload PDF, Markdown, or TXT (up to 10 MB)"
          >
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading}
              aria-label="Upload document"
              className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-cyan-500/35 bg-cyan-500/10 text-cyan-300 transition hover:border-cyan-400/60 hover:bg-cyan-500/20 disabled:cursor-wait disabled:opacity-50"
            >
              {uploading ? (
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
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-800 text-slate-400 transition hover:bg-slate-900 hover:text-slate-200"
              >
                <PanelLeftClose className="h-3.5 w-3.5" />
              </button>
            </Tooltip>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-3.5">
        {error && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-2 text-sm text-rose-200"
          >
            {error}
          </div>
        )}

        {uploading && (
          <div className="flex items-center gap-2 rounded-xl border border-cyan-500/35 bg-cyan-950/30 px-3 py-2 text-sm text-cyan-200">
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-cyan-400" />
            <span>Parsing &amp; running Profiler Agent...</span>
          </div>
        )}

        {loading && documents.length === 0 ? (
          <div className="flex items-center gap-2 py-4 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
            <span>Loading documents...</span>
          </div>
        ) : (
          <DocumentSelector
            documents={documents}
            selectedDocumentId={selectedDocumentId}
            uploading={uploading}
            onTriggerUpload={() => fileInputRef.current?.click()}
            onSelect={onSelectDocument}
            onDelete={(id) => {
              const targetDoc = documents.find((doc) => doc.id === id);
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
            deletingId={deletingId}
          />
        )}

        {selectedDocument && (
          <div className="space-y-4 border-t border-slate-800/80 pt-4">
            {selectedDocument.features && (
              <ProfilerCard
                features={selectedDocument.features}
                recommendation={activeRecommendation}
              />
            )}

            {selectedDocument.profiler_thread_id && (
              <div className="space-y-2.5 rounded-xl border border-amber-500/40 bg-amber-950/20 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-semibold text-amber-200">
                    Human-in-the-Loop Approval
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={approving}
                      onClick={() => {
                        const next = !useCleanBaseline;
                        setUseCleanBaseline(next);
                        if (next) {
                          setUseAlternativeConfig(false);
                        }
                      }}
                      className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
                        useCleanBaseline
                          ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/30"
                          : "border-slate-700 bg-slate-900/80 text-slate-300 hover:border-slate-500 hover:text-white"
                      }`}
                    >
                      {useCleanBaseline ? "Profiler Config" : "Clean Baseline"}
                    </button>
                    {activeRecommendation?.alternative_config && (
                      <button
                        type="button"
                        disabled={approving}
                        onClick={() => {
                          setUseCleanBaseline(false);
                          setUseAlternativeConfig((prev) => !prev);
                        }}
                        className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
                          useAlternativeConfig
                            ? "border-cyan-400/50 bg-cyan-500/20 text-cyan-200 hover:bg-cyan-500/30"
                            : "border-amber-400/40 bg-amber-500/15 text-amber-100 hover:border-amber-300/60 hover:bg-amber-500/25"
                        }`}
                      >
                        {useAlternativeConfig
                          ? `Back to ${formatStrategyLabel(activeRecommendation.recommended_config.strategy)}`
                          : `Switch to ${formatStrategyLabel(activeRecommendation.alternative_config.strategy)}`}
                      </button>
                    )}
                  </div>
                </div>
                <p className="text-xs leading-relaxed text-amber-100/80">
                  Review or customize the Profiler Agent&apos;s chunking and embedding settings
                  before starting background indexing.
                </p>
                <StrategyForm
                  key={`${selectedDocument.id}-${activeRecommendation ? "hydrated" : "fallback"}-${useCleanBaseline ? "baseline" : "rec"}`}
                  initialConfig={
                    useCleanBaseline
                      ? CLEAN_BASELINE_CHUNKING_CONFIG
                      : ((useAlternativeConfig && activeRecommendation?.alternative_config
                          ? activeRecommendation.alternative_config
                          : activeRecommendation?.recommended_config) ??
                        CLEAN_BASELINE_CHUNKING_CONFIG)
                  }
                  submitLabel="Approve & Index"
                  submitting={approving}
                  hasCleanedText={selectedDocument.has_cleaned_text ?? false}
                  providerAvailability={providerAvailability}
                  presets={chunkingPresets}
                  authRole={authRole}
                  onPresetsChanged={onPresetsChanged}
                  onSubmit={(cfg, name) => void handleApprove(selectedDocument.id, cfg, name)}
                />
              </div>
            )}

            <IndexList
              document={selectedDocument}
              onIndexUpdated={upsertIndexOnDocument}
              onAddStrategy={(cfg, name) => handleAddStrategy(selectedDocument.id, cfg, name)}
              onRenameIndex={handleRenameIndex}
              addingStrategy={addingStrategy}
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
              deletingIndexId={deletingIndexId}
              onRetryIndex={(indexId) => void handleRetryIndex(indexId)}
              retryingIndexId={retryingIndexId}
              providerAvailability={providerAvailability}
              presets={chunkingPresets}
              authRole={authRole}
              onPresetsChanged={onPresetsChanged}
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
        confirming={deletingId !== null || deletingIndexId !== null}
        onCancel={() => setPendingConfirm(null)}
        onConfirm={async () => {
          if (!pendingConfirm) {
            return;
          }
          if (pendingConfirm.kind === "document") {
            await handleDelete(pendingConfirm.documentId);
          } else {
            await handleDeleteIndex(pendingConfirm.documentId, pendingConfirm.indexId);
          }
          setPendingConfirm(null);
        }}
      />
    </aside>
  );
}
