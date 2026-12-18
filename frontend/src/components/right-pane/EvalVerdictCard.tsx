import { AlertTriangle, Award, ChevronDown, Loader2, Scale } from "lucide-react";
import { useState } from "react";
import type { ArenaEvalResult, SideEvalScore } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import { Tooltip } from "../ui/Tooltip";

interface EvalVerdictCardProps {
  evalResult: ArenaEvalResult | null;
  evaluating: boolean;
  labelA: string;
  labelB: string;
  sideAFailed?: boolean;
  sideBFailed?: boolean;
  strictCitationsA?: boolean;
  strictCitationsB?: boolean;
}

function formatJudgeNote(note: string, failed: boolean): string {
  if (!failed) {
    return note;
  }
  const lower = note.toLowerCase();
  if (lower.includes("404") || lower.includes("no longer available")) {
    return "Model unavailable or deprecated (HTTP 404).";
  }
  if (lower.includes("429") || lower.includes("quota") || lower.includes("rate limit")) {
    return "Provider rate limit or quota exceeded (HTTP 429).";
  }
  if (lower.includes("503") || lower.includes("overloaded") || lower.includes("unavailable")) {
    return "Provider temporarily overloaded (HTTP 503).";
  }
  if (lower.includes("timeout") || lower.includes("timed out")) {
    return "Request timed out before completing a response.";
  }
  if (lower.includes("401") || lower.includes("403")) {
    return "Provider rejected the request (HTTP 401/403).";
  }
  return "Generation failed before producing a response.";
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
    <div className="space-y-1 rounded-lg border border-slate-800/70 bg-slate-950/40 px-2.5 py-1.5">
      <div className="flex items-center justify-between gap-2 text-xs">
        <Tooltip align="left" position="bottom" content={tooltip}>
          <span className="cursor-help font-medium text-slate-200 transition-colors hover:text-white">
            {label}
          </span>
        </Tooltip>
        <span
          className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${deltaBadge.classes}`}
        >
          {deltaBadge.text}
        </span>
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

        <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-slate-800/90">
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

function CitationWarnings({
  sideLabel,
  score,
  failed = false,
  strictCitations = true,
}: {
  sideLabel: string;
  score: SideEvalScore;
  failed?: boolean;
  strictCitations?: boolean;
}) {
  if (failed || !strictCitations) {
    return null;
  }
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
  sideAFailed = false,
  sideBFailed = false,
  strictCitationsA = true,
  strictCitationsB = true,
}: EvalVerdictCardProps) {
  const [expanded, setExpanded] = useState(true);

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

  const aFailed = sideAFailed || evalResult.side_a.notes.toLowerCase().startsWith("side failed");
  const bFailed = sideBFailed || evalResult.side_b.notes.toLowerCase().startsWith("side failed");
  const noteA = formatJudgeNote(evalResult.side_a.notes, aFailed);
  const noteB = formatJudgeNote(evalResult.side_b.notes, bFailed);

  const isInconclusive = Boolean(
    evalResult.used_fallback && evalResult.reasoning.startsWith("Inconclusive")
  );
  const winnerBadge = isInconclusive
    ? {
        text: "Inconclusive",
        classes: "border-amber-500/40 bg-amber-500/15 text-amber-200",
      }
    : evalResult.winner === "a"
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
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3.5">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 text-left transition hover:text-white"
      >
        <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
          <Scale className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
          <span>Judge Verdict</span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${winnerBadge.classes}`}
          >
            <Award className="h-3.5 w-3.5 shrink-0" />
            <span>{winnerBadge.text}</span>
          </span>
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-200 ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </div>
      </button>

      {expanded && (
        <div className="mt-3 space-y-3">
      <div className="grid grid-cols-2 gap-1.5 text-xs">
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
          tooltip="How well the answer sticks to facts actually found in your document (less guessing or making things up)."
          scoreA={evalResult.side_a.faithfulness}
          scoreB={evalResult.side_b.faithfulness}
        />
        <ScoreMetricRow
          label={evalResult.rubric === "abstention" ? "Abstention Accuracy" : "Answer Relevancy"}
          tooltip={
            evalResult.rubric === "abstention"
              ? "How clearly the assistant refused an unanswerable query without hallucinating."
              : "How directly and completely the reply answers your question."
          }
          scoreA={evalResult.side_a.answer_relevancy}
          scoreB={evalResult.side_b.answer_relevancy}
        />
        <ScoreMetricRow
          label="Citation Accuracy"
          tooltip="Checks whether every [1] citation points to a real passage that actually supports the claim."
          scoreA={evalResult.side_a.citation_accuracy}
          scoreB={evalResult.side_b.citation_accuracy}
        />
      </div>

      <div className="space-y-1.5 rounded-lg border border-slate-800/80 bg-slate-950/60 p-2.5 text-xs leading-relaxed text-slate-300">
        <p className="text-slate-200">{evalResult.reasoning}</p>
        {noteA && (
          <p className="text-slate-400">
            <span className="font-semibold text-cyan-300">Side A:</span> {noteA}
          </p>
        )}
        {noteB && (
          <p className="text-slate-400">
            <span className="font-semibold text-indigo-300">Side B:</span> {noteB}
          </p>
        )}
        <CitationWarnings
          sideLabel="Side A"
          score={evalResult.side_a}
          failed={aFailed}
          strictCitations={strictCitationsA}
        />
        <CitationWarnings
          sideLabel="Side B"
          score={evalResult.side_b}
          failed={bFailed}
          strictCitations={strictCitationsB}
        />
        {evalResult.used_fallback && evalResult.fallback_reason && (
          <div className="flex items-start gap-1.5 rounded border border-amber-500/25 bg-amber-950/25 px-2 py-1.5 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
            <span className="break-words">
              <span className="font-semibold">Fallback reason:</span> {evalResult.fallback_reason}
            </span>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-slate-400">
        <div className="flex items-center gap-2">
          <Tooltip
            align="left"
            position="top"
            content={
              evalResult.used_fallback
                ? evalResult.fallback_reason
                  ? `The AI judge fell back to citation checks: ${evalResult.fallback_reason}`
                  : "The AI judge wasn't available, so scores were estimated automatically from citation checks."
                : "The AI model that graded this run. Each answer is scored separately so order doesn't bias the verdict."
            }
          >
            <span className="cursor-help transition-colors hover:text-slate-300">
              Judge: {evalResult.judge_model}
              {evalResult.used_fallback ? " (fallback)" : ""}
            </span>
          </Tooltip>
          {evalResult.rubric === "no_citations" && (
            <Tooltip
              align="left"
              position="top"
              content="Citations were disabled on at least one side, so the winner was decided on Faithfulness (55%) and Relevancy (45%)."
            >
              <span className="cursor-help rounded border border-indigo-500/30 bg-indigo-500/10 px-1.5 py-0.5 text-[10px] font-medium text-indigo-200">
                55/45 rubric
              </span>
            </Tooltip>
          )}
          {evalResult.rubric === "abstention" && (
            <Tooltip
              align="left"
              position="top"
              content="Graded as an unanswerable abstention probe: both faithful refusals tie without penalizing missing answers."
            >
              <span className="cursor-help rounded border border-amber-500/35 bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-200">
                Abstention rubric
              </span>
            </Tooltip>
          )}
        </div>
        <span>{formatDurationMs(evalResult.eval_ms)}</span>
      </div>
        </div>
      )}
    </div>
  );
}
