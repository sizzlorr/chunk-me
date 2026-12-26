import {
  AlertTriangle,
  Compass,
  Loader2,
  RefreshCw,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useEffect, useId, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { VectorProjectionResponse } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";
import {
  VectorPointDetailCard,
  type RoleEntry,
  type SelectedVectorItem,
} from "./VectorPointDetailCard";
import {
  DEFAULT_VECTOR_MAP_VIEWPORT,
  VECTOR_MAP_MAX_ZOOM,
  VECTOR_MAP_MIN_ZOOM,
  VectorScatterPlot,
  type VectorMapViewport,
} from "./VectorScatterPlot";

interface VectorMapFullscreenModalProps {
  open: boolean;
  onClose: () => void;
  data: VectorProjectionResponse | null;
  loading: boolean;
  error: string | null;
  strategyLabel?: string;
  roleByChunkId: ReadonlyMap<string, RoleEntry>;
  selected: SelectedVectorItem | null;
  onSelect: (item: SelectedVectorItem) => void;
  refreshing: boolean;
  onRefresh: () => void;
  controls?: ReactNode;
}

const ZOOM_STEP = 1.35;

export function VectorMapFullscreenModal({
  open,
  onClose,
  data,
  loading,
  error,
  strategyLabel,
  roleByChunkId,
  selected,
  onSelect,
  refreshing,
  onRefresh,
  controls,
}: VectorMapFullscreenModalProps) {
  const titleId = useId();
  const [viewport, setViewport] = useState<VectorMapViewport>(DEFAULT_VECTOR_MAP_VIEWPORT);

  const indexKey = data?.index_id ?? "";
  const queryKey = data?.query_point?.query ?? "";
  useEffect(() => {
    if (open) {
      setViewport(DEFAULT_VECTOR_MAP_VIEWPORT);
    }
  }, [open, indexKey, queryKey]);

  const zoomIn = () => {
    setViewport((prev) => {
      const nextZoom = Math.min(VECTOR_MAP_MAX_ZOOM, Number((prev.zoom * ZOOM_STEP).toFixed(3)));
      if (nextZoom === prev.zoom) return prev;
      const ratio = nextZoom / prev.zoom;
      return { zoom: nextZoom, pan: { x: prev.pan.x * ratio, y: prev.pan.y * ratio } };
    });
  };

  const zoomOut = () => {
    setViewport((prev) => {
      const nextZoom = Math.max(VECTOR_MAP_MIN_ZOOM, Number((prev.zoom / ZOOM_STEP).toFixed(3)));
      if (nextZoom === prev.zoom) return prev;
      const ratio = nextZoom / prev.zoom;
      return { zoom: nextZoom, pan: { x: prev.pan.x * ratio, y: prev.pan.y * ratio } };
    });
  };

  const resetView = () => {
    setViewport(DEFAULT_VECTOR_MAP_VIEWPORT);
  };

  useEffect(() => {
    if (!open) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const isFormControl =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "SELECT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable);

      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (isFormControl) {
        return;
      }
      if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        zoomIn();
      } else if (event.key === "-" || event.key === "_") {
        event.preventDefault();
        zoomOut();
      } else if (event.key === "0") {
        event.preventDefault();
        resetView();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose, open]);

  if (!open || typeof document === "undefined") {
    return null;
  }

  const isDefaultView =
    Math.abs(viewport.zoom - 1) < 0.005 &&
    Math.abs(viewport.pan.x) < 0.5 &&
    Math.abs(viewport.pan.y) < 0.5;
  const zoomPct = Math.round(viewport.zoom * 100);

  let topKCount = 0;
  let nearMissCount = 0;
  let otherCount = 0;
  if (data) {
    for (const pt of data.points) {
      const entry = roleByChunkId.get(pt.chunk_id);
      if (!entry) otherCount += 1;
      else if (entry.role === "near_miss") nearMissCount += 1;
      else topKCount += 1;
    }
  }
  const totalVar = data
    ? ((data.explained_variance_ratio[0] + data.explained_variance_ratio[1]) * 100).toFixed(1)
    : "—";
  const headerStrategy = data?.strategy ?? strategyLabel;
  const busy = loading || refreshing;

  return createPortal(
    <div
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-3 backdrop-blur-sm sm:p-5"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className="flex h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-pane)] shadow-[var(--shadow-floating)]"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-pane)] px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <Compass className="h-4 w-4 shrink-0 text-[var(--side-a)]" />
            <h2
              id={titleId}
              className="truncate text-[13px] font-medium text-[var(--text-primary)]"
            >
              2D PCA Vector Space
            </h2>
            {headerStrategy && (
              <span className="hidden rounded bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)] sm:inline">
                {headerStrategy}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {controls && <div className="max-w-[260px]">{controls}</div>}
            {data?.cached && (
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
              content="Refresh vector projection"
            >
              <button
                type="button"
                onClick={onRefresh}
                disabled={busy}
                aria-label="Refresh vector projection"
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
              </button>
            </Tooltip>
            <Tooltip align="right" position="bottom" focusable={false} content="Exit fullscreen (Esc)">
              <button
                type="button"
                onClick={onClose}
                aria-label="Exit fullscreen map"
                className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <X className="h-4 w-4" />
              </button>
            </Tooltip>
          </div>
        </div>

        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-y-auto p-3 lg:grid-cols-[minmax(0,1fr)_310px] lg:overflow-hidden">
          <div className="relative flex min-h-[340px] flex-col">
            {loading && !data ? (
              <div className="flex h-full min-h-[340px] flex-col items-center justify-center gap-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-xs text-[var(--text-muted)]">
                <Loader2 className="h-6 w-6 animate-spin text-[var(--accent-primary)]" />
                <span>Projecting 768-dim embeddings…</span>
              </div>
            ) : error && !data ? (
              <div className="flex h-full min-h-[340px] flex-col items-center justify-center gap-3 rounded-lg bg-[var(--status-danger-soft)] p-6 text-center">
                <AlertTriangle className="h-6 w-6 text-[var(--status-danger)]" />
                <p className="max-w-md text-xs text-[var(--status-danger)]">{error}</p>
                <button
                  type="button"
                  onClick={onRefresh}
                  className="rounded-md bg-[var(--bg-pane)] px-3 py-1.5 text-xs font-medium text-[var(--status-danger)] transition hover:bg-[var(--bg-hover)]"
                >
                  Retry
                </button>
              </div>
            ) : data ? (
              <>
                <VectorScatterPlot
                  data={data}
                  roleByChunkId={roleByChunkId}
                  selected={selected}
                  refreshing={refreshing}
                  onSelect={onSelect}
                  variant="fullscreen"
                  zoom={viewport.zoom}
                  pan={viewport.pan}
                  onViewportChange={setViewport}
                  hideFooter
                />

                <div className="pointer-events-none absolute bottom-3 left-3 hidden rounded-md border border-[var(--border-subtle)] bg-[var(--bg-pane)]/85 px-2 py-1 text-[10px] text-[var(--text-muted)] backdrop-blur-sm sm:block">
                  Scroll to zoom · Drag to pan · Click marker to inspect
                </div>

                <div
                  role="group"
                  aria-label="Map zoom controls"
                  className="absolute bottom-3 right-3 flex items-center gap-1 rounded-xl border border-[var(--border-strong)] bg-[var(--bg-pane)]/95 p-1 shadow-[var(--shadow-floating)] backdrop-blur-sm"
                >
                  <Tooltip align="right" position="top" focusable={false} content="Zoom out (-)">
                    <button
                      type="button"
                      onClick={zoomOut}
                      disabled={viewport.zoom <= VECTOR_MAP_MIN_ZOOM}
                      aria-label="Zoom out"
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <ZoomOut className="h-3.5 w-3.5" />
                    </button>
                  </Tooltip>
                  <span className="min-w-[44px] text-center font-mono text-[11px] font-medium tabular-nums text-[var(--text-primary)]">
                    {zoomPct}%
                  </span>
                  <Tooltip align="right" position="top" focusable={false} content="Zoom in (+)">
                    <button
                      type="button"
                      onClick={zoomIn}
                      disabled={viewport.zoom >= VECTOR_MAP_MAX_ZOOM}
                      aria-label="Zoom in"
                      className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <ZoomIn className="h-3.5 w-3.5" />
                    </button>
                  </Tooltip>
                  <span className="mx-0.5 h-4 w-px bg-[var(--border-subtle)]" aria-hidden="true" />
                  <Tooltip
                    align="right"
                    position="top"
                    focusable={false}
                    content="Reset to default size (0)"
                  >
                    <button
                      type="button"
                      onClick={resetView}
                      disabled={isDefaultView}
                      aria-label="Reset map view to default size"
                      className="inline-flex h-7 items-center gap-1 rounded-lg px-2 text-[11px] font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <RotateCcw className="h-3 w-3" />
                      <span>Reset</span>
                    </button>
                  </Tooltip>
                </div>
              </>
            ) : null}
          </div>

          <aside className="flex min-h-0 flex-col gap-3 lg:overflow-y-auto lg:pr-0.5">
            {data?.query_warning && (
              <div className="flex items-start gap-1.5 rounded-lg bg-[var(--status-warning-soft)] px-2.5 py-2 text-[11px] text-[var(--status-warning)]">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{data.query_warning}</span>
              </div>
            )}

            <div className="space-y-2 rounded-xl bg-[var(--bg-surface)] p-3 text-[11px]">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[var(--text-secondary)]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rotate-45 bg-[var(--status-danger)]" />
                  Query
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2.5 w-2.5 rounded-full bg-[var(--side-a)]" />
                  Top-K (<span className="font-mono tabular-nums">{topKCount}</span>)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-full bg-[var(--status-warning)]" />
                  Near-Miss (<span className="font-mono tabular-nums">{nearMissCount}</span>)
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-1.5 w-1.5 rounded-full bg-[var(--chart-point-muted)]" />
                  Other (<span className="font-mono tabular-nums">{otherCount}</span>)
                </span>
              </div>
              <div className="flex items-center justify-between border-t border-[var(--border-subtle)] pt-2 text-[10px] text-[var(--text-muted)]">
                <span className="font-mono tabular-nums">
                  {data
                    ? `${data.projected_chunks}/${data.total_embedded_chunks} chunks${
                        data.truncated ? " (capped)" : ""
                      }`
                    : "Loading…"}
                </span>
                <span>
                  PCA var:{" "}
                  <span className="font-mono tabular-nums">
                    {totalVar}
                    {data ? "%" : ""}
                  </span>
                </span>
              </div>
            </div>

            {selected ? (
              <VectorPointDetailCard selected={selected} />
            ) : (
              <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-4 text-center text-xs leading-relaxed text-[var(--text-muted)]">
                Click any point or query diamond on the map to inspect its chunk text, coordinates,
                and retrieval scores.
              </div>
            )}

            <div className="mt-auto hidden border-t border-[var(--border-subtle)] pt-2 text-[10px] text-[var(--text-muted)] lg:block">
              <div className="flex items-center justify-between">
                <span>Zoom in / out</span>
                <span className="font-mono text-[var(--text-secondary)]">+ / -</span>
              </div>
              <div className="mt-1 flex items-center justify-between">
                <span>Default size</span>
                <span className="font-mono text-[var(--text-secondary)]">0</span>
              </div>
              <div className="mt-1 flex items-center justify-between">
                <span>Exit fullscreen</span>
                <span className="font-mono text-[var(--text-secondary)]">Esc</span>
              </div>
            </div>
          </aside>
        </div>
      </div>
    </div>,
    document.body
  );
}
