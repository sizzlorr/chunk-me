import { Loader2, RefreshCw, Sparkles, X } from "lucide-react";
import type { QuestionCategory, SuggestQuestionsResponse } from "../../api/types";
import { formatQuestionCategory } from "./useSuggestedQuestions";

interface SuggestedQuestionsBarProps {
  hasReadyIndex: boolean;
  isBatchBusy: boolean;
  runEval: boolean;
  activeSuggestions: SuggestQuestionsResponse | null;
  suggestionsOpen: boolean;
  suggestLoading: boolean;
  suggestError: string | null;
  onDismissError: () => void;
  onToggleOpen: () => void;
  onRefresh: () => void;
  onLoadIntoBatch: () => void;
  onSelectQuestion: (question: string) => void;
}

function getSemanticCategoryClasses(category: QuestionCategory): string {
  switch (category) {
    case "fact_lookup":
      return "bg-[var(--side-a-soft)] text-[var(--side-a)]";
    case "multi_chunk_synthesis":
      return "bg-[var(--accent-soft)] text-[var(--accent-primary)]";
    case "tail_retrieval":
      return "bg-[var(--status-success-soft)] text-[var(--status-success)]";
    case "comparison":
      return "bg-[var(--side-b-soft)] text-[var(--side-b)]";
    case "abstention_probe":
      return "bg-[var(--status-warning-soft)] text-[var(--status-warning)]";
  }
}

export function SuggestedQuestionsBar({
  hasReadyIndex,
  isBatchBusy,
  runEval,
  activeSuggestions,
  suggestionsOpen,
  suggestLoading,
  suggestError,
  onDismissError,
  onToggleOpen,
  onRefresh,
  onLoadIntoBatch,
  onSelectQuestion,
}: SuggestedQuestionsBarProps) {
  return (
    <>
      {suggestError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-1.5 text-xs text-[var(--status-danger)]"
        >
          <span>{suggestError}</span>
          <button
            type="button"
            onClick={onDismissError}
            aria-label="Dismiss error"
            className="cursor-pointer opacity-80 transition hover:opacity-100"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {suggestionsOpen && activeSuggestions && activeSuggestions.questions.length > 0 && (
        <div className="space-y-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-secondary)]">
              <Sparkles className="h-3.5 w-3.5 text-[var(--accent-primary)]" />
              <span>Suggested Questions</span>
              <span className="font-sans text-[11px] font-normal normal-case text-[var(--text-muted)]">
                {activeSuggestions.cached ? "cached" : activeSuggestions.model}
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={isBatchBusy}
                onClick={onLoadIntoBatch}
                className="cursor-pointer rounded-full bg-[var(--accent-soft)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--accent-primary)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50"
              >
                Load into Batch
              </button>
              <button
                type="button"
                disabled={suggestLoading}
                onClick={onRefresh}
                className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-[var(--bg-surface-elevated)] px-2.5 py-0.5 text-[11px] text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-50"
              >
                <RefreshCw className={`h-3 w-3 ${suggestLoading ? "animate-spin" : ""}`} />
                <span>Refresh</span>
              </button>
              <button
                type="button"
                onClick={onToggleOpen}
                aria-label="Hide suggested questions"
                className="cursor-pointer rounded-full p-1 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="flex gap-1.5 overflow-x-auto pb-0.5">
            {activeSuggestions.questions.map((item) => {
              const badge = formatQuestionCategory(item.category);
              return (
                <button
                  key={`${item.category}-${item.question}`}
                  type="button"
                  title={item.rationale || item.question}
                  onClick={() => onSelectQuestion(item.question)}
                  className="inline-flex max-w-[320px] shrink-0 cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1 text-left text-xs text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  <span
                    className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium leading-none ${getSemanticCategoryClasses(item.category)}`}
                  >
                    {badge.label}
                  </span>
                  <span className="truncate">{item.question}</span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {hasReadyIndex && (
        <div className="flex items-center justify-between gap-2 px-1">
          <button
            type="button"
            disabled={suggestLoading}
            onClick={onToggleOpen}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {suggestLoading ? (
              <Loader2 className="h-3 w-3 animate-spin text-[var(--accent-primary)]" />
            ) : (
              <Sparkles className="h-3 w-3 text-[var(--accent-primary)]" />
            )}
            <span>
              {suggestLoading
                ? "Suggesting..."
                : suggestionsOpen && activeSuggestions
                  ? "Hide Suggestions"
                  : activeSuggestions
                    ? `Suggest Questions (${activeSuggestions.questions.length})`
                    : "Suggest Questions"}
            </span>
          </button>
          {!runEval && (
            <span className="text-[11px] text-[var(--text-muted)] sm:hidden">Judge: Off</span>
          )}
        </div>
      )}
    </>
  );
}
