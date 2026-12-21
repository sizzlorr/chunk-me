import type { FailureBucketName, FailureTaxonomySummary } from "../../../api/types";

const FAILURE_BUCKETS: Array<{ key: FailureBucketName; label: string; hint: string }> = [
  {
    key: "reranker_demotion",
    label: "Reranker Demotion",
    hint: "Relevant chunk ranked in raw top-K but dropped after reranking",
  },
  {
    key: "cutoff_miss",
    label: "Cutoff Miss",
    hint: "Relevant chunk landed in near-miss window just below top-K cutoff",
  },
  {
    key: "retrieval_or_chunking_miss",
    label: "Retrieval / Chunking Miss",
    hint: "Relevant evidence absent from retrieved and near-miss chunks",
  },
  {
    key: "synthesis_or_citation_error",
    label: "Synthesis / Citation Error",
    hint: "Low faithfulness or invalid inline [n] citations despite context",
  },
  {
    key: "abstention_error",
    label: "Abstention Error",
    hint: "Answered unanswerable probe or falsely abstained on answerable query",
  },
];

export function FailureTaxonomyChart({
  taxonomy,
  sideALabel,
  sideBLabel,
}: {
  taxonomy: FailureTaxonomySummary;
  sideALabel: string;
  sideBLabel: string;
}) {
  const maxCount = Math.max(
    1,
    ...FAILURE_BUCKETS.flatMap((bucket) => [
      taxonomy.side_a[bucket.key],
      taxonomy.side_b[bucket.key],
    ])
  );

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4 xl:col-span-2">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Deterministic 5-Bucket Failure Taxonomy
          </h3>
          <p className="text-[11px] text-slate-400">
            Root-cause failure breakdown across Side A ({taxonomy.side_a.total_failures} failed) vs
            Side B ({taxonomy.side_b.total_failures} failed)
          </p>
        </div>
        <div className="flex items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1.5 text-cyan-200">
            <span className="h-2.5 w-2.5 rounded-sm bg-cyan-400" />
            <span>A: {sideALabel}</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-indigo-200">
            <span className="h-2.5 w-2.5 rounded-sm bg-indigo-400" />
            <span>B: {sideBLabel}</span>
          </span>
        </div>
      </div>

      {taxonomy.combined.total_failures === 0 ? (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 px-4 py-3 text-xs text-emerald-200">
          Zero failure cases detected across faithfulness, relevancy, citations, or abstention probes.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 lg:grid-cols-5">
          {FAILURE_BUCKETS.map((bucket) => {
            const countA = taxonomy.side_a[bucket.key];
            const countB = taxonomy.side_b[bucket.key];
            return (
              <div
                key={bucket.key}
                title={bucket.hint}
                className="flex flex-col justify-between rounded-xl border border-slate-800/80 bg-slate-950/60 p-3 text-xs"
              >
                <div className="space-y-1">
                  <div className="font-semibold text-slate-100">{bucket.label}</div>
                  <p className="text-[11px] leading-snug text-slate-400">{bucket.hint}</p>
                </div>
                <div className="mt-3 space-y-1.5 font-mono text-[11px]">
                  <div className="flex items-center gap-2">
                    <span className="w-4 text-cyan-300">A</span>
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-900">
                      <div
                        style={{ width: `${(countA / maxCount) * 100}%` }}
                        className="h-full bg-cyan-400/90"
                      />
                    </div>
                    <span className="w-5 text-right text-cyan-200">{countA}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="w-4 text-indigo-300">B</span>
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-900">
                      <div
                        style={{ width: `${(countB / maxCount) * 100}%` }}
                        className="h-full bg-indigo-400/90"
                      />
                    </div>
                    <span className="w-5 text-right text-indigo-200">{countB}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
