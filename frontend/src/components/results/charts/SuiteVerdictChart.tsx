import type { SuiteSummary } from "../parser/types";

export function SuiteVerdictChart({
  suites,
  sideALabel,
  sideBLabel,
}: {
  suites: SuiteSummary[];
  sideALabel: string;
  sideBLabel: string;
}) {
  return (
    <div className="flex flex-col rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-4 [box-shadow:var(--shadow-pane)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Win / tie / loss split by suite
          </h3>
          <p className="text-[11px] text-[var(--text-muted)]">
            Head-to-head LLM Judge outcome distribution across each suite
          </p>
        </div>

        <div className="flex items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1 text-[var(--side-a)]">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: "var(--side-a)" }}
            />
            <span>A Wins</span>
          </span>
          <span className="inline-flex items-center gap-1 text-[var(--text-secondary)]">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: "var(--chart-point-muted)" }}
            />
            <span>Tie</span>
          </span>
          <span className="inline-flex items-center gap-1 text-[var(--side-b)]">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: "var(--side-b)" }}
            />
            <span>B Wins</span>
          </span>
        </div>
      </div>

      <div className="flex-1 space-y-3">
        {suites.map((suite) => {
          const total = Math.max(1, suite.winsA + suite.ties + suite.winsB);
          const pctA = (suite.winsA / total) * 100;
          const pctT = (suite.ties / total) * 100;
          const pctB = (suite.winsB / total) * 100;

          return (
            <div
              key={suite.suiteKey}
              className="space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-[var(--text-primary)]">{suite.suiteLabel}</span>
                <span className="font-mono text-[11px] text-[var(--text-secondary)]">
                  <span className="text-[var(--side-a)]">{suite.winsA}W</span>
                  {" · "}
                  <span className="text-[var(--text-muted)]">{suite.ties}T</span>
                  {" · "}
                  <span className="text-[var(--side-b)]">{suite.winsB}W</span>
                </span>
              </div>

              <div className="flex h-4 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)] ring-1 ring-[var(--border-subtle)]">
                {pctA > 0 && (
                  <div
                    style={{ width: `${pctA}%`, backgroundColor: "var(--side-a)" }}
                    title={`${sideALabel}: ${suite.winsA} wins (${Math.round(pctA)}%)`}
                    className="flex items-center justify-center font-mono text-[10px] font-bold text-[var(--bg-pane)] transition-all"
                  >
                    {pctA >= 12 ? suite.winsA : ""}
                  </div>
                )}
                {pctT > 0 && (
                  <div
                    style={{ width: `${pctT}%` }}
                    title={`Ties: ${suite.ties} (${Math.round(pctT)}%)`}
                    className="flex items-center justify-center bg-[var(--bg-hover)] font-mono text-[10px] font-semibold text-[var(--text-primary)] transition-all"
                  >
                    {pctT >= 12 ? suite.ties : ""}
                  </div>
                )}
                {pctB > 0 && (
                  <div
                    style={{ width: `${pctB}%`, backgroundColor: "var(--side-b)" }}
                    title={`${sideBLabel}: ${suite.winsB} wins (${Math.round(pctB)}%)`}
                    className="flex items-center justify-center font-mono text-[10px] font-bold text-[var(--bg-pane)] transition-all"
                  >
                    {pctB >= 12 ? suite.winsB : ""}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
