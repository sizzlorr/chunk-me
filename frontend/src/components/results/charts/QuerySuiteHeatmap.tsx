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
    <div className="flex flex-col rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-4 [box-shadow:var(--shadow-pane)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Query × suite verdict matrix
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            Click any cell to inspect full Side A vs Side B answers, scores, and Judge reasoning
          </p>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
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
          <tbody className="divide-y divide-[var(--border-subtle)]">
            {queries.map((query, idx) => (
              <tr key={query} className="hover:bg-[var(--bg-hover)]/60">
                <td className="max-w-xs py-2 pr-3 text-[var(--text-primary)]">
                  <div className="flex items-start gap-1.5">
                    <span className="shrink-0 font-mono text-[10px] text-[var(--text-muted)]">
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
                      <td
                        key={suite.suiteKey}
                        className="px-2 py-1.5 text-center text-[var(--text-muted)]"
                      >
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
                      ? "border-[var(--side-a)]/40 bg-[var(--side-a-soft)] text-[var(--side-a)] hover:opacity-85"
                      : run.winner === "b"
                        ? "border-[var(--side-b)]/40 bg-[var(--side-b-soft)] text-[var(--side-b)] hover:opacity-85"
                        : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:border-[var(--border-strong)]";

                  return (
                    <td key={suite.suiteKey} className="px-1.5 py-1.5 text-center">
                      <button
                        type="button"
                        onClick={() => onSelectRun(run.id)}
                        title={`Rel: A ${relA ?? "—"}% vs B ${relB ?? "—"}% | Composite: A ${
                          compA !== null ? Math.round(compA * 100) : "—"
                        }% vs B ${compB !== null ? Math.round(compB * 100) : "—"}%`}
                        className={`inline-flex w-full min-w-[92px] cursor-pointer flex-col items-center rounded-xl border px-2 py-1 transition ${cellTone} ${
                          isSelected ? "ring-2 ring-[var(--accent-primary)]" : ""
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
