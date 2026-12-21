import { Loader2, RefreshCw, Sparkles, X } from "lucide-react";
import type { SuggestQuestionsResponse } from "../../api/types";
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
          className="flex items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-1.5 text-xs text-rose-200"
        >
          <span>{suggestError}</span>
          <button
            type="button"
            onClick={onDismissError}
            className="text-rose-300 hover:text-white"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {suggestionsOpen && activeSuggestions && activeSuggestions.questions.length > 0 && (
        <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-900/75 p-2.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
              <Sparkles className="h-3.5 w-3.5 text-cyan-400" />
              <span>Suggested Questions</span>
              <span className="font-mono text-[10px] font-normal lowercase text-slate-500">
                {activeSuggestions.cached ? "cached" : activeSuggestions.model}
              </span>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={isBatchBusy}
                onClick={onLoadIntoBatch}
                className="rounded-md border border-indigo-500/40 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-200 transition hover:bg-indigo-500/25 disabled:opacity-50"
              >
                Load into Batch
              </button>
              <button
                type="button"
                disabled={suggestLoading}
                onClick={onRefresh}
                className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-slate-600 hover:text-white disabled:opacity-50"
              >
                <RefreshCw className={`h-3 w-3 ${suggestLoading ? "animate-spin" : ""}`} />
                <span>Refresh</span>
              </button>
              <button
                type="button"
                onClick={onToggleOpen}
                aria-label="Hide suggested questions"
                className="rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {activeSuggestions.questions.map((item) => {
              const badge = formatQuestionCategory(item.category);
              return (
                <button
                  key={`${item.category}-${item.question}`}
                  type="button"
                  title={item.rationale || item.question}
                  onClick={() => onSelectQuestion(item.question)}
                  className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/80 px-2 py-1 text-left text-xs text-slate-200 transition hover:border-cyan-500/45 hover:bg-slate-900"
                >
                  <span
                    className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${badge.classes}`}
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
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            disabled={suggestLoading}
            onClick={onToggleOpen}
            className="inline-flex items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/80 px-2.5 py-0.5 text-[11px] font-medium text-slate-300 transition hover:border-cyan-500/45 hover:text-cyan-200 disabled:opacity-50"
          >
            {suggestLoading ? (
              <Loader2 className="h-3 w-3 animate-spin text-cyan-400" />
            ) : (
              <Sparkles className="h-3 w-3 text-cyan-400" />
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
            <span className="font-mono text-[11px] text-slate-500">
              AI Judge: Off (latency-only)
            </span>
          )}
        </div>
      )}
    </>
  );
}
