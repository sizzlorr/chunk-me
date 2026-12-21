import { compositeScore } from "../parser/aggregate";
import type { ParsedArenaResultRun, SuiteSummary } from "../parser/types";

export function QuerySuiteHeatmap({
  queries,
  suites,
  runs,
  selectedRunId,
  onSelectRun,
}: {
  queries: string[];
  suites: SuiteSummary[];
  runs: ParsedArenaResultRun[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
}) {
  const cellLookup = new Map<string, ParsedArenaResultRun>();
  for (const run of runs) {
    cellLookup.set(`${run.query}::${run.suiteKey}`, run);
  }

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Query × Suite Verdict Matrix
          </h3>
          <p className="text-[11px] text-slate-400">
            Click any cell to inspect full Side A vs Side B answers, scores, and Judge reasoning
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800 text-[11px] text-slate-400">
              <th className="py-2 pr-3 font-medium">Question ({queries.length})</th>
              {suites.map((suite) => (
                <th
                  key={suite.suiteKey}
                  className="max-w-[180px] px-2 py-2 text-center font-medium leading-tight"
                >
                  <span className="line-clamp-2" title={suite.suiteLabel}>
                    {suite.suiteLabel}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {queries.map((query, idx) => (
              <tr key={query} className="hover:bg-slate-800/30">
                <td className="max-w-xs py-2 pr-3 text-slate-200">
                  <div className="flex items-start gap-1.5">
                    <span className="shrink-0 font-mono text-[10px] text-slate-500">
                      Q{idx + 1}
                    </span>
                    <span className="line-clamp-2 leading-snug" title={query}>
                      {query}
                    </span>
                  </div>
                </td>
                {suites.map((suite) => {
                  const run = cellLookup.get(`${query}::${suite.suiteKey}`);
                  if (!run) {
                    return (
                      <td key={suite.suiteKey} className="px-2 py-1.5 text-center text-slate-600">
                        —
                      </td>
                    );
                  }
                  const relA = run.evalA ? Math.round(run.evalA.answerRelevancy * 100) : null;
                  const relB = run.evalB ? Math.round(run.evalB.answerRelevancy * 100) : null;
                  const compA = compositeScore(run.evalA);
                  const compB = compositeScore(run.evalB);
                  const isSelected = selectedRunId === run.id;

                  const cellTone =
                    run.winner === "a"
                      ? "border-cyan-500/45 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25"
                      : run.winner === "b"
                        ? "border-indigo-500/45 bg-indigo-500/15 text-indigo-200 hover:bg-indigo-500/25"
                        : "border-slate-700/80 bg-slate-950/70 text-slate-300 hover:border-slate-500";

                  return (
                    <td key={suite.suiteKey} className="px-1.5 py-1.5 text-center">
                      <button
                        type="button"
                        onClick={() => onSelectRun(run.id)}
                        title={`Rel: A ${relA ?? "—"}% vs B ${relB ?? "—"}% | Composite: A ${
                          compA !== null ? Math.round(compA * 100) : "—"
                        }% vs B ${compB !== null ? Math.round(compB * 100) : "—"}%`}
                        className={`inline-flex w-full min-w-[92px] flex-col items-center rounded-lg border px-2 py-1 transition ${cellTone} ${
                          isSelected ? "ring-2 ring-cyan-400/70" : ""
                        }`}
                      >
                        <span className="font-mono text-[10px] font-bold uppercase">
                          {run.winner === "a"
                            ? "Side A"
                            : run.winner === "b"
                              ? "Side B"
                              : run.winner === "tie"
                                ? "Tie"
                                : "Done"}
                        </span>
                        <span className="font-mono text-[10px] opacity-85">
                          {relA ?? "—"}% / {relB ?? "—"}%
                        </span>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
