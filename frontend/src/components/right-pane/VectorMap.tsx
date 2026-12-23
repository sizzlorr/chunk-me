import { AlertTriangle, Compass, Loader2, RefreshCw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type {
  ArenaRunRead,
  ArenaSide,
  IndexJobStatus,
  RetrievedChunk,
  VectorProjectionPoint,
  VectorProjectionResponse,
} from "../../api/types";
import { formatStrategyType } from "../../utils/format";

interface VectorMapProps {
  documentId: string | null;
  selectedRun: ArenaRunRead | null;
  indexes: IndexJobStatus[];
  indexNameById?: ReadonlyMap<string, string>;
  strategyNameA: string;
  strategyNameB: string;
}

type MarkerRole = "topk" | "near_miss" | "other";

interface RoleEntry {
  role: "topk" | "near_miss";
  rank: number;
  chunk: RetrievedChunk;
}

type SelectedItem =
  | { kind: "query"; query: string; x: number; y: number }
  | { kind: "chunk"; point: VectorProjectionPoint; entry: RoleEntry | null };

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

function formatScore(value: number | null | undefined, digits = 3): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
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

export function VectorMap({
  documentId,
  selectedRun,
  indexes,
  indexNameById,
  strategyNameA,
  strategyNameB,
}: VectorMapProps) {
  const readyIndexes = useMemo(() => indexes.filter((idx) => idx.status === "ready"), [indexes]);
  const [activeSide, setActiveSide] = useState<ArenaSide>("a");
  const [fallbackIndexId, setFallbackIndexId] = useState<string>("");
  const [data, setData] = useState<VectorProjectionResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [selected, setSelected] = useState<SelectedItem | null>(null);
  const [hovered, setHovered] = useState<HoverInfo | null>(null);

  const hasDualRetrieval = Boolean(selectedRun && selectedRun.retrieval_b !== null);

  useEffect(() => {
    setActiveSide("a");
    setSelected(null);
    setHovered(null);
  }, [selectedRun?.id]);

  useEffect(() => {
    if (readyIndexes.length === 0) {
      setFallbackIndexId("");
      return;
    }
    if (!readyIndexes.some((idx) => idx.id === fallbackIndexId)) {
      setFallbackIndexId(readyIndexes[0].id);
    }
  }, [fallbackIndexId, readyIndexes]);

  const activeDocumentId = selectedRun?.document_id ?? documentId;
  const activeIndexId = useMemo(() => {
    if (selectedRun) {
      if (hasDualRetrieval && activeSide === "b" && selectedRun.index_b_id) {
        return selectedRun.index_b_id;
      }
      return selectedRun.index_a_id;
    }
    return fallbackIndexId || null;
  }, [activeSide, fallbackIndexId, hasDualRetrieval, selectedRun]);

  const activeQuery = selectedRun?.query ?? null;

  const activeSnapshot = useMemo(() => {
    if (!selectedRun) {
      return null;
    }
    if (hasDualRetrieval && activeSide === "b" && selectedRun.retrieval_b) {
      return selectedRun.retrieval_b;
    }
    return selectedRun.retrieval_a;
  }, [activeSide, hasDualRetrieval, selectedRun]);

  useEffect(() => {
    if (!activeDocumentId || !activeIndexId) {
      setData(null);
      setError(null);
      setLoading(false);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setSelected(null);
    setHovered(null);

    apiClient
      .getIndexProjection(activeDocumentId, activeIndexId, activeQuery, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setData(res);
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
        setError(message);
        setData(null);
        setLoading(false);
      });

    return () => controller.abort();
  }, [activeDocumentId, activeIndexId, activeQuery, reloadNonce]);

  // Register both source_chunk_id (embedded child) and chunk_id (hydrated parent) so
  // parent_child retrieval hits highlight the exact child vectors in PCA space.
  const roleByChunkId = useMemo(() => {
    const map = new Map<string, RoleEntry>();
    if (!activeSnapshot) {
      return map;
    }
    activeSnapshot.chunks.forEach((chunk, idx) => {
      const entry: RoleEntry = { role: "topk", rank: idx + 1, chunk };
      if (!map.has(chunk.source_chunk_id)) {
        map.set(chunk.source_chunk_id, entry);
      }
      if (!map.has(chunk.chunk_id)) {
        map.set(chunk.chunk_id, entry);
      }
    });
    for (const chunk of activeSnapshot.near_miss_chunks ?? []) {
      const entry: RoleEntry = { role: "near_miss", rank: chunk.final_rank, chunk };
      if (!map.has(chunk.source_chunk_id)) {
        map.set(chunk.source_chunk_id, entry);
      }
      if (!map.has(chunk.chunk_id)) {
        map.set(chunk.chunk_id, entry);
      }
    }
    return map;
  }, [activeSnapshot]);

  const { toX, toY, zeroX, zeroY } = useMemo(() => {
    let minX = -1;
    let maxX = 1;
    let minY = -1;
    let maxY = 1;
    if (data) {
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

    return {
      toX: mapX,
      toY: mapY,
      zeroX: mapX(0),
      zeroY: mapY(0),
    };
  }, [data]);

  const { otherPoints, nearMissPoints, topKPoints } = useMemo(() => {
    const other: VectorProjectionPoint[] = [];
    const nearMiss: Array<{ point: VectorProjectionPoint; entry: RoleEntry }> = [];
    const topK: Array<{ point: VectorProjectionPoint; entry: RoleEntry }> = [];
    if (!data) {
      return { otherPoints: other, nearMissPoints: nearMiss, topKPoints: topK };
    }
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
  }, [data, roleByChunkId]);

  if (!activeDocumentId || (!activeIndexId && readyIndexes.length === 0)) {
    return (
      <div className="flex h-full items-center justify-center p-2 text-center">
        <div className="space-y-2 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-5">
          <Compass className="mx-auto h-6 w-6 text-cyan-400/80" />
          <p className="text-sm leading-relaxed text-slate-400">
            Select a document with a ready index or run an Arena query to explore its 2D embedding
            space.
          </p>
        </div>
      </div>
    );
  }

  const varX = data ? (data.explained_variance_ratio[0] * 100).toFixed(1) : "0.0";
  const varY = data ? (data.explained_variance_ratio[1] * 100).toFixed(1) : "0.0";
  const sideLabelA =
    selectedRun?.mode === "ablation" ? `Side A · ${strategyNameA}` : strategyNameA;
  const sideLabelB =
    selectedRun?.mode === "ablation" ? `Side B · ${strategyNameB}` : strategyNameB;

  const isSelectedChunk = (chunkId: string) =>
    selected?.kind === "chunk" && selected.point.chunk_id === chunkId;

  const handleChunkHover = (point: VectorProjectionPoint, entry: RoleEntry | null) => {
    const role: MarkerRole = entry ? entry.role : "other";
    const title =
      role === "topk"
        ? `Top-K #${entry?.rank}`
        : role === "near_miss"
          ? `Near-Miss #${entry?.rank}`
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

  const tooltipLeftPct = hovered ? Math.min(72, Math.max(28, (hovered.px / SVG_W) * 100)) : 50;
  const tooltipTop = hovered ? hovered.py < 70 : false;

  return (
    <div className="space-y-3">
      {hasDualRetrieval ? (
        <div className="grid grid-cols-2 gap-1 rounded-lg border border-slate-800 bg-slate-900/70 p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => setActiveSide("a")}
            className={`truncate rounded-md px-2 py-1 font-medium transition ${
              activeSide === "a"
                ? "bg-cyan-500/20 text-cyan-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
            title={sideLabelA}
          >
            {sideLabelA}
          </button>
          <button
            type="button"
            onClick={() => setActiveSide("b")}
            className={`truncate rounded-md px-2 py-1 font-medium transition ${
              activeSide === "b"
                ? "bg-indigo-500/20 text-indigo-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
            title={sideLabelB}
          >
            {sideLabelB}
          </button>
        </div>
      ) : !selectedRun && readyIndexes.length > 1 ? (
        <label className="block space-y-1">
          <span className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Index
          </span>
          <select
            value={fallbackIndexId}
            onChange={(e) => setFallbackIndexId(e.target.value)}
            className="w-full rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            {readyIndexes.map((idx) => (
              <option key={idx.id} value={idx.id}>
                {indexNameById?.get(idx.id) ?? idx.name ?? formatStrategyType(idx.strategy)}
              </option>
            ))}
          </select>
        </label>
      ) : null}

      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-2.5">
        <div className="mb-2 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
            <Compass className="h-3.5 w-3.5 text-cyan-400" />
            <span>2D PCA Vector Space</span>
          </div>
          <div className="flex items-center gap-1.5">
            {data?.cached && (
              <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                Cached
              </span>
            )}
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              disabled={loading}
              aria-label="Refresh vector projection"
              className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-slate-800 text-slate-400 transition hover:bg-slate-800 hover:text-slate-200 disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            </button>
          </div>
        </div>

        {loading && !data ? (
          <div className="flex h-[240px] flex-col items-center justify-center gap-2 text-xs text-slate-400">
            <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
            <span>Projecting 768-dim embeddings…</span>
          </div>
        ) : error ? (
          <div className="flex h-[200px] flex-col items-center justify-center gap-2.5 rounded-lg border border-rose-500/30 bg-rose-950/20 p-3 text-center">
            <AlertTriangle className="h-5 w-5 text-rose-400" />
            <p className="text-xs text-rose-200">{error}</p>
            <button
              type="button"
              onClick={() => setReloadNonce((n) => n + 1)}
              className="rounded-md border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 text-xs font-medium text-rose-100 transition hover:bg-rose-500/25"
            >
              Retry
            </button>
          </div>
        ) : data && data.points.length === 0 ? (
          <div className="flex h-[180px] items-center justify-center text-xs text-slate-500">
            No embedded chunks found for this index.
          </div>
        ) : data ? (
          <div className="relative">
            <svg
              viewBox={`0 0 ${SVG_W} ${SVG_H}`}
              className="w-full overflow-hidden rounded-lg border border-slate-800/80 bg-slate-950"
              role="img"
              aria-label="2D PCA scatter plot of chunk and query embeddings"
              onMouseLeave={() => setHovered(null)}
            >
              {/* Grid and origin crosshairs */}
              <rect x={PAD_X} y={PAD_TOP} width={PLOT_W} height={PLOT_H} fill="none" />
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

              {/* Subtle links from query point to Top-K markers */}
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

              {/* Layer 1: Other chunks */}
              {otherPoints.map((point) => {
                const cx = toX(point.x);
                const cy = toY(point.y);
                const active = isSelectedChunk(point.chunk_id);
                return (
                  <circle
                    key={point.chunk_id}
                    cx={cx}
                    cy={cy}
                    r={active ? 5 : 3}
                    fill={active ? "#e2e8f0" : "#64748b"}
                    fillOpacity={active ? 0.95 : 0.45}
                    stroke={active ? "#38bdf8" : "none"}
                    strokeWidth={active ? 1.5 : 0}
                    className="cursor-pointer outline-none"
                    tabIndex={0}
                    role="button"
                    aria-label={`Chunk ${point.chunk_index}`}
                    onMouseEnter={() => handleChunkHover(point, null)}
                    onFocus={() => handleChunkHover(point, null)}
                    onBlur={() => setHovered(null)}
                    onClick={() => setSelected({ kind: "chunk", point, entry: null })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelected({ kind: "chunk", point, entry: null });
                      }
                    }}
                  />
                );
              })}

              {/* Layer 2: Near-Miss cutoff chunks */}
              {nearMissPoints.map(({ point, entry }) => {
                const cx = toX(point.x);
                const cy = toY(point.y);
                const active = isSelectedChunk(point.chunk_id);
                return (
                  <circle
                    key={point.chunk_id}
                    cx={cx}
                    cy={cy}
                    r={active ? 7 : 5.5}
                    fill="#f59e0b"
                    fillOpacity={0.9}
                    stroke={active ? "#ffffff" : "#fef3c7"}
                    strokeWidth={active ? 2 : 1.1}
                    className="cursor-pointer outline-none"
                    tabIndex={0}
                    role="button"
                    aria-label={`Near-miss chunk rank ${entry.rank}`}
                    onMouseEnter={() => handleChunkHover(point, entry)}
                    onFocus={() => handleChunkHover(point, entry)}
                    onBlur={() => setHovered(null)}
                    onClick={() => setSelected({ kind: "chunk", point, entry })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelected({ kind: "chunk", point, entry });
                      }
                    }}
                  />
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
                    className="cursor-pointer outline-none"
                    tabIndex={0}
                    role="button"
                    aria-label={`Top-K chunk rank ${entry.rank}`}
                    onMouseEnter={() => handleChunkHover(point, entry)}
                    onFocus={() => handleChunkHover(point, entry)}
                    onBlur={() => setHovered(null)}
                    onClick={() => setSelected({ kind: "chunk", point, entry })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelected({ kind: "chunk", point, entry });
                      }
                    }}
                  >
                    <circle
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
              {data.query_point && (() => {
                const qx = toX(data.query_point.x);
                const qy = toY(data.query_point.y);
                const d = selected?.kind === "query" ? 9 : 7.5;
                const diamondPoints = `${qx},${qy - d} ${qx + d},${qy} ${qx},${qy + d} ${qx - d},${qy}`;
                return (
                  <g
                    className="cursor-pointer outline-none"
                    tabIndex={0}
                    role="button"
                    aria-label="Query embedding point"
                    onMouseEnter={() =>
                      setHovered({
                        title: "Query Vector",
                        subtitle: data.query_point!.query.slice(0, 48),
                        scoreLabel: `(${data.query_point!.x.toFixed(2)}, ${data.query_point!.y.toFixed(2)})`,
                        px: qx,
                        py: qy,
                      })
                    }
                    onFocus={() =>
                      setHovered({
                        title: "Query Vector",
                        subtitle: data.query_point!.query.slice(0, 48),
                        scoreLabel: `(${data.query_point!.x.toFixed(2)}, ${data.query_point!.y.toFixed(2)})`,
                        px: qx,
                        py: qy,
                      })
                    }
                    onBlur={() => setHovered(null)}
                    onClick={() =>
                      setSelected({
                        kind: "query",
                        query: data.query_point!.query,
                        x: data.query_point!.x,
                        y: data.query_point!.y,
                      })
                    }
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelected({
                          kind: "query",
                          query: data.query_point!.query,
                          x: data.query_point!.x,
                          y: data.query_point!.y,
                        });
                      }
                    }}
                  >
                    <circle cx={qx} cy={qy} r={d + 4} fill="#f43f5e" fillOpacity="0.18" />
                    <polygon
                      points={diamondPoints}
                      fill="#f43f5e"
                      stroke={selected?.kind === "query" ? "#ffffff" : "#fff1f2"}
                      strokeWidth={selected?.kind === "query" ? 2 : 1.3}
                    />
                  </g>
                );
              })()}

              {/* Axis captions */}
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

            {hovered && (
              <div
                style={{ left: `${tooltipLeftPct}%` }}
                className={`pointer-events-none absolute z-10 max-w-[80%] -translate-x-1/2 rounded-md border border-slate-700 bg-slate-900/95 px-2 py-1 text-[10px] shadow-lg ${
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
        ) : null}

        {data?.query_warning && (
          <div className="mt-2 flex items-start gap-1.5 rounded-lg border border-amber-500/30 bg-amber-950/25 px-2 py-1.5 text-[11px] text-amber-200">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
            <span>{data.query_warning}</span>
          </div>
        )}

        {/* Legend */}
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
            <span className="inline-block h-1.5 w-1.5 rounded-full bg-slate-500" />
            Other ({otherPoints.length})
          </span>
        </div>

        {data && (
          <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-500">
            <span>
              {data.projected_chunks}/{data.total_embedded_chunks} chunks
              {data.truncated ? " (capped)" : ""}
            </span>
            <span>
              PCA var: {(Number(varX) + Number(varY)).toFixed(1)}%
            </span>
          </div>
        )}
      </div>

      {selected && (
        <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-xs">
          {selected.kind === "query" ? (
            <>
              <div className="flex items-center justify-between gap-2">
                <span className="rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-200">
                  Query Vector
                </span>
                <span className="font-mono text-[10px] text-slate-400">
                  ({selected.x.toFixed(3)}, {selected.y.toFixed(3)})
                </span>
              </div>
              <p className="leading-relaxed text-slate-200">{selected.query}</p>
            </>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex items-center gap-1.5">
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                      selected.entry?.role === "topk"
                        ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                        : selected.entry?.role === "near_miss"
                          ? "border-amber-500/40 bg-amber-500/15 text-amber-200"
                          : "border-slate-700 bg-slate-800 text-slate-300"
                    }`}
                  >
                    {selected.entry?.role === "topk"
                      ? `Top-K #${selected.entry.rank}`
                      : selected.entry?.role === "near_miss"
                        ? `Near-Miss #${selected.entry.rank}`
                        : `Chunk #${selected.point.chunk_index}`}
                  </span>
                  <span className="text-[10px] text-slate-400">{selected.point.chunk_level}</span>
                </div>
                <span className="font-mono text-[10px] text-slate-400">
                  ({selected.point.x.toFixed(2)}, {selected.point.y.toFixed(2)})
                </span>
              </div>

              <div className="flex flex-wrap gap-x-2.5 gap-y-0.5 text-[11px] text-slate-400">
                {selected.point.page_number !== null && (
                  <span>Page {selected.point.page_number}</span>
                )}
                <span>{selected.point.token_count} tok</span>
                {selected.point.section_path && (
                  <span className="truncate text-slate-300">{selected.point.section_path}</span>
                )}
              </div>

              {selected.entry && (
                <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-slate-800/80 bg-slate-950/70 p-2 font-mono text-[10px]">
                  <div className="flex justify-between">
                    <span className="text-slate-500">Dense</span>
                    <span className="text-slate-200">
                      {formatScore(selected.entry.chunk.dense_score)}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Sparse</span>
                    <span className="text-slate-200">
                      {formatScore(selected.entry.chunk.sparse_score)}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">RRF</span>
                    <span className="text-slate-200">
                      {formatScore(selected.entry.chunk.rrf_score, 4)}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Rerank</span>
                    <span className="text-cyan-300">
                      {formatScore(selected.entry.chunk.rerank_score)}
                    </span>
                  </div>
                </div>
              )}

              <p className="whitespace-pre-wrap break-words rounded-lg border border-slate-800/80 bg-slate-950/50 p-2 text-[11px] leading-relaxed text-slate-300">
                {selected.point.snippet}
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
