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
          classes: "bg-[var(--side-a-soft)] text-[var(--side-a)]",
        }
      : diff < 0
        ? {
            text: `+${Math.abs(diff)}% B`,
            classes: "bg-[var(--side-b-soft)] text-[var(--side-b)]",
          }
        : {
            text: "Tie",
            classes: "bg-[var(--bg-surface-elevated)] text-[var(--text-muted)]",
          };

  return (
    <div className="space-y-1.5 py-2 first:pt-0 last:pb-0">
      <div className="flex items-center justify-between gap-2 text-xs">
        <Tooltip align="left" position="bottom" content={tooltip}>
          <span className="cursor-help font-medium text-[var(--text-primary)] transition-colors hover:text-[var(--accent-primary)]">
            {label}
          </span>
        </Tooltip>
        <span
          className={`rounded-md px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums ${deltaBadge.classes}`}
        >
          {deltaBadge.text}
        </span>
      </div>

      <div className="space-y-1">
        <div className="flex items-center justify-between font-mono text-xs tabular-nums">
          <span
            className={
              pctA >= pctB ? "font-semibold text-[var(--side-a)]" : "text-[var(--side-a)] opacity-75"
            }
          >
            A {pctA}%
          </span>
          <span
            className={
              pctB >= pctA ? "font-semibold text-[var(--side-b)]" : "text-[var(--side-b)] opacity-75"
            }
          >
            B {pctB}%
          </span>
        </div>

        <div className="flex h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-surface-elevated)]">
          {total > 0 && (
            <>
              <div
                className={`h-full bg-[var(--side-a)] transition-all duration-300 ${
                  pctA >= pctB ? "opacity-100" : "opacity-45"
                }`}
                style={{ width: `${shareA}%` }}
              />
              {pctA > 0 && pctB > 0 && (
                <div className="h-full w-px shrink-0 bg-[var(--bg-surface)]" />
              )}
              <div
                className={`h-full bg-[var(--side-b)] transition-all duration-300 ${
                  pctB >= pctA ? "opacity-100" : "opacity-45"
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
      <div className="flex items-center gap-1.5 text-xs text-[var(--status-danger)]">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <span>
          {sideLabel}: out-of-range citation(s) [
          <span className="font-mono tabular-nums">
            {citation_check.invalid_indices.join(", ")}
          </span>
          ]
        </span>
      </div>
    );
  }
  if (!citation_check.has_citations && score.citation_accuracy === 0) {
    return (
      <div className="flex items-center gap-1.5 text-xs text-[var(--status-warning)]">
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
      <div className="rounded-xl bg-[var(--accent-soft)] p-3.5">
        <div className="flex items-center gap-2 text-sm font-medium text-[var(--accent-primary)]">
          <Loader2 className="h-4 w-4 animate-spin" />
          <span>Running LLM-as-a-Judge evaluation...</span>
        </div>
        <p className="mt-1 text-xs text-[var(--text-secondary)]">
          Auditing inline [n] citations, faithfulness, and answer relevancy across both sides.
        </p>
      </div>
    );
  }

  if (!evalResult) {
    return (
      <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-3.5 text-xs text-[var(--text-muted)]">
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
        classes: "bg-[var(--status-warning-soft)] text-[var(--status-warning)]",
      }
    : evalResult.winner === "a"
      ? {
          text: "Side A Wins",
          classes: "bg-[var(--side-a-soft)] text-[var(--side-a)]",
        }
      : evalResult.winner === "b"
        ? {
            text: "Side B Wins",
            classes: "bg-[var(--side-b-soft)] text-[var(--side-b)]",
          }
        : {
            text: "Tie Verdict",
            classes: "bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)]",
          };

  return (
    <div className="rounded-xl bg-[var(--bg-surface)] p-3.5">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 text-left transition hover:text-[var(--text-primary)]"
      >
        <div className="flex items-center gap-1.5 text-[13px] font-medium text-[var(--text-secondary)]">
          <Scale className="h-3.5 w-3.5 shrink-0 text-[var(--accent-primary)]" />
          <span>Judge Verdict</span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${winnerBadge.classes}`}
          >
            <Award className="h-3 w-3 shrink-0" />
            <span>{winnerBadge.text}</span>
          </span>
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-200 ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </div>
      </button>

      {expanded && (
        <div className="mt-3 space-y-3">
          <div className="grid grid-cols-2 gap-1.5 text-xs">
            <div
              className="flex min-w-0 items-center gap-1.5 rounded-lg bg-[var(--side-a-soft)] px-2 py-1"
              title={`Side A: ${labelA}`}
            >
              <span className="shrink-0 font-mono font-bold text-[var(--side-a)]">A</span>
              <span className="truncate text-[var(--text-secondary)]">{labelA}</span>
            </div>
            <div
              className="flex min-w-0 items-center gap-1.5 rounded-lg bg-[var(--side-b-soft)] px-2 py-1"
              title={`Side B: ${labelB}`}
            >
              <span className="shrink-0 font-mono font-bold text-[var(--side-b)]">B</span>
              <span className="truncate text-[var(--text-secondary)]">{labelB}</span>
            </div>
          </div>

          <div className="divide-y divide-[var(--border-subtle)] border-t border-[var(--border-subtle)] pt-1">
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

          <div className="space-y-1.5 border-t border-[var(--border-subtle)] pt-2.5 text-xs leading-relaxed text-[var(--text-secondary)]">
            <p className="text-[var(--text-primary)]">{evalResult.reasoning}</p>
            {noteA && (
              <p className="text-[var(--text-muted)]">
                <span className="font-medium text-[var(--side-a)]">Side A:</span> {noteA}
              </p>
            )}
            {noteB && (
              <p className="text-[var(--text-muted)]">
                <span className="font-medium text-[var(--side-b)]">Side B:</span> {noteB}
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
              <div className="flex items-start gap-1.5 rounded-lg bg-[var(--status-warning-soft)] px-2.5 py-1.5 text-xs text-[var(--status-warning)]">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span className="break-words">
                  <span className="font-medium">Fallback reason:</span> {evalResult.fallback_reason}
                </span>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2 text-[11px] text-[var(--text-muted)]">
            <div className="flex flex-wrap items-center gap-2">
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
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                  Judge:{" "}
                  <span className="font-mono">{evalResult.judge_model}</span>
                  {evalResult.used_fallback ? " (fallback)" : ""}
                </span>
              </Tooltip>
              {evalResult.rubric === "no_citations" && (
                <Tooltip
                  align="left"
                  position="top"
                  content="Citations were disabled on at least one side, so the winner was decided on Faithfulness (55%) and Relevancy (45%)."
                >
                  <span className="cursor-help rounded bg-[var(--accent-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent-primary)]">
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
                  <span className="cursor-help rounded bg-[var(--status-warning-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-warning)]">
                    Abstention rubric
                  </span>
                </Tooltip>
              )}
            </div>
            <span className="font-mono tabular-nums">{formatDurationMs(evalResult.eval_ms)}</span>
          </div>
        </div>
      )}
    </div>
  );
}
