import { AlertTriangle, Award, Loader2, Scale } from "lucide-react";
import type { ArenaEvalResult, SideEvalScore } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

interface EvalVerdictCardProps {
  evalResult: ArenaEvalResult | null;
  evaluating: boolean;
  labelA: string;
  labelB: string;
}

function scoreBarColor(score: number): string {
  if (score >= 0.8) {
    return "bg-emerald-400";
  }
  if (score >= 0.55) {
    return "bg-amber-400";
  }
  return "bg-rose-400";
}

function ScoreMetricRow({
  label,
  tooltip,
  scoreA,
  scoreB,
}: {
  label: string;
  tooltip: string;
  scoreA: number;
  scoreB: number;
}) {
  const pctA = Math.round(scoreA * 100);
  const pctB = Math.round(scoreB * 100);
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-xs">
        <Tooltip align="left" position="bottom" content={tooltip}>
          <span className="cursor-help text-slate-300 transition-colors hover:text-white">
            {label}
          </span>
        </Tooltip>
        <div className="flex items-center gap-2 font-mono text-xs">
          <span className="text-cyan-300">A {pctA}%</span>
          <span className="text-slate-600">·</span>
          <span className="text-indigo-300">B {pctB}%</span>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-1.5">
        <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
          <div
            className={`h-full transition-all duration-300 ${scoreBarColor(scoreA)}`}
            style={{ width: `${pctA}%` }}
          />
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-slate-800">
          <div
            className={`h-full transition-all duration-300 ${scoreBarColor(scoreB)}`}
            style={{ width: `${pctB}%` }}
          />
        </div>
      </div>
    </div>
  );
}

function CitationWarnings({ sideLabel, score }: { sideLabel: string; score: SideEvalScore }) {
  const { citation_check } = score;
  if (citation_check.invalid_indices.length > 0) {
    return (
      <div className="flex items-center gap-1.5 text-xs text-rose-300">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <span>
          {sideLabel}: out-of-range citation(s) [
          {citation_check.invalid_indices.join(", ")}]
        </span>
      </div>
    );
  }
  if (!citation_check.has_citations && score.citation_accuracy === 0) {
    return (
      <div className="flex items-center gap-1.5 text-xs text-amber-300">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <span>{sideLabel}: answer omitted inline [n] citations</span>
      </div>
    );
  }
  return null;
}

export function EvalVerdictCard({
  evalResult,
  evaluating,
  labelA,
  labelB,
}: EvalVerdictCardProps) {
  if (evaluating && !evalResult) {
    return (
      <div className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3.5">
        <div className="flex items-center gap-2 text-sm font-medium text-indigo-200">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
          <span>Running LLM-as-a-Judge evaluation...</span>
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Auditing inline [n] citations, faithfulness, and answer relevancy across both sides.
        </p>
      </div>
    );
  }

  if (!evalResult) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-3.5 text-xs text-slate-500">
        No judge verdict recorded for this run yet.
      </div>
    );
  }

  const winnerBadge =
    evalResult.winner === "a"
      ? {
          text: `Side A Wins · ${labelA}`,
          classes: "border-cyan-500/40 bg-cyan-500/15 text-cyan-200",
        }
      : evalResult.winner === "b"
        ? {
            text: `Side B Wins · ${labelB}`,
            classes: "border-indigo-500/40 bg-indigo-500/15 text-indigo-200",
          }
        : {
            text: "Tie Verdict",
            classes: "border-slate-700 bg-slate-800/80 text-slate-200",
          };

  return (
    <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <Scale className="h-3.5 w-3.5 text-indigo-400" />
          <span>Judge Verdict</span>
        </div>

        <span
          className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${winnerBadge.classes}`}
        >
          <Award className="h-3.5 w-3.5 shrink-0" />
          <span className="max-w-[180px] truncate">{winnerBadge.text}</span>
        </span>
      </div>

      <div className="space-y-2.5">
        <ScoreMetricRow
          label="Faithfulness"
          tooltip="Share of factual claims directly supported by retrieved context chunks."
          scoreA={evalResult.side_a.faithfulness}
          scoreB={evalResult.side_b.faithfulness}
        />
        <ScoreMetricRow
          label="Answer Relevancy"
          tooltip="How directly and completely the response answers the user's question."
          scoreA={evalResult.side_a.answer_relevancy}
          scoreB={evalResult.side_b.answer_relevancy}
        />
        <ScoreMetricRow
          label="Citation Accuracy"
          tooltip="Combines programmatic [n] range checks with judge verification of citation grounding."
          scoreA={evalResult.side_a.citation_accuracy}
          scoreB={evalResult.side_b.citation_accuracy}
        />
      </div>

      <div className="space-y-1.5 rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5 text-xs leading-relaxed text-slate-300">
        <p className="text-slate-200">{evalResult.reasoning}</p>
        {evalResult.side_a.notes && (
          <p className="text-slate-400">
            <span className="font-semibold text-cyan-300">Side A:</span> {evalResult.side_a.notes}
          </p>
        )}
        {evalResult.side_b.notes && (
          <p className="text-slate-400">
            <span className="font-semibold text-indigo-300">Side B:</span>{" "}
            {evalResult.side_b.notes}
          </p>
        )}
        <CitationWarnings sideLabel="Side A" score={evalResult.side_a} />
        <CitationWarnings sideLabel="Side B" score={evalResult.side_b} />
      </div>

      <div className="flex items-center justify-between font-mono text-[11px] text-slate-500">
        <span>
          Judge: {evalResult.judge_model}
          {evalResult.used_fallback ? " (fallback)" : ""}
        </span>
        <span>{Math.round(evalResult.eval_ms)}ms</span>
      </div>
    </div>
  );
}
