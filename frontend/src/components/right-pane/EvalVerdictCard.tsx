import { AlertTriangle, Award, Loader2, Scale } from "lucide-react";
import type { ArenaEvalResult, SideEvalScore } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

interface EvalVerdictCardProps {
  evalResult: ArenaEvalResult | null;
  evaluating: boolean;
  labelA: string;
  labelB: string;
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
  const diff = pctA - pctB;
  const total = pctA + pctB;
  const shareA = total > 0 ? (pctA / total) * 100 : 0;
  const shareB = total > 0 ? (pctB / total) * 100 : 0;

  const deltaBadge =
    diff > 0
      ? {
          text: `+${diff}% A`,
          classes: "border-cyan-500/30 bg-cyan-500/10 text-cyan-300",
        }
      : diff < 0
        ? {
            text: `+${Math.abs(diff)}% B`,
            classes: "border-indigo-500/30 bg-indigo-500/10 text-indigo-300",
          }
        : {
            text: "Tie",
            classes: "border-slate-700/80 bg-slate-800/60 text-slate-400",
          };

  return (
    <div className="space-y-1.5 rounded-lg border border-slate-800/70 bg-slate-950/40 px-2.5 py-2">
      <div className="flex items-center justify-between gap-2 text-xs">
        <Tooltip align="left" position="bottom" content={tooltip}>
          <span className="cursor-help font-medium text-slate-200 transition-colors hover:text-white">
            {label}
          </span>
        </Tooltip>
        <Tooltip
          align="right"
          position="top"
          content="Percentage-point lead between Side A and Side B on this metric. The unified bar below shows their relative score share."
        >
          <span
            className={`cursor-help rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${deltaBadge.classes}`}
          >
            {deltaBadge.text}
          </span>
        </Tooltip>
      </div>

      <div className="space-y-1">
        <div className="flex items-center justify-between font-mono text-xs tabular-nums">
          <span className={pctA >= pctB ? "font-semibold text-cyan-200" : "text-cyan-300/75"}>
            A {pctA}%
          </span>
          <span className={pctB >= pctA ? "font-semibold text-indigo-200" : "text-indigo-300/75"}>
            B {pctB}%
          </span>
        </div>

        <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-800/90">
          {total > 0 && (
            <>
              <div
                className={`h-full transition-all duration-300 ${
                  pctA >= pctB ? "bg-cyan-400" : "bg-cyan-400/55"
                }`}
                style={{ width: `${shareA}%` }}
              />
              {pctA > 0 && pctB > 0 && <div className="h-full w-px shrink-0 bg-slate-950" />}
              <div
                className={`h-full transition-all duration-300 ${
                  pctB >= pctA ? "bg-indigo-400" : "bg-indigo-400/55"
                }`}
                style={{ width: `${shareB}%` }}
              />
            </>
          )}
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
          text: "Side A Wins",
          classes: "border-cyan-500/40 bg-cyan-500/15 text-cyan-200",
        }
      : evalResult.winner === "b"
        ? {
            text: "Side B Wins",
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
          <span>{winnerBadge.text}</span>
        </span>
      </div>

      <div className="grid grid-cols-2 gap-1.5 text-[11px]">
        <div
          className="flex min-w-0 items-center gap-1.5 rounded-md border border-cyan-500/20 bg-cyan-950/20 px-2 py-1"
          title={`Side A: ${labelA}`}
        >
          <span className="shrink-0 font-mono font-bold text-cyan-300">A</span>
          <span className="truncate text-slate-300">{labelA}</span>
        </div>
        <div
          className="flex min-w-0 items-center gap-1.5 rounded-md border border-indigo-500/20 bg-indigo-950/20 px-2 py-1"
          title={`Side B: ${labelB}`}
        >
          <span className="shrink-0 font-mono font-bold text-indigo-300">B</span>
          <span className="truncate text-slate-300">{labelB}</span>
        </div>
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
        <Tooltip
          align="left"
          position="top"
          content={
            evalResult.used_fallback
              ? "The configured LLM judge failed or timed out, so scores were computed from deterministic citation checks as a fallback."
              : "Model used for decoupled LLM-as-a-Judge grading — each side is scored independently on full context to avoid position bias."
          }
        >
          <span className="cursor-help transition-colors hover:text-slate-300">
            Judge: {evalResult.judge_model}
            {evalResult.used_fallback ? " (fallback)" : ""}
          </span>
        </Tooltip>
        <Tooltip
          align="right"
          position="top"
          content="Total wall-clock time for parallel LLM-as-a-Judge grading of both sides."
        >
          <span className="cursor-help transition-colors hover:text-slate-300">
            {Math.round(evalResult.eval_ms)}ms
          </span>
        </Tooltip>
      </div>
    </div>
  );
}
