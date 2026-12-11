import { Loader2, PanelLeftClose, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ChunkingConfig,
  DocumentSummary,
  IndexJobStatus,
  ProfilerRecommendation,
} from "../../api/types";
import { Tooltip } from "../ui/Tooltip";
import { DocumentSelector } from "./DocumentSelector";
import { IndexList } from "./IndexList";
import { ProfilerCard } from "./ProfilerCard";
import { StrategyForm } from "./StrategyForm";
import { UploadDropzone } from "./UploadDropzone";

interface LeftPaneProps {
  selectedDocumentId: string | null;
  onSelectDocument: (documentId: string | null) => void;
  onDocumentChange?: (document: DocumentSummary | null) => void;
  onCollapse?: () => void;
}

export function LeftPane({
  selectedDocumentId,
  onSelectDocument,
  onDocumentChange,
  onCollapse,
}: LeftPaneProps) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [approving, setApproving] = useState(false);
  const [addingStrategy, setAddingStrategy] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deletingIndexId, setDeletingIndexId] = useState<string | null>(null);
  const [retryingIndexId, setRetryingIndexId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [recommendationsByDoc, setRecommendationsByDoc] = useState<
    Record<string, ProfilerRecommendation>
  >({});

  const fetchDocuments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await apiClient.listDocuments();
      setDocuments(list);
      if (list.length > 0 && (!selectedDocumentId || !list.some((d) => d.id === selectedDocumentId))) {
        onSelectDocument(list[0].id);
      } else if (list.length === 0) {
        onSelectDocument(null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load workspace documents.");
    } finally {
      setLoading(false);
    }
  }, [onSelectDocument, selectedDocumentId]);

  useEffect(() => {
    void fetchDocuments();
  }, [fetchDocuments]);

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

  async function handleDelete(documentId: string) {
    setDeletingId(documentId);
    setError(null);
    try {
      await apiClient.deleteDocument(documentId);
      setDocuments((prev) => {
        const next = prev.filter((doc) => doc.id !== documentId);
        if (selectedDocumentId === documentId) {
          onSelectDocument(next[0]?.id ?? null);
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

  async function handleApprove(documentId: string, config: ChunkingConfig) {
    setApproving(true);
    setError(null);
    try {
      const createdIndex = await apiClient.approveDocumentIndex(documentId, config);
      upsertIndexOnDocument(createdIndex);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to approve Profiler config.");
    } finally {
      setApproving(false);
    }
  }

  async function handleAddStrategy(documentId: string, config: ChunkingConfig) {
    setAddingStrategy(true);
    setError(null);
    try {
      const createdIndex = await apiClient.createDocumentIndex(documentId, config);
      upsertIndexOnDocument(createdIndex);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to enqueue strategy.");
    } finally {
      setAddingStrategy(false);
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
    <aside className="flex h-full flex-col border-r border-slate-800/90 bg-slate-950">
      <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-3">
        <div>
          <h2 className="text-[13px] font-semibold uppercase tracking-wider text-slate-200">
            Documents &amp; Ingestion
          </h2>
          <p className="text-xs text-slate-500">Demo docs + HITL Profiler</p>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => void fetchDocuments()}
            disabled={loading}
            aria-label="Refresh documents"
            className="rounded-lg border border-slate-800 p-1.5 text-slate-400 transition hover:bg-slate-900 hover:text-slate-200 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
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
                className="rounded-lg border border-slate-800 p-1.5 text-slate-400 transition hover:bg-slate-900 hover:text-slate-200"
              >
                <PanelLeftClose className="h-3.5 w-3.5" />
              </button>
            </Tooltip>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4">
        {error && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-2 text-[13px] text-rose-200"
          >
            {error}
          </div>
        )}

        <UploadDropzone uploading={uploading} onUpload={(file) => void handleUpload(file)} />

        {loading && documents.length === 0 ? (
          <div className="flex items-center gap-2 py-4 text-[13px] text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
            <span>Loading documents...</span>
          </div>
        ) : (
          <DocumentSelector
            documents={documents}
            selectedDocumentId={selectedDocumentId}
            onSelect={onSelectDocument}
            onDelete={(id) => void handleDelete(id)}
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
                <div className="text-sm font-semibold text-amber-200">
                  Human-in-the-Loop Approval
                </div>
                <p className="text-xs leading-relaxed text-amber-100/80">
                  Review or customize the Profiler Agent&apos;s chunking parameters before starting
                  background Gemini embeddings.
                </p>
                <StrategyForm
                  key={`${selectedDocument.id}-${activeRecommendation ? "hydrated" : "fallback"}`}
                  initialConfig={
                    activeRecommendation?.recommended_config ?? {
                      strategy: "recursive",
                      chunk_size: 512,
                      chunk_overlap: 64,
                      separators: ["\n\n", "\n", ". ", " ", ""],
                    }
                  }
                  submitLabel="Approve & Index"
                  submitting={approving}
                  onSubmit={(cfg) => void handleApprove(selectedDocument.id, cfg)}
                />
              </div>
            )}

            <IndexList
              document={selectedDocument}
              onIndexUpdated={upsertIndexOnDocument}
              onAddStrategy={(cfg) => handleAddStrategy(selectedDocument.id, cfg)}
              addingStrategy={addingStrategy}
              onDeleteIndex={(indexId) => void handleDeleteIndex(selectedDocument.id, indexId)}
              deletingIndexId={deletingIndexId}
              onRetryIndex={(indexId) => void handleRetryIndex(indexId)}
              retryingIndexId={retryingIndexId}
            />
          </div>
        )}
      </div>
    </aside>
  );
}
