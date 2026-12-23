import type { RetrievedChunk, VectorProjectionPoint } from "../../api/types";

export interface RoleEntry {
  role: "topk" | "near_miss";
  rank: number;
  chunk: RetrievedChunk;
}

export type SelectedVectorItem =
  | { kind: "query"; query: string; x: number; y: number }
  | { kind: "chunk"; point: VectorProjectionPoint; entry: RoleEntry | null };

interface VectorPointDetailCardProps {
  selected: SelectedVectorItem;
}

function formatScore(value: number | null | undefined, digits = 3): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
}

export function VectorPointDetailCard({ selected }: VectorPointDetailCardProps) {
  if (selected.kind === "query") {
    return (
      <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-xs">
        <div className="flex items-center justify-between gap-2">
          <span className="rounded border border-rose-500/40 bg-rose-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-rose-200">
            Query Vector
          </span>
          <span className="font-mono text-[10px] text-slate-400">
            ({selected.x.toFixed(3)}, {selected.y.toFixed(3)})
          </span>
        </div>
        <p className="leading-relaxed text-slate-200">{selected.query}</p>
      </div>
    );
  }

  const badgeClass =
    selected.entry?.role === "topk"
      ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
      : selected.entry?.role === "near_miss"
        ? "border-amber-500/40 bg-amber-500/15 text-amber-200"
        : "border-slate-700 bg-slate-800 text-slate-300";

  const badgeLabel =
    selected.entry?.role === "topk"
      ? `Top-K #${selected.entry.rank}`
      : selected.entry?.role === "near_miss"
        ? `Near-Miss #${selected.entry.rank}`
        : `Chunk #${selected.point.chunk_index}`;

  return (
    <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex items-center gap-1.5">
          <span
            className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${badgeClass}`}
          >
            {badgeLabel}
          </span>
          <span className="text-[10px] text-slate-400">{selected.point.chunk_level}</span>
        </div>
        <span className="font-mono text-[10px] text-slate-400">
          ({selected.point.x.toFixed(2)}, {selected.point.y.toFixed(2)})
        </span>
      </div>

      <div className="flex flex-wrap gap-x-2.5 gap-y-0.5 text-[11px] text-slate-400">
        {selected.point.page_number !== null && <span>Page {selected.point.page_number}</span>}
        <span className="font-mono">{selected.point.token_count} tok</span>
        {selected.point.section_path && (
          <span className="truncate text-slate-300">{selected.point.section_path}</span>
        )}
      </div>

      {selected.entry && (
        <div className="grid grid-cols-2 gap-1.5 rounded-lg border border-slate-800/80 bg-slate-950/70 p-2 font-mono text-[10px]">
          <div className="flex justify-between">
            <span className="text-slate-500">Dense</span>
            <span className="text-slate-200">{formatScore(selected.entry.chunk.dense_score)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-500">Sparse</span>
            <span className="text-slate-200">{formatScore(selected.entry.chunk.sparse_score)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-500">RRF</span>
            <span className="text-slate-200">{formatScore(selected.entry.chunk.rrf_score, 4)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-slate-500">Rerank</span>
            <span className="text-cyan-300">{formatScore(selected.entry.chunk.rerank_score)}</span>
          </div>
        </div>
      )}

      <p className="whitespace-pre-wrap break-words rounded-lg border border-slate-800/80 bg-slate-950/50 p-2 text-[11px] leading-relaxed text-slate-300">
        {selected.point.snippet}
      </p>
    </div>
  );
}
