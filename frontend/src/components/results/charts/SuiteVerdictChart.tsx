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
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Win / Tie / Loss Split by Suite
          </h3>
          <p className="text-[11px] text-slate-400">
            Head-to-head LLM Judge outcome distribution across each suite
          </p>
        </div>

        <div className="flex items-center gap-3 text-[11px]">
          <span className="inline-flex items-center gap-1 text-cyan-200">
            <span className="h-2 w-2 rounded-full bg-cyan-400" />
            <span>A Wins</span>
          </span>
          <span className="inline-flex items-center gap-1 text-slate-300">
            <span className="h-2 w-2 rounded-full bg-slate-600" />
            <span>Tie</span>
          </span>
          <span className="inline-flex items-center gap-1 text-indigo-200">
            <span className="h-2 w-2 rounded-full bg-indigo-400" />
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
              className="space-y-1.5 rounded-xl border border-slate-800/80 bg-slate-950/60 p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-medium text-slate-100">{suite.suiteLabel}</span>
                <span className="font-mono text-[11px] text-slate-300">
                  <span className="text-cyan-300">{suite.winsA}W</span>
                  {" · "}
                  <span className="text-slate-400">{suite.ties}T</span>
                  {" · "}
                  <span className="text-indigo-300">{suite.winsB}W</span>
                </span>
              </div>

              <div className="flex h-4 w-full overflow-hidden rounded-full bg-slate-900 ring-1 ring-slate-800">
                {pctA > 0 && (
                  <div
                    style={{ width: `${pctA}%` }}
                    title={`${sideALabel}: ${suite.winsA} wins (${Math.round(pctA)}%)`}
                    className="flex items-center justify-center bg-cyan-400/90 font-mono text-[10px] font-bold text-slate-950 transition-all"
                  >
                    {pctA >= 12 ? suite.winsA : ""}
                  </div>
                )}
                {pctT > 0 && (
                  <div
                    style={{ width: `${pctT}%` }}
                    title={`Ties: ${suite.ties} (${Math.round(pctT)}%)`}
                    className="flex items-center justify-center bg-slate-700 font-mono text-[10px] font-semibold text-slate-200 transition-all"
                  >
                    {pctT >= 12 ? suite.ties : ""}
                  </div>
                )}
                {pctB > 0 && (
                  <div
                    style={{ width: `${pctB}%` }}
                    title={`${sideBLabel}: ${suite.winsB} wins (${Math.round(pctB)}%)`}
                    className="flex items-center justify-center bg-indigo-400/90 font-mono text-[10px] font-bold text-slate-950 transition-all"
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
