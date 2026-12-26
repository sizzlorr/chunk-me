import { AlertTriangle, ChevronDown, Compass, Loader2, Maximize2, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ArenaRunRead,
  ArenaSide,
  IndexJobStatus,
  VectorProjectionResponse,
} from "../../api/types";
import { formatStrategyType } from "../../utils/format";
import { Tooltip } from "../ui/Tooltip";
import {
  VectorPointDetailCard,
  type RoleEntry,
  type SelectedVectorItem,
} from "./VectorPointDetailCard";
import { VectorMapFullscreenModal } from "./VectorMapFullscreenModal";
import { VectorScatterPlot } from "./VectorScatterPlot";

interface VectorMapProps {
  documentId: string | null;
  selectedRun: ArenaRunRead | null;
  indexes: IndexJobStatus[];
  indexNameById?: ReadonlyMap<string, string>;
  strategyNameA: string;
  strategyNameB: string;
}

export function VectorMap({
  documentId,
  selectedRun,
  indexes,
  indexNameById,
  strategyNameA,
  strategyNameB,
}: VectorMapProps) {
  const readyIndexes = useMemo(() => indexes.filter((idx) => idx.status === "ready"), [indexes]);
  const [sideSelection, setSideSelection] = useState<{ runId: string; side: ArenaSide } | null>(
    null
  );
  const [fallbackIndexId, setFallbackIndexId] = useState<string>("");
  const [state, setState] = useState<{
    key: string;
    data: VectorProjectionResponse | null;
    error: string | null;
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [selected, setSelected] = useState<SelectedVectorItem | null>(null);
  const [fullscreenOpen, setFullscreenOpen] = useState(false);

  const scopedRun =
    selectedRun && (!documentId || selectedRun.document_id === documentId) ? selectedRun : null;
  const hasDualRetrieval = Boolean(scopedRun && scopedRun.retrieval_b !== null);
  const activeSide: ArenaSide =
    hasDualRetrieval && scopedRun && sideSelection?.runId === scopedRun.id
      ? sideSelection.side
      : "a";

  const effectiveFallbackIndexId = readyIndexes.some((idx) => idx.id === fallbackIndexId)
    ? fallbackIndexId
    : (readyIndexes[0]?.id ?? null);

  const activeDocumentId = scopedRun?.document_id ?? documentId;
  const activeIndexId = useMemo(() => {
    if (scopedRun) {
      if (hasDualRetrieval && activeSide === "b" && scopedRun.index_b_id) {
        return scopedRun.index_b_id;
      }
      return scopedRun.index_a_id;
    }
    return effectiveFallbackIndexId;
  }, [activeSide, effectiveFallbackIndexId, hasDualRetrieval, scopedRun]);

  const activeQuery = scopedRun?.query ?? null;
  const requestKey =
    activeDocumentId && activeIndexId
      ? `${activeDocumentId}:${activeIndexId}:${activeQuery ?? ""}`
      : null;

  const activeSnapshot = useMemo(() => {
    if (!scopedRun) {
      return null;
    }
    if (hasDualRetrieval && activeSide === "b" && scopedRun.retrieval_b) {
      return scopedRun.retrieval_b;
    }
    return scopedRun.retrieval_a;
  }, [activeSide, hasDualRetrieval, scopedRun]);

  useEffect(() => {
    setSelected(null);
  }, [requestKey]);

  useEffect(() => {
    if (!activeDocumentId || !activeIndexId) {
      setFullscreenOpen(false);
    }
  }, [activeDocumentId, activeIndexId]);

  useEffect(() => {
    if (!activeDocumentId || !activeIndexId || !requestKey) {
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    setLoading(true);

    apiClient
      .getIndexProjection(activeDocumentId, activeIndexId, activeQuery, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setState({ key: requestKey, data: res, error: null });
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        const message =
          err instanceof ApiError
            ? err.detail
            : err instanceof Error
              ? err.message
              : "Failed to load vector projection.";
        setState({ key: requestKey, data: null, error: message });
        setLoading(false);
      });

    return () => controller.abort();
  }, [activeDocumentId, activeIndexId, activeQuery, requestKey, reloadNonce]);

  // Register both source_chunk_id (embedded child) and chunk_id (hydrated parent) so
  // parent_child retrieval hits highlight the exact child vectors in PCA space.
  const roleByChunkId = useMemo(() => {
    const map = new Map<string, RoleEntry>();
    if (!activeSnapshot) {
      return map;
    }
    activeSnapshot.chunks.forEach((chunk, idx) => {
      const entry: RoleEntry = { role: "topk", rank: idx + 1, chunk };
      if (!map.has(chunk.source_chunk_id)) map.set(chunk.source_chunk_id, entry);
      if (!map.has(chunk.chunk_id)) map.set(chunk.chunk_id, entry);
    });
    for (const chunk of activeSnapshot.near_miss_chunks ?? []) {
      const entry: RoleEntry = { role: "near_miss", rank: chunk.final_rank, chunk };
      if (!map.has(chunk.source_chunk_id)) map.set(chunk.source_chunk_id, entry);
      if (!map.has(chunk.chunk_id)) map.set(chunk.chunk_id, entry);
    }
    return map;
  }, [activeSnapshot]);

  if (!activeDocumentId || (!activeIndexId && readyIndexes.length === 0)) {
    return (
      <div className="flex h-full items-center justify-center p-2 text-center">
        <div className="space-y-2 rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-5">
          <Compass className="mx-auto h-6 w-6 text-[var(--accent-primary)] opacity-80" />
          <p className="text-sm leading-relaxed text-[var(--text-muted)]">
            Select a document with a ready index or run an Arena query to explore its 2D embedding
            space.
          </p>
        </div>
      </div>
    );
  }

  const currentData = state && state.key === requestKey ? state.data : null;
  const currentError = state && state.key === requestKey ? state.error : null;
  const isInitialLoading = !currentData && !currentError;
  const isRefreshing = Boolean(currentData) && loading;

  const sideLabelA = scopedRun?.mode === "ablation" ? `Side A · ${strategyNameA}` : strategyNameA;
  const sideLabelB = scopedRun?.mode === "ablation" ? `Side B · ${strategyNameB}` : strategyNameB;

  const switcherControl =
    hasDualRetrieval && scopedRun ? (
      <div className="grid grid-cols-2 gap-1 rounded-lg bg-[var(--bg-surface-elevated)] p-0.5 text-[11px]">
        <Tooltip align="left" position="bottom" focusable={false} content={sideLabelA}>
          <button
            type="button"
            onClick={() => setSideSelection({ runId: scopedRun.id, side: "a" })}
            className={`w-full truncate rounded-md px-2 py-1 font-medium transition ${
              activeSide === "a"
                ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            {sideLabelA}
          </button>
        </Tooltip>
        <Tooltip align="right" position="bottom" focusable={false} content={sideLabelB}>
          <button
            type="button"
            onClick={() => setSideSelection({ runId: scopedRun.id, side: "b" })}
            className={`w-full truncate rounded-md px-2 py-1 font-medium transition ${
              activeSide === "b"
                ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
                : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            {sideLabelB}
          </button>
        </Tooltip>
      </div>
    ) : !scopedRun && readyIndexes.length > 1 && effectiveFallbackIndexId ? (
      <div className="relative">
        <select
          aria-label="Select indexed strategy"
          value={effectiveFallbackIndexId}
          onChange={(e) => setFallbackIndexId(e.target.value)}
          className="w-full appearance-none rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-1.5 pl-2.5 pr-7 text-xs text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
        >
          {readyIndexes.map((idx) => (
            <option key={idx.id} value={idx.id}>
              {indexNameById?.get(idx.id) ?? idx.name ?? formatStrategyType(idx.strategy)}
            </option>
          ))}
        </select>
        <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--text-muted)]" />
      </div>
    ) : null;

  return (
    <div className="space-y-3">
      {hasDualRetrieval && scopedRun ? (
        switcherControl
      ) : !scopedRun && readyIndexes.length > 1 && effectiveFallbackIndexId ? (
        <label className="block space-y-1">
          <span className="text-[11px] font-medium text-[var(--text-muted)]">
            Index
          </span>
          {switcherControl}
        </label>
      ) : null}

      <div className="rounded-xl bg-[var(--bg-surface)] p-2.5">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
            <Compass className="h-3.5 w-3.5 text-[var(--side-a)]" />
            <span>2D PCA Vector Space</span>
          </div>
          <div className="flex items-center gap-1">
            {currentData?.cached && (
              <Tooltip
                align="right"
                position="bottom"
                content="Served from the 24h Redis PCA projection cache with zero embedding recomputation."
              >
                <span className="cursor-help rounded bg-[var(--status-success-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-success)]">
                  Cached
                </span>
              </Tooltip>
            )}
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Open fullscreen map"
            >
              <button
                type="button"
                onClick={() => setFullscreenOpen(true)}
                disabled={!currentData}
                aria-label="Open fullscreen vector map"
                className="inline-flex h-6 w-6 items-center justify-center rounded-md text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Maximize2 className="h-3 w-3" />
              </button>
            </Tooltip>
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Refresh vector projection"
            >
              <button
                type="button"
                onClick={() => setReloadNonce((n) => n + 1)}
                disabled={loading}
                aria-label="Refresh vector projection"
                className="inline-flex h-6 w-6 items-center justify-center rounded-md text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
              >
                <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
              </button>
            </Tooltip>
          </div>
        </div>

        {isInitialLoading ? (
          <div className="flex h-[240px] flex-col items-center justify-center gap-2 text-xs text-[var(--text-muted)]">
            <Loader2 className="h-5 w-5 animate-spin text-[var(--accent-primary)]" />
            <span>Projecting 768-dim embeddings…</span>
          </div>
        ) : currentError ? (
          <div className="flex h-[200px] flex-col items-center justify-center gap-2.5 rounded-lg bg-[var(--status-danger-soft)] p-3 text-center">
            <AlertTriangle className="h-5 w-5 text-[var(--status-danger)]" />
            <p className="text-xs text-[var(--status-danger)]">{currentError}</p>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              className="rounded-md bg-[var(--bg-pane)] px-2.5 py-1 text-xs font-medium text-[var(--status-danger)] transition hover:bg-[var(--bg-hover)]"
            >
              Retry
            </button>
          </div>
        ) : currentData ? (
          <VectorScatterPlot
            data={currentData}
            roleByChunkId={roleByChunkId}
            selected={selected}
            refreshing={isRefreshing}
            onSelect={setSelected}
          />
        ) : null}
      </div>

      {selected && <VectorPointDetailCard selected={selected} />}

      <VectorMapFullscreenModal
        open={fullscreenOpen}
        onClose={() => setFullscreenOpen(false)}
        data={currentData}
        loading={isInitialLoading}
        error={currentError}
        strategyLabel={
          activeIndexId ? readyIndexes.find((idx) => idx.id === activeIndexId)?.strategy : undefined
        }
        roleByChunkId={roleByChunkId}
        selected={selected}
        onSelect={setSelected}
        refreshing={isRefreshing}
        onRefresh={() => setReloadNonce((n) => n + 1)}
        controls={switcherControl}
      />
    </div>
  );
}
