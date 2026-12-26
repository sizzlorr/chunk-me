import { AlertTriangle, Loader2 } from "lucide-react";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import type { VectorProjectionPoint, VectorProjectionResponse } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";
import type { RoleEntry, SelectedVectorItem } from "./VectorPointDetailCard";

export interface VectorMapViewport {
  zoom: number;
  pan: { x: number; y: number };
}

export const VECTOR_MAP_MIN_ZOOM = 0.5;
export const VECTOR_MAP_MAX_ZOOM = 8;
export const DEFAULT_VECTOR_MAP_VIEWPORT: VectorMapViewport = {
  zoom: 1,
  pan: { x: 0, y: 0 },
};

interface VectorScatterPlotProps {
  data: VectorProjectionResponse;
  roleByChunkId: ReadonlyMap<string, RoleEntry>;
  selected: SelectedVectorItem | null;
  refreshing: boolean;
  onSelect: (item: SelectedVectorItem) => void;
  variant?: "compact" | "fullscreen";
  zoom?: number;
  pan?: { x: number; y: number };
  onViewportChange?: (next: VectorMapViewport) => void;
  hideFooter?: boolean;
}

interface HoverInfo {
  title: string;
  subtitle: string;
  scoreLabel: string | null;
  px: number;
  py: number;
}

interface DragState {
  pointerId: number;
  startClientX: number;
  startClientY: number;
  startPanX: number;
  startPanY: number;
  moved: boolean;
}

const GEOMETRY = {
  compact: { svgW: 320, svgH: 260, padX: 28, padTop: 20, padBottom: 26 },
  fullscreen: { svgW: 840, svgH: 540, padX: 46, padTop: 28, padBottom: 38 },
} as const;

const GRATICULE_TICKS = [-1, -0.5, 0.5, 1] as const;

function clampZoom(value: number): number {
  return Math.min(VECTOR_MAP_MAX_ZOOM, Math.max(VECTOR_MAP_MIN_ZOOM, value));
}

function getPrimaryScoreLabel(entry: RoleEntry | null): string | null {
  if (!entry) {
    return null;
  }
  const { chunk } = entry;
  if (chunk.rerank_score !== null && Number.isFinite(chunk.rerank_score)) {
    return `Rerank ${chunk.rerank_score.toFixed(3)}`;
  }
  if (Number.isFinite(chunk.rrf_score)) {
    return `RRF ${chunk.rrf_score.toFixed(4)}`;
  }
  if (chunk.dense_score !== null && Number.isFinite(chunk.dense_score)) {
    return `Dense ${chunk.dense_score.toFixed(3)}`;
  }
  return null;
}

function buildInteractiveProps(
  ariaLabel: string,
  onActivate: () => void,
  onHover: () => void,
  onLeave: () => void
) {
  return {
    tabIndex: 0,
    role: "button" as const,
    "aria-label": ariaLabel,
    className:
      "cursor-pointer outline-none focus-visible:[&_.marker-focus]:stroke-[var(--accent-primary)] focus-visible:[&_.marker-focus]:stroke-[2.5]",
    onMouseEnter: onHover,
    onFocus: onHover,
    onBlur: onLeave,
    onClick: onActivate,
    onKeyDown: (e: KeyboardEvent<SVGGElement>) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onActivate();
      }
    },
  };
}

export function VectorScatterPlot({
  data,
  roleByChunkId,
  selected,
  refreshing,
  onSelect,
  variant = "compact",
  zoom = 1,
  pan = DEFAULT_VECTOR_MAP_VIEWPORT.pan,
  onViewportChange,
  hideFooter = false,
}: VectorScatterPlotProps) {
  const clipId = useId();
  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragRef = useRef<DragState | null>(null);
  const justDraggedRef = useRef(false);
  const viewportRef = useRef<VectorMapViewport>({ zoom, pan });
  const onViewportChangeRef = useRef(onViewportChange);

  const [hovered, setHovered] = useState<HoverInfo | null>(null);
  const [dragging, setDragging] = useState(false);

  const geom = GEOMETRY[variant];
  const plotW = geom.svgW - geom.padX * 2;
  const plotH = geom.svgH - geom.padTop - geom.padBottom;
  const centerX = geom.padX + plotW / 2;
  const centerY = geom.padTop + plotH / 2;
  const interactiveNav = Boolean(onViewportChange);
  const isFullscreen = variant === "fullscreen";

  viewportRef.current = { zoom, pan };
  onViewportChangeRef.current = onViewportChange;

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg || !interactiveNav) {
      return;
    }

    const handleWheel = (event: WheelEvent) => {
      const cb = onViewportChangeRef.current;
      if (!cb) {
        return;
      }
      event.preventDefault();
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) {
        return;
      }

      const cursorSvgX = ((event.clientX - rect.left) / rect.width) * geom.svgW;
      const cursorSvgY = ((event.clientY - rect.top) / rect.height) * geom.svgH;
      const current = viewportRef.current;
      const factor = event.deltaY < 0 ? 1.2 : 1 / 1.2;
      const nextZoom = Number(clampZoom(current.zoom * factor).toFixed(3));
      if (nextZoom === current.zoom) {
        return;
      }

      const ratio = nextZoom / current.zoom;
      const nextPanX = cursorSvgX - centerX - (cursorSvgX - centerX - current.pan.x) * ratio;
      const nextPanY = cursorSvgY - centerY - (cursorSvgY - centerY - current.pan.y) * ratio;

      setHovered(null);
      cb({ zoom: nextZoom, pan: { x: nextPanX, y: nextPanY } });
    };

    svg.addEventListener("wheel", handleWheel, { passive: false });
    return () => svg.removeEventListener("wheel", handleWheel);
  }, [centerX, centerY, geom.svgH, geom.svgW, interactiveNav]);

  const { toX, toY, zeroX, zeroY } = useMemo(() => {
    let minX = -1;
    let maxX = 1;
    let minY = -1;
    let maxY = 1;
    for (const pt of data.points) {
      if (pt.x < minX) minX = pt.x;
      if (pt.x > maxX) maxX = pt.x;
      if (pt.y < minY) minY = pt.y;
      if (pt.y > maxY) maxY = pt.y;
    }
    if (data.query_point) {
      if (data.query_point.x < minX) minX = data.query_point.x;
      if (data.query_point.x > maxX) maxX = data.query_point.x;
      if (data.query_point.y < minY) minY = data.query_point.y;
      if (data.query_point.y > maxY) maxY = data.query_point.y;
    }
    const spanX = Math.max(0.1, maxX - minX);
    const spanY = Math.max(0.1, maxY - minY);
    const padDomainX = spanX * 0.12;
    const padDomainY = spanY * 0.12;
    const dMinX = minX - padDomainX;
    const dMaxX = maxX + padDomainX;
    const dMinY = minY - padDomainY;
    const dMaxY = maxY + padDomainY;

    const baseX = (x: number) => geom.padX + ((x - dMinX) / (dMaxX - dMinX)) * plotW;
    const baseY = (y: number) => geom.padTop + (1 - (y - dMinY) / (dMaxY - dMinY)) * plotH;
    const mapX = (x: number) => centerX + (baseX(x) - centerX) * zoom + pan.x;
    const mapY = (y: number) => centerY + (baseY(y) - centerY) * zoom + pan.y;
    return { toX: mapX, toY: mapY, zeroX: mapX(0), zeroY: mapY(0) };
  }, [centerX, centerY, data, geom.padX, geom.padTop, pan.x, pan.y, plotH, plotW, zoom]);

  const { otherPoints, nearMissPoints, topKPoints } = useMemo(() => {
    const other: VectorProjectionPoint[] = [];
    const nearMiss: Array<{ point: VectorProjectionPoint; entry: RoleEntry }> = [];
    const topK: Array<{ point: VectorProjectionPoint; entry: RoleEntry }> = [];
    for (const point of data.points) {
      const entry = roleByChunkId.get(point.chunk_id) ?? null;
      if (!entry) {
        other.push(point);
      } else if (entry.role === "near_miss") {
        nearMiss.push({ point, entry });
      } else {
        topK.push({ point, entry });
      }
    }
    topK.sort((a, b) => a.entry.rank - b.entry.rank);
    return { otherPoints: other, nearMissPoints: nearMiss, topKPoints: topK };
  }, [data.points, roleByChunkId]);

  const varX = (data.explained_variance_ratio[0] * 100).toFixed(1);
  const varY = (data.explained_variance_ratio[1] * 100).toFixed(1);
  const totalVar = (Number(varX) + Number(varY)).toFixed(1);

  const isSelectedChunk = (chunkId: string) =>
    selected?.kind === "chunk" && selected.point.chunk_id === chunkId;

  const activateSelection = (item: SelectedVectorItem) => {
    if (justDraggedRef.current) {
      return;
    }
    onSelect(item);
  };

  const hoverChunk = (point: VectorProjectionPoint, entry: RoleEntry | null) => {
    if (dragRef.current?.moved) {
      return;
    }
    const title =
      entry?.role === "topk"
        ? `Top-K #${entry.rank}`
        : entry?.role === "near_miss"
          ? `Near-Miss #${entry.rank}`
          : `Chunk #${point.chunk_index}`;
    const metaParts: string[] = [];
    if (point.page_number !== null) metaParts.push(`p.${point.page_number}`);
    if (point.section_path) metaParts.push(point.section_path);
    setHovered({
      title,
      subtitle: metaParts.length > 0 ? metaParts.join(" · ") : `${point.chunk_level} chunk`,
      scoreLabel: getPrimaryScoreLabel(entry),
      px: toX(point.x),
      py: toY(point.y),
    });
  };

  const clearHover = () => setHovered(null);

  const handlePointerDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!interactiveNav || event.button !== 0) {
      return;
    }
    justDraggedRef.current = false;
    dragRef.current = {
      pointerId: event.pointerId,
      startClientX: event.clientX,
      startClientY: event.clientY,
      startPanX: pan.x,
      startPanY: pan.y,
      moved: false,
    };
  };

  const handlePointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    const drag = dragRef.current;
    const svg = svgRef.current;
    if (!drag || !svg || !onViewportChange || drag.pointerId !== event.pointerId) {
      return;
    }
    const dx = event.clientX - drag.startClientX;
    const dy = event.clientY - drag.startClientY;
    if (!drag.moved) {
      if (Math.hypot(dx, dy) < 4) {
        return;
      }
      drag.moved = true;
      setDragging(true);
      setHovered(null);
      svg.setPointerCapture(event.pointerId);
    }

    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      return;
    }
    onViewportChange({
      zoom,
      pan: {
        x: drag.startPanX + dx * (geom.svgW / rect.width),
        y: drag.startPanY + dy * (geom.svgH / rect.height),
      },
    });
  };

  const finishDrag = (event: ReactPointerEvent<SVGSVGElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) {
      return;
    }
    if (drag.moved) {
      justDraggedRef.current = true;
      window.setTimeout(() => {
        justDraggedRef.current = false;
      }, 0);
      const svg = svgRef.current;
      if (svg && svg.hasPointerCapture(event.pointerId)) {
        svg.releasePointerCapture(event.pointerId);
      }
      setDragging(false);
    }
    dragRef.current = null;
  };

  const minClamp = isFullscreen ? 24 : 34;
  const maxClamp = isFullscreen ? 76 : 66;
  const tooltipLeftPct = hovered
    ? Math.min(maxClamp, Math.max(minClamp, (hovered.px / geom.svgW) * 100))
    : 50;
  const tooltipTop = hovered ? hovered.py < (isFullscreen ? 110 : 70) : false;

  const otherR = isFullscreen ? 5 : 3.5;
  const otherActiveR = isFullscreen ? 7.5 : 5.5;
  const nearMissR = isFullscreen ? 7.5 : 5.5;
  const nearMissActiveR = isFullscreen ? 9.5 : 7;
  const topKR = isFullscreen ? 10.5 : 7.5;
  const topKActiveR = isFullscreen ? 12.5 : 9;
  const queryD = isFullscreen ? 10.5 : 7.5;
  const queryActiveD = isFullscreen ? 12.5 : 9;

  if (data.points.length === 0) {
    return (
      <div
        className={`flex items-center justify-center text-xs text-[var(--text-muted)] ${
          isFullscreen ? "h-full min-h-[320px]" : "h-[180px]"
        }`}
      >
        No embedded chunks found for this index.
      </div>
    );
  }

  return (
    <>
      <div className={`relative ${isFullscreen ? "flex h-full min-h-0 flex-col" : ""}`}>
        <svg
          ref={svgRef}
          viewBox={`0 0 ${geom.svgW} ${geom.svgH}`}
          className={`w-full select-none overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] ${
            isFullscreen ? "h-full min-h-[300px] max-h-full" : ""
          } ${
            interactiveNav ? (dragging ? "cursor-grabbing touch-none" : "cursor-grab touch-none") : ""
          }`}
          role="group"
          aria-label="2D PCA scatter plot of chunk and query embeddings"
          onMouseLeave={clearHover}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={finishDrag}
          onPointerCancel={finishDrag}
        >
          <defs>
            <clipPath id={clipId}>
              <rect x={geom.padX} y={geom.padTop} width={plotW} height={plotH} rx={4} />
            </clipPath>
          </defs>

          <rect
            x={geom.padX}
            y={geom.padTop}
            width={plotW}
            height={plotH}
            fill="none"
            stroke="var(--chart-grid)"
            strokeWidth="1"
            rx={4}
          />

          <g clipPath={`url(#${clipId})`}>
            {isFullscreen &&
              GRATICULE_TICKS.map((tick) => {
                const gx = toX(tick);
                const gy = toY(tick);
                return (
                  <g key={`grid-${tick}`}>
                    <line
                      x1={gx}
                      y1={geom.padTop}
                      x2={gx}
                      y2={geom.svgH - geom.padBottom}
                      stroke="var(--chart-grid)"
                      strokeWidth="0.75"
                    />
                    <line
                      x1={geom.padX}
                      y1={gy}
                      x2={geom.svgW - geom.padX}
                      y2={gy}
                      stroke="var(--chart-grid)"
                      strokeWidth="0.75"
                    />
                  </g>
                );
              })}

            <line
              x1={geom.padX}
              y1={zeroY}
              x2={geom.svgW - geom.padX}
              y2={zeroY}
              stroke="var(--chart-axis)"
              strokeWidth={isFullscreen ? "1" : "0.75"}
              strokeDasharray="3 3"
            />
            <line
              x1={zeroX}
              y1={geom.padTop}
              x2={zeroX}
              y2={geom.svgH - geom.padBottom}
              stroke="var(--chart-axis)"
              strokeWidth={isFullscreen ? "1" : "0.75"}
              strokeDasharray="3 3"
            />

            {data.query_point &&
              topKPoints.map(({ point }) => (
                <line
                  key={`link-${point.chunk_id}`}
                  x1={toX(data.query_point!.x)}
                  y1={toY(data.query_point!.y)}
                  x2={toX(point.x)}
                  y2={toY(point.y)}
                  stroke="var(--side-a)"
                  strokeOpacity="0.32"
                  strokeWidth={isFullscreen ? "1.2" : "0.9"}
                  strokeDasharray="3 4"
                />
              ))}

            {/* Layer 1: Other chunks (expanded transparent hit target for reliable mouse/touch) */}
            {otherPoints.map((point) => {
              const cx = toX(point.x);
              const cy = toY(point.y);
              const active = isSelectedChunk(point.chunk_id);
              return (
                <g
                  key={point.chunk_id}
                  {...buildInteractiveProps(
                    `Chunk ${point.chunk_index}`,
                    () => activateSelection({ kind: "chunk", point, entry: null }),
                    () => hoverChunk(point, null),
                    clearHover
                  )}
                >
                  <circle cx={cx} cy={cy} r={isFullscreen ? 11 : 8} fill="transparent" />
                  <circle
                    className="marker-focus"
                    cx={cx}
                    cy={cy}
                    r={active ? otherActiveR : otherR}
                    fill={active ? "var(--text-primary)" : "var(--chart-point-muted)"}
                    fillOpacity={active ? 0.95 : 0.7}
                    stroke={active ? "var(--accent-primary)" : "transparent"}
                    strokeWidth={active ? 1.8 : 0}
                  />
                </g>
              );
            })}

            {/* Layer 2: Near-Miss cutoff chunks */}
            {nearMissPoints.map(({ point, entry }) => {
              const cx = toX(point.x);
              const cy = toY(point.y);
              const active = isSelectedChunk(point.chunk_id);
              return (
                <g
                  key={point.chunk_id}
                  {...buildInteractiveProps(
                    `Near-miss chunk rank ${entry.rank}`,
                    () => activateSelection({ kind: "chunk", point, entry }),
                    () => hoverChunk(point, entry),
                    clearHover
                  )}
                >
                  <circle cx={cx} cy={cy} r={isFullscreen ? 12 : 9} fill="transparent" />
                  <circle
                    className="marker-focus"
                    cx={cx}
                    cy={cy}
                    r={active ? nearMissActiveR : nearMissR}
                    fill="var(--status-warning)"
                    fillOpacity={0.94}
                    stroke={active ? "var(--text-primary)" : "var(--bg-pane)"}
                    strokeWidth={active ? 2 : 1.2}
                  />
                </g>
              );
            })}

            {/* Layer 3: Top-K retrieved chunks */}
            {topKPoints.map(({ point, entry }) => {
              const cx = toX(point.x);
              const cy = toY(point.y);
              const active = isSelectedChunk(point.chunk_id);
              return (
                <g
                  key={point.chunk_id}
                  {...buildInteractiveProps(
                    `Top-K chunk rank ${entry.rank}`,
                    () => activateSelection({ kind: "chunk", point, entry }),
                    () => hoverChunk(point, entry),
                    clearHover
                  )}
                >
                  <circle
                    className="marker-focus"
                    cx={cx}
                    cy={cy}
                    r={active ? topKActiveR : topKR}
                    fill="var(--side-a)"
                    stroke={active ? "var(--text-primary)" : "var(--bg-pane)"}
                    strokeWidth={active ? 2.2 : 1.3}
                  />
                  <text
                    x={cx}
                    y={cy + 0.5}
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill="var(--bg-pane)"
                    fontSize={isFullscreen ? "11" : "8.5"}
                    fontWeight="700"
                    className="pointer-events-none select-none"
                  >
                    {entry.rank}
                  </text>
                </g>
              );
            })}

            {/* Layer 4: Query point diamond */}
            {data.query_point && (
              <g
                {...buildInteractiveProps(
                  "Query embedding point",
                  () =>
                    activateSelection({
                      kind: "query",
                      query: data.query_point!.query,
                      x: data.query_point!.x,
                      y: data.query_point!.y,
                    }),
                  () => {
                    if (dragRef.current?.moved) return;
                    setHovered({
                      title: "Query Vector",
                      subtitle: data.query_point!.query.slice(0, isFullscreen ? 80 : 48),
                      scoreLabel: `(${data.query_point!.x.toFixed(2)}, ${data.query_point!.y.toFixed(2)})`,
                      px: toX(data.query_point!.x),
                      py: toY(data.query_point!.y),
                    });
                  },
                  clearHover
                )}
              >
                {(() => {
                  const qx = toX(data.query_point.x);
                  const qy = toY(data.query_point.y);
                  const d = selected?.kind === "query" ? queryActiveD : queryD;
                  const diamond = `${qx},${qy - d} ${qx + d},${qy} ${qx},${qy + d} ${qx - d},${qy}`;
                  return (
                    <>
                      <circle
                        cx={qx}
                        cy={qy}
                        r={d + (isFullscreen ? 6 : 4)}
                        fill="var(--status-danger)"
                        fillOpacity="0.18"
                      />
                      <polygon
                        className="marker-focus"
                        points={diamond}
                        fill="var(--status-danger)"
                        stroke={selected?.kind === "query" ? "var(--text-primary)" : "var(--bg-pane)"}
                        strokeWidth={selected?.kind === "query" ? 2.2 : 1.4}
                      />
                    </>
                  );
                })()}
              </g>
            )}
          </g>

          <text
            x={geom.svgW / 2}
            y={geom.svgH - (isFullscreen ? 12 : 7)}
            textAnchor="middle"
            fill="var(--chart-label)"
            fontSize={isFullscreen ? "11.5" : "9"}
            className="pointer-events-none select-none"
          >
            PC1 ({varX}%)
          </text>
          <text
            x={isFullscreen ? 16 : 10}
            y={geom.svgH / 2}
            textAnchor="middle"
            fill="var(--chart-label)"
            fontSize={isFullscreen ? "11.5" : "9"}
            transform={`rotate(-90 ${isFullscreen ? 16 : 10} ${geom.svgH / 2})`}
            className="pointer-events-none select-none"
          >
            PC2 ({varY}%)
          </text>
        </svg>

        {refreshing && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-lg bg-[var(--bg-canvas)]/70 backdrop-blur-[1px]">
            <Loader2 className="h-5 w-5 animate-spin text-[var(--accent-primary)]" />
          </div>
        )}

        {hovered && !dragging && (
          <div
            style={{ left: `${tooltipLeftPct}%` }}
            className={`pointer-events-none absolute z-10 -translate-x-1/2 rounded-md border border-[var(--border-strong)] bg-[var(--bg-pane)]/95 px-2.5 py-1.5 shadow-[var(--shadow-floating)] ${
              isFullscreen ? "max-w-[44%] text-xs" : "max-w-[64%] text-[10px]"
            } ${tooltipTop ? "bottom-12" : "top-3"}`}
          >
            <div className="flex items-center justify-between gap-2 font-semibold text-[var(--text-primary)]">
              <span className="truncate">{hovered.title}</span>
              {hovered.scoreLabel && (
                <span className="shrink-0 font-mono tabular-nums text-[var(--side-a)]">
                  {hovered.scoreLabel}
                </span>
              )}
            </div>
            <p className="truncate text-[var(--text-muted)]">{hovered.subtitle}</p>
          </div>
        )}
      </div>

      {!hideFooter && (
        <>
          {data.query_warning && (
            <div className="mt-2 flex items-start gap-1.5 rounded-lg bg-[var(--status-warning-soft)] px-2 py-1.5 text-[11px] text-[var(--status-warning)]">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{data.query_warning}</span>
            </div>
          )}

          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-[var(--text-muted)]">
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2 w-2 rotate-45 bg-[var(--status-danger)]" />
              Query
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-[var(--side-a)]" />
              Top-K (<span className="font-mono tabular-nums">{topKPoints.length}</span>)
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2 w-2 rounded-full bg-[var(--status-warning)]" />
              Near-Miss (<span className="font-mono tabular-nums">{nearMissPoints.length}</span>)
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-[var(--chart-point-muted)]" />
              Other (<span className="font-mono tabular-nums">{otherPoints.length}</span>)
            </span>
          </div>

          <div className="mt-1.5 flex items-center justify-between text-[10px] text-[var(--text-muted)]">
            <span className="font-mono tabular-nums">
              {data.projected_chunks}/{data.total_embedded_chunks} chunks
              {data.truncated ? " (capped)" : ""}
            </span>
            <Tooltip
              align="right"
              position="top"
              content="Combined share of embedding variance captured by the first two PCA axes (PC1 + PC2)."
            >
              <span className="cursor-help underline decoration-[var(--border-strong)] decoration-dotted underline-offset-2">
                PCA var: <span className="font-mono tabular-nums">{totalVar}%</span>
              </span>
            </Tooltip>
          </div>
        </>
      )}
    </>
  );
}
