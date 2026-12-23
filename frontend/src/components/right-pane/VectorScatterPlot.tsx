import { AlertTriangle, Loader2 } from "lucide-react";
import { useMemo, useState, type KeyboardEvent } from "react";
import type { VectorProjectionPoint, VectorProjectionResponse } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";
import type { RoleEntry, SelectedVectorItem } from "./VectorPointDetailCard";

interface VectorScatterPlotProps {
  data: VectorProjectionResponse;
  roleByChunkId: ReadonlyMap<string, RoleEntry>;
  selected: SelectedVectorItem | null;
  refreshing: boolean;
  onSelect: (item: SelectedVectorItem) => void;
}

interface HoverInfo {
  title: string;
  subtitle: string;
  scoreLabel: string | null;
  px: number;
  py: number;
}

const SVG_W = 320;
const SVG_H = 260;
const PAD_X = 28;
const PAD_TOP = 20;
const PAD_BOTTOM = 26;
const PLOT_W = SVG_W - PAD_X * 2;
const PLOT_H = SVG_H - PAD_TOP - PAD_BOTTOM;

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
      "cursor-pointer outline-none focus-visible:[&_.marker-focus]:stroke-sky-300 focus-visible:[&_.marker-focus]:stroke-[2.5]",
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
}: VectorScatterPlotProps) {
  const [hovered, setHovered] = useState<HoverInfo | null>(null);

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

    const mapX = (x: number) => PAD_X + ((x - dMinX) / (dMaxX - dMinX)) * PLOT_W;
    const mapY = (y: number) => PAD_TOP + (1 - (y - dMinY) / (dMaxY - dMinY)) * PLOT_H;
    return { toX: mapX, toY: mapY, zeroX: mapX(0), zeroY: mapY(0) };
  }, [data]);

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

  const hoverChunk = (point: VectorProjectionPoint, entry: RoleEntry | null) => {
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
  const tooltipLeftPct = hovered ? Math.min(66, Math.max(34, (hovered.px / SVG_W) * 100)) : 50;
  const tooltipTop = hovered ? hovered.py < 70 : false;

  if (data.points.length === 0) {
    return (
      <div className="flex h-[180px] items-center justify-center text-xs text-slate-500">
        No embedded chunks found for this index.
      </div>
    );
  }

  return (
    <>
      <div className="relative">
        <svg
          viewBox={`0 0 ${SVG_W} ${SVG_H}`}
          className="w-full overflow-hidden rounded-lg border border-slate-800/80 bg-slate-950"
          role="group"
          aria-label="2D PCA scatter plot of chunk and query embeddings"
          onMouseLeave={clearHover}
        >
          <line
            x1={PAD_X}
            y1={zeroY}
            x2={SVG_W - PAD_X}
            y2={zeroY}
            stroke="#334155"
            strokeWidth="0.75"
            strokeDasharray="3 3"
          />
          <line
            x1={zeroX}
            y1={PAD_TOP}
            x2={zeroX}
            y2={SVG_H - PAD_BOTTOM}
            stroke="#334155"
            strokeWidth="0.75"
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
                stroke="#22d3ee"
                strokeOpacity="0.22"
                strokeWidth="0.9"
                strokeDasharray="2 3"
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
                  () => onSelect({ kind: "chunk", point, entry: null }),
                  () => hoverChunk(point, null),
                  clearHover
                )}
              >
                <circle cx={cx} cy={cy} r={8} fill="transparent" />
                <circle
                  className="marker-focus"
                  cx={cx}
                  cy={cy}
                  r={active ? 5.5 : 3.5}
                  fill={active ? "#e2e8f0" : "#94a3b8"}
                  fillOpacity={active ? 0.95 : 0.65}
                  stroke={active ? "#38bdf8" : "transparent"}
                  strokeWidth={active ? 1.5 : 0}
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
                  () => onSelect({ kind: "chunk", point, entry }),
                  () => hoverChunk(point, entry),
                  clearHover
                )}
              >
                <circle cx={cx} cy={cy} r={9} fill="transparent" />
                <circle
                  className="marker-focus"
                  cx={cx}
                  cy={cy}
                  r={active ? 7 : 5.5}
                  fill="#f59e0b"
                  fillOpacity={0.92}
                  stroke={active ? "#ffffff" : "#fef3c7"}
                  strokeWidth={active ? 2 : 1.1}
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
                  () => onSelect({ kind: "chunk", point, entry }),
                  () => hoverChunk(point, entry),
                  clearHover
                )}
              >
                <circle
                  className="marker-focus"
                  cx={cx}
                  cy={cy}
                  r={active ? 9 : 7.5}
                  fill="#06b6d4"
                  stroke={active ? "#ffffff" : "#ecfeff"}
                  strokeWidth={active ? 2 : 1.2}
                />
                <text
                  x={cx}
                  y={cy + 0.5}
                  textAnchor="middle"
                  dominantBaseline="central"
                  fill="#082f49"
                  fontSize="8.5"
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
                  onSelect({
                    kind: "query",
                    query: data.query_point!.query,
                    x: data.query_point!.x,
                    y: data.query_point!.y,
                  }),
                () =>
                  setHovered({
                    title: "Query Vector",
                    subtitle: data.query_point!.query.slice(0, 48),
                    scoreLabel: `(${data.query_point!.x.toFixed(2)}, ${data.query_point!.y.toFixed(2)})`,
                    px: toX(data.query_point!.x),
                    py: toY(data.query_point!.y),
                  }),
                clearHover
              )}
            >
              {(() => {
                const qx = toX(data.query_point.x);
                const qy = toY(data.query_point.y);
                const d = selected?.kind === "query" ? 9 : 7.5;
                const diamond = `${qx},${qy - d} ${qx + d},${qy} ${qx},${qy + d} ${qx - d},${qy}`;
                return (
                  <>
                    <circle cx={qx} cy={qy} r={d + 4} fill="#f43f5e" fillOpacity="0.18" />
                    <polygon
                      className="marker-focus"
                      points={diamond}
                      fill="#f43f5e"
                      stroke={selected?.kind === "query" ? "#ffffff" : "#fff1f2"}
                      strokeWidth={selected?.kind === "query" ? 2 : 1.3}
                    />
                  </>
                );
              })()}
            </g>
          )}

          <text
            x={SVG_W / 2}
            y={SVG_H - 7}
            textAnchor="middle"
            fill="#94a3b8"
            fontSize="9"
            className="pointer-events-none select-none"
          >
            PC1 ({varX}%)
          </text>
          <text
            x={10}
            y={SVG_H / 2}
            textAnchor="middle"
            fill="#94a3b8"
            fontSize="9"
            transform={`rotate(-90 10 ${SVG_H / 2})`}
            className="pointer-events-none select-none"
          >
            PC2 ({varY}%)
          </text>
        </svg>

        {refreshing && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-lg bg-slate-950/55 backdrop-blur-[1px]">
            <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
          </div>
        )}

        {hovered && (
          <div
            style={{ left: `${tooltipLeftPct}%` }}
            className={`pointer-events-none absolute z-10 max-w-[64%] -translate-x-1/2 rounded-md border border-slate-700 bg-slate-900/95 px-2 py-1 text-[10px] shadow-lg ${
              tooltipTop ? "bottom-8" : "top-2"
            }`}
          >
            <div className="flex items-center justify-between gap-2 font-semibold text-slate-100">
              <span className="truncate">{hovered.title}</span>
              {hovered.scoreLabel && (
                <span className="shrink-0 font-mono text-cyan-300">{hovered.scoreLabel}</span>
              )}
            </div>
            <p className="truncate text-slate-400">{hovered.subtitle}</p>
          </div>
        )}
      </div>

      {data.query_warning && (
        <div className="mt-2 flex items-start gap-1.5 rounded-lg border border-amber-500/30 bg-amber-950/25 px-2 py-1.5 text-[11px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
          <span>{data.query_warning}</span>
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-slate-400">
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-2 w-2 rotate-45 bg-rose-500" />
          Query
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-2.5 w-2.5 rounded-full bg-cyan-500" />
          Top-K ({topKPoints.length})
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-2 w-2 rounded-full bg-amber-500" />
          Near-Miss ({nearMissPoints.length})
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="inline-block h-1.5 w-1.5 rounded-full bg-slate-400" />
          Other ({otherPoints.length})
        </span>
      </div>

      <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-500">
        <span className="font-mono">
          {data.projected_chunks}/{data.total_embedded_chunks} chunks
          {data.truncated ? " (capped)" : ""}
        </span>
        <Tooltip
          align="right"
          position="top"
          content="Combined share of embedding variance captured by the first two PCA axes (PC1 + PC2)."
        >
          <span className="cursor-help font-mono underline decoration-slate-700 decoration-dotted underline-offset-2">
            PCA var: {totalVar}%
          </span>
        </Tooltip>
      </div>
    </>
  );
}
