import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ChunkingConfig,
  DocumentSummary,
  IndexJobStatus,
  ProfilerRecommendation,
} from "../../api/types";
import type { EmbeddingProviderAvailability } from "./StrategyForm";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;
const ALLOWED_EXTENSIONS = [".pdf", ".md", ".txt"];

interface UseLeftPaneDocumentsOptions {
  isVisible?: boolean;
  selectedDocumentId: string | null;
  onSelectDocument: (documentId: string | null) => void;
  onDocumentChange?: (document: DocumentSummary | null) => void;
}

export function useLeftPaneDocuments({
  isVisible = true,
  selectedDocumentId,
  onSelectDocument,
  onDocumentChange,
}: UseLeftPaneDocumentsOptions) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [approving, setApproving] = useState(false);
  const [dismissingProfiler, setDismissingProfiler] = useState(false);
  const [addingStrategy, setAddingStrategy] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [deletingIndexId, setDeletingIndexId] = useState<string | null>(null);
  const [retryingIndexId, setRetryingIndexId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [recommendationsByDoc, setRecommendationsByDoc] = useState<
    Record<string, ProfilerRecommendation>
  >({});
  const [providerAvailability, setProviderAvailability] = useState<EmbeddingProviderAvailability>({
    gemini: true,
    openrouter: true,
  });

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

  const documentsRef = useRef<DocumentSummary[]>([]);
  documentsRef.current = documents;

  async function handleDelete(documentId: string) {
    setDeletingId(documentId);
    setError(null);
    try {
      await apiClient.deleteDocument(documentId);
      const next = documentsRef.current.filter((doc) => doc.id !== documentId);
      setDocuments((prev) => prev.filter((doc) => doc.id !== documentId));
      if (selectedDocumentIdRef.current === documentId) {
        const preferred = next.find((doc) => !doc.is_demo) ?? next[0] ?? null;
        onSelectDocument(preferred ? preferred.id : null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to delete document.");
    } finally {
      setDeletingId(null);
    }
  }

  const upsertDocument = useCallback((updatedDoc: DocumentSummary) => {
    setDocuments((prev) =>
      prev.map((doc) => (doc.id === updatedDoc.id ? { ...doc, ...updatedDoc } : doc))
    );
  }, []);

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

  async function handleApprove(
    documentId: string,
    config: ChunkingConfig,
    name: string | null
  ) {
    setApproving(true);
    setError(null);
    try {
      const createdIndex = await apiClient.approveDocumentIndex(documentId, config, name);
      upsertIndexOnDocument(createdIndex);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to approve Profiler config.");
    } finally {
      setApproving(false);
    }
  }

  async function handleDismissProfiler(documentId: string) {
    setDismissingProfiler(true);
    setError(null);
    try {
      await apiClient.dismissDocumentProfiler(documentId);
      setDocuments((prev) =>
        prev.map((doc) =>
          doc.id === documentId ? { ...doc, profiler_thread_id: null } : doc
        )
      );
      setRecommendationsByDoc((prev) => {
        if (!(documentId in prev)) {
          return prev;
        }
        const next = { ...prev };
        delete next[documentId];
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to cancel Profiler approval.");
    } finally {
      setDismissingProfiler(false);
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
    ? (recommendationsByDoc[selectedDocument.id] ?? null)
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

  const activeJobIdsKey = (selectedDocument?.indexes ?? [])
    .filter((idx) => idx.status === "pending" || idx.status === "running")
    .map((idx) => idx.id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!activeJobIdsKey || !isVisible) {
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
              upsertIndexOnDocument(latest);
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
  }, [activeJobIdsKey, isVisible, upsertIndexOnDocument]);

  return {
    documents,
    loading,
    uploading,
    approving,
    dismissingProfiler,
    addingStrategy,
    deletingId,
    deletingIndexId,
    retryingIndexId,
    error,
    providerAvailability,
    selectedDocument,
    activeRecommendation,
    validateAndUpload,
    handleDelete,
    upsertDocument,
    upsertIndexOnDocument,
    handleApprove,
    handleDismissProfiler,
    handleAddStrategy,
    handleRenameIndex,
    handleDeleteIndex,
    handleRetryIndex,
  };
}
