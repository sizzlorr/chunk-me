import { Award, Scale, Timer } from "lucide-react";
import { formatDurationMs } from "../../utils/format";
import type { SuiteSummary } from "./parseResultsJson";

export function formatPct(value: number | null): string {
  return value === null ? "—" : `${(value * 100).toFixed(1)}%`;
}

interface ReportKpiStripProps {
  overallSummary: SuiteSummary;
  activeSuiteKey: string;
  suitesCount: number;
  distinctQueriesCount: number;
}

export function ReportKpiStrip({
  overallSummary,
  activeSuiteKey,
  suitesCount,
  distinctQueriesCount,
}: ReportKpiStripProps) {
  return (
    <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Evaluated Runs
        </div>
        <div className="mt-1 font-mono text-2xl font-bold text-slate-100">
          {overallSummary.runsCount}
        </div>
        <div className="mt-1 text-[11px] text-slate-400">
          {activeSuiteKey === "all"
            ? `${suitesCount} suites · ${distinctQueriesCount} queries`
            : overallSummary.suiteLabel}
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
        <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <Award className="h-3.5 w-3.5 text-indigo-400" />
          <span>
            {overallSummary.abstentionCount > 0 ? "Answerable Split" : "Verdict Split"}
          </span>
        </div>
        <div className="mt-1.5 flex items-baseline gap-1.5 font-mono text-sm font-bold">
          <span className="text-cyan-300">{overallSummary.winsA}A</span>
          <span className="text-slate-600">/</span>
          <span className="text-slate-300">{overallSummary.ties}T</span>
          <span className="text-slate-600">/</span>
          <span className="text-indigo-300">{overallSummary.winsB}B</span>
        </div>
        <div className="mt-2 flex h-2 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            style={{
              width: `${(overallSummary.winsA / Math.max(1, overallSummary.answerableCount)) * 100}%`,
            }}
            className="bg-cyan-400"
          />
          <div
            style={{
              width: `${(overallSummary.ties / Math.max(1, overallSummary.answerableCount)) * 100}%`,
            }}
            className="bg-slate-600"
          />
          <div
            style={{
              width: `${(overallSummary.winsB / Math.max(1, overallSummary.answerableCount)) * 100}%`,
            }}
            className="bg-indigo-400"
          />
        </div>
        {overallSummary.abstentionCount > 0 && (
          <div className="mt-1.5 font-mono text-[11px] text-amber-300">
            Abstention Pass: A {overallSummary.abstentionPassA}/
            {overallSummary.abstentionCount} · B {overallSummary.abstentionPassB}/
            {overallSummary.abstentionCount}
          </div>
        )}
      </div>

      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
        <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <Scale className="h-3.5 w-3.5 text-cyan-400" />
          <span>
            {overallSummary.abstentionCount > 0 ? "Answerable Relevancy" : "Mean Relevancy"}
          </span>
        </div>
        <div className="mt-1 flex items-baseline gap-2 font-mono text-lg font-bold">
          <span className="text-cyan-300">{formatPct(overallSummary.avgRelA)}</span>
          <span className="text-xs font-normal text-slate-500">vs</span>
          <span className="text-indigo-300">{formatPct(overallSummary.avgRelB)}</span>
        </div>
        <div className="mt-1 font-mono text-[11px] text-slate-400">
          Faith: {formatPct(overallSummary.avgFaithA)} / {formatPct(overallSummary.avgFaithB)}
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
        <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <Timer className="h-3.5 w-3.5 text-emerald-400" />
          <span>Avg TTFT (A / B)</span>
        </div>
        <div className="mt-1 flex items-baseline gap-1.5 font-mono text-lg font-bold">
          <span className="text-cyan-300">
            {overallSummary.avgTtftA ? formatDurationMs(overallSummary.avgTtftA) : "—"}
          </span>
          <span className="text-xs font-normal text-slate-500">/</span>
          <span className="text-indigo-300">
            {overallSummary.avgTtftB ? formatDurationMs(overallSummary.avgTtftB) : "—"}
          </span>
        </div>
        <div className="mt-1 font-mono text-[11px] text-slate-400">
          Total: {formatDurationMs(overallSummary.avgTotalMsA)} /{" "}
          {formatDurationMs(overallSummary.avgTotalMsB)}
        </div>
      </div>

      <div className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-3.5">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          Generation Spend
        </div>
        <div className="mt-1 font-mono text-2xl font-bold text-emerald-300">
          ${overallSummary.totalCostUsd.toFixed(4)}
        </div>
        <div className="mt-1 font-mono text-[11px] text-slate-400">
          Avg In: {Math.round(overallSummary.avgInputTokensA)}t /{" "}
          {Math.round(overallSummary.avgInputTokensB)}t
        </div>
      </div>
    </section>
  );
}
