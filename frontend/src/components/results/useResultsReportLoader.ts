import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from "react";
import { apiClient } from "../../api/client";
import type { BenchmarkReportDetail, BenchmarkReportSummary } from "../../api/types";
import { parseResultsPayload, type ParsedResultsDataset } from "./parseResultsJson";

const MAX_RESULTS_JSON_BYTES = 10 * 1024 * 1024;

interface UseResultsReportLoaderOptions {
  reportIdOrSlug: string | null;
  isAdmin: boolean;
  onNavigate: (to: string) => void;
  onResetView: () => void;
  onCloseEditor: () => void;
  onCloseDeleteModal: () => void;
}

export function useResultsReportLoader({
  reportIdOrSlug,
  isAdmin,
  onNavigate,
  onResetView,
  onCloseEditor,
  onCloseDeleteModal,
}: UseResultsReportLoaderOptions) {
  const [dataset, setDataset] = useState<ParsedResultsDataset | null>(null);
  const [reportDetail, setReportDetail] = useState<BenchmarkReportDetail | null>(null);
  const [savedReports, setSavedReports] = useState<BenchmarkReportSummary[]>([]);
  const [savedReportsError, setSavedReportsError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isCustomDataset, setIsCustomDataset] = useState(false);
  const [draggingJson, setDraggingJson] = useState(false);
  const [sideALabel, setSideALabel] = useState("Recursive (fixed-window)");
  const [sideBLabel, setSideBLabel] = useState("Markdown Header");
  const [deletingReport, setDeletingReport] = useState(false);
  const [publishingExisting, setPublishingExisting] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const dragDepthRef = useRef(0);
  const requestSeqRef = useRef(0);
  const isMountedRef = useRef(true);
  const onResetViewRef = useRef(onResetView);
  const onCloseEditorRef = useRef(onCloseEditor);
  onResetViewRef.current = onResetView;
  onCloseEditorRef.current = onCloseEditor;

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const loadDirectoryView = useCallback(async () => {
    const reqSeq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    setReportDetail(null);
    setDeletingReport(false);
    setPublishingExisting(false);
    onCloseEditorRef.current();
    document.title = "RAG Chunking Strategy Benchmark Results — ChunkMe";
    const [showcaseResult, savedResult] = await Promise.allSettled([
      fetch("/data/results.json").then(async (response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status} loading default benchmark results.`);
        }
        return (await response.json()) as unknown;
      }),
      apiClient.listResults(50),
    ]);
    if (reqSeq !== requestSeqRef.current) {
      return;
    }

    if (savedResult.status === "fulfilled") {
      setSavedReports(savedResult.value);
      setSavedReportsError(null);
    } else {
      const reason = savedResult.reason;
      setSavedReports([]);
      setSavedReportsError(
        reason instanceof Error ? reason.message : "Failed to load saved benchmark reports."
      );
    }

    if (showcaseResult.status === "fulfilled") {
      try {
        const parsed = parseResultsPayload(showcaseResult.value, "data-tests/results.json");
        setDataset(parsed);
        setSideALabel(parsed.defaultSideALabel);
        setSideBLabel(parsed.defaultSideBLabel);
        onResetViewRef.current();
        setIsCustomDataset(false);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to parse benchmark results.");
      }
    } else {
      const reason = showcaseResult.reason;
      setError(reason instanceof Error ? reason.message : "Failed to load benchmark results.");
    }
    setLoading(false);
  }, []);

  const loadReportDetail = useCallback(async (idOrSlug: string) => {
    const reqSeq = ++requestSeqRef.current;
    setLoading(true);
    setError(null);
    setDataset(null);
    setReportDetail(null);
    setDeletingReport(false);
    setPublishingExisting(false);
    onCloseEditorRef.current();
    try {
      const detail = await apiClient.getResult(idOrSlug);
      if (reqSeq !== requestSeqRef.current) {
        return;
      }
      const parsed = parseResultsPayload(
        detail.payload,
        detail.slug ? `/results/${detail.slug}` : detail.document_filename
      );
      setReportDetail(detail);
      setDataset(parsed);
      setSideALabel(parsed.defaultSideALabel);
      setSideBLabel(parsed.defaultSideBLabel);
      onResetViewRef.current();
      setIsCustomDataset(false);
      document.title = `${detail.title} — ChunkMe`;
    } catch (err) {
      if (reqSeq !== requestSeqRef.current) {
        return;
      }
      setError(err instanceof Error ? err.message : "Benchmark report could not be loaded.");
      document.title = "Benchmark Report — ChunkMe";
    } finally {
      if (reqSeq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (reportIdOrSlug) {
      void loadReportDetail(reportIdOrSlug);
    } else {
      void loadDirectoryView();
    }
    return () => {
      requestSeqRef.current += 1;
    };
  }, [loadDirectoryView, loadReportDetail, reportIdOrSlug]);

  async function loadJsonFile(file: File) {
    setError(null);
    if (file.size > MAX_RESULTS_JSON_BYTES) {
      setError("JSON file exceeds the 10 MB client-side limit. Please upload a smaller export.");
      return;
    }
    const reqSeq = ++requestSeqRef.current;
    try {
      const text = await file.text();
      if (reqSeq !== requestSeqRef.current) {
        return;
      }
      const raw: unknown = JSON.parse(text);
      const parsed = parseResultsPayload(raw, file.name);
      setLoading(false);
      setReportDetail(null);
      setDataset(parsed);
      setSideALabel(parsed.defaultSideALabel);
      setSideBLabel(parsed.defaultSideBLabel);
      onResetViewRef.current();
      setIsCustomDataset(true);
    } catch (err) {
      if (reqSeq !== requestSeqRef.current) {
        return;
      }
      setLoading(false);
      setError(err instanceof Error ? err.message : "Could not parse uploaded JSON file.");
    }
  }

  function handleFileInputChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) {
      void loadJsonFile(file);
    }
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug !== null || !Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current += 1;
    setDraggingJson(true);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug === null && Array.from(event.dataTransfer.types).includes("Files")) {
      event.preventDefault();
    }
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug !== null || !Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) {
      setDraggingJson(false);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    if (reportIdOrSlug !== null || !Array.from(event.dataTransfer.types).includes("Files")) {
      return;
    }
    event.preventDefault();
    dragDepthRef.current = 0;
    setDraggingJson(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      void loadJsonFile(file);
    }
  }

  async function handleConfirmDeleteReport() {
    if (!reportDetail) {
      return;
    }
    const reqSeq = requestSeqRef.current;
    setDeletingReport(true);
    try {
      await apiClient.deleteResult(reportDetail.slug ?? reportDetail.id);
      if (!isMountedRef.current || reqSeq !== requestSeqRef.current) {
        return;
      }
      onCloseDeleteModal();
      onNavigate("/results");
    } catch (err) {
      if (!isMountedRef.current || reqSeq !== requestSeqRef.current) {
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to delete benchmark report.");
      onCloseDeleteModal();
    } finally {
      if (isMountedRef.current && reqSeq === requestSeqRef.current) {
        setDeletingReport(false);
      }
    }
  }

  async function handleQuickPublishReport() {
    if (!reportDetail || reportDetail.is_public || !isAdmin) {
      return;
    }
    const reqSeq = requestSeqRef.current;
    setPublishingExisting(true);
    setError(null);
    try {
      const updated = await apiClient.updateResult(reportDetail.slug ?? reportDetail.id, {
        is_public: true,
      });
      if (!isMountedRef.current || reqSeq !== requestSeqRef.current) {
        return;
      }
      setReportDetail(updated);
      document.title = `${updated.title} — ChunkMe`;
    } catch (err) {
      if (!isMountedRef.current || reqSeq !== requestSeqRef.current) {
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to publish benchmark report.");
    } finally {
      if (isMountedRef.current && reqSeq === requestSeqRef.current) {
        setPublishingExisting(false);
      }
    }
  }

  function handleReportPublished(created: BenchmarkReportDetail) {
    const { payload: _payload, conclusions_md: _conclusions, ...summary } = created;
    setSavedReports((prev) => [summary, ...prev.filter((item) => item.id !== summary.id)]);
    setSavedReportsError(null);
  }

  function handleReportUpdated(updated: BenchmarkReportDetail) {
    setReportDetail(updated);
    onCloseEditorRef.current();
    document.title = `${updated.title} — ChunkMe`;
  }

  return {
    dataset,
    reportDetail,
    savedReports,
    savedReportsError,
    loading,
    error,
    isCustomDataset,
    draggingJson,
    sideALabel,
    setSideALabel,
    sideBLabel,
    setSideBLabel,
    deletingReport,
    publishingExisting,
    fileInputRef,
    loadDirectoryView,
    handleFileInputChange,
    handleDragEnter,
    handleDragOver,
    handleDragLeave,
    handleDrop,
    handleConfirmDeleteReport,
    handleQuickPublishReport,
    handleReportPublished,
    handleReportUpdated,
  };
}
