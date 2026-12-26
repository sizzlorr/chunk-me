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
      <div className="space-y-2 rounded-xl bg-[var(--bg-surface)] p-3 text-xs">
        <div className="flex items-center justify-between gap-2">
          <span className="rounded bg-[var(--status-danger-soft)] px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[var(--status-danger)]">
            Query Vector
          </span>
          <span className="font-mono text-[10px] tabular-nums text-[var(--text-muted)]">
            ({selected.x.toFixed(3)}, {selected.y.toFixed(3)})
          </span>
        </div>
        <p className="leading-relaxed text-[var(--text-primary)]">{selected.query}</p>
      </div>
    );
  }

  const badgeClass =
    selected.entry?.role === "topk"
      ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
      : selected.entry?.role === "near_miss"
        ? "bg-[var(--status-warning-soft)] text-[var(--status-warning)]"
        : "bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)]";

  const badgeLabel =
    selected.entry?.role === "topk"
      ? `Top-K #${selected.entry.rank}`
      : selected.entry?.role === "near_miss"
        ? `Near-Miss #${selected.entry.rank}`
        : `Chunk #${selected.point.chunk_index}`;

  return (
    <div className="space-y-2 rounded-xl bg-[var(--bg-surface)] p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <div className="flex items-center gap-1.5">
          <span
            className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${badgeClass}`}
          >
            {badgeLabel}
          </span>
          <span className="text-[10px] text-[var(--text-muted)]">
            {selected.point.chunk_level}
          </span>
        </div>
        <span className="font-mono text-[10px] tabular-nums text-[var(--text-muted)]">
          ({selected.point.x.toFixed(2)}, {selected.point.y.toFixed(2)})
        </span>
      </div>

      <div className="flex flex-wrap gap-x-2.5 gap-y-0.5 text-[11px] text-[var(--text-muted)]">
        {selected.point.page_number !== null && (
          <span>
            Page <span className="font-mono tabular-nums">{selected.point.page_number}</span>
          </span>
        )}
        <span>
          <span className="font-mono tabular-nums">{selected.point.token_count}</span> tok
        </span>
        {selected.point.section_path && (
          <span className="truncate text-[var(--text-secondary)]">
            {selected.point.section_path}
          </span>
        )}
      </div>

      {selected.entry && (
        <div className="grid grid-cols-2 gap-x-3 gap-y-1 border-y border-[var(--border-subtle)] py-1.5 text-[11px]">
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">Dense</span>
            <span className="font-mono tabular-nums text-[var(--text-primary)]">
              {formatScore(selected.entry.chunk.dense_score)}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">Sparse</span>
            <span className="font-mono tabular-nums text-[var(--text-primary)]">
              {formatScore(selected.entry.chunk.sparse_score)}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">RRF</span>
            <span className="font-mono tabular-nums text-[var(--text-primary)]">
              {formatScore(selected.entry.chunk.rrf_score, 4)}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">Rerank</span>
            <span className="font-mono tabular-nums text-[var(--side-a)]">
              {formatScore(selected.entry.chunk.rerank_score)}
            </span>
          </div>
        </div>
      )}

      <p className="whitespace-pre-wrap break-words text-[11px] leading-relaxed text-[var(--text-secondary)]">
        {selected.point.snippet}
      </p>
    </div>
  );
}
