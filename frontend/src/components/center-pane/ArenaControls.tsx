import {
  ChevronDown,
  Columns2,
  GitCompareArrows,
  Scale,
  SlidersHorizontal,
  Trash2,
} from "lucide-react";
import type { ArenaMode, IndexJobStatus, ModelCatalogItem } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";
import { ModelSelect } from "./ModelSelect";

interface ArenaControlsProps {
  mode: ArenaMode;
  onModeChange: (mode: ArenaMode) => void;
  models: ModelCatalogItem[];
  readyIndexes: IndexJobStatus[];
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  judgeModel: string;
  topK: number;
  useReranker: boolean;
  disabled: boolean;
  runCount: number;
  clearingHistory: boolean;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  onJudgeModelChange: (id: string) => void;
  onTopKChange: (k: number) => void;
  onUseRerankerChange: (enabled: boolean) => void;
  onClearHistory: () => void;
}

function formatIndexOption(idx: IndexJobStatus): string {
  return `${idx.strategy.replace("_", "-")} (#${idx.config_hash.slice(0, 6)} · ${idx.total_chunks} chunks)`;
}

export function ArenaControls({
  mode,
  onModeChange,
  models,
  readyIndexes,
  indexAId,
  indexBId,
  modelA,
  modelB,
  judgeModel,
  topK,
  useReranker,
  disabled,
  runCount,
  clearingHistory,
  onIndexAChange,
  onIndexBChange,
  onModelAChange,
  onModelBChange,
  onJudgeModelChange,
  onTopKChange,
  onUseRerankerChange,
  onClearHistory,
}: ArenaControlsProps) {
  const canCompareStrategies = readyIndexes.length >= 2;

  return (
    <div className="shrink-0 border-b border-slate-800/80 bg-slate-950/90 px-8 py-3">
      <div className="mx-auto w-full max-w-7xl space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900/90 p-0.5">
          <Tooltip
            align="left"
            position="bottom"
            focusable={false}
            content="Compare two AI models side-by-side using the exact same passages from your document."
          >
            <button
              type="button"
              disabled={disabled}
              onClick={() => onModeChange("model_comparison")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-sm font-medium transition ${
                mode === "model_comparison"
                  ? "bg-cyan-500/20 text-cyan-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <Columns2 className="h-3.5 w-3.5" />
              <span>Model A vs B</span>
            </button>
          </Tooltip>
          <Tooltip
            align="left"
            position="bottom"
            focusable={false}
            content={
              canCompareStrategies
                ? "Compare two different ways of splitting your document using the same AI model."
                : "Add and finish indexing at least 2 strategies on this document to unlock this mode."
            }
          >
            <button
              type="button"
              disabled={disabled || !canCompareStrategies}
              onClick={() => onModeChange("strategy_comparison")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
                mode === "strategy_comparison"
                  ? "bg-indigo-500/20 text-indigo-200"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              <GitCompareArrows className="h-3.5 w-3.5" />
              <span>Strategy A vs B</span>
            </button>
          </Tooltip>
        </div>

        <div className="flex items-center gap-3 text-sm">
          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content="Number of top-matching passages sent to each AI model to answer your question."
          >
            <label className="inline-flex items-center gap-1.5 text-slate-400">
              <SlidersHorizontal className="h-3.5 w-3.5 text-slate-500" />
              <span>Top-K</span>
              <div className="relative">
                <select
                  value={topK}
                  disabled={disabled}
                  onChange={(event) => onTopKChange(Number(event.target.value))}
                  className="appearance-none rounded-lg border border-slate-800 bg-slate-900 py-1.5 pl-2.5 pr-7 text-sm text-slate-200 focus:border-cyan-500 focus:outline-none"
                >
                  {[3, 5, 8, 10].map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
                <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
              </div>
            </label>
          </Tooltip>

          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content="Smart Reranking — double-checks the initial search results (via FlashRank) to push the best-matching chunks to the top."
          >
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-1 text-slate-300">
              <input
                type="checkbox"
                checked={useReranker}
                disabled={disabled}
                onChange={(event) => onUseRerankerChange(event.target.checked)}
                className="rounded border-slate-600 bg-slate-950 text-cyan-500"
              />
              <span>FlashRank Rerank</span>
            </label>
          </Tooltip>

          {runCount > 0 && (
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="Delete all saved Arena comparison runs for this document in your current session."
            >
              <button
                type="button"
                disabled={disabled || clearingHistory}
                onClick={onClearHistory}
                aria-label="Clear Arena history"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-1 text-sm text-slate-300 transition hover:border-rose-500/40 hover:bg-rose-950/50 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-45"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>{clearingHistory ? "Clearing..." : "Clear History"}</span>
              </button>
            </Tooltip>
          )}
        </div>
      </div>

      {mode === "model_comparison" ? (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="bottom"
              focusable={false}
              content="The document setup used to find passages shared by both Model A and Model B."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Shared Strategy Index
              </span>
            </Tooltip>
            <div className="relative">
              <select
                value={indexAId}
                disabled={disabled || readyIndexes.length === 0}
                onChange={(event) => onIndexAChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-slate-800 bg-slate-900 py-2 pl-2.5 pr-8 text-sm text-slate-100 focus:border-cyan-500 focus:outline-none"
              >
                {readyIndexes.map((idx) => (
                  <option key={idx.id} value={idx.id}>
                    {formatIndexOption(idx)}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </label>

          <div className="space-y-1 text-xs text-cyan-300">
            <div>
              <span>Model A</span>
            </div>
            <ModelSelect
              models={models}
              value={modelA}
              disabled={disabled}
              accent="cyan"
              ariaLabel="Model A"
              onChange={onModelAChange}
            />
          </div>

          <div className="space-y-1 text-xs text-indigo-300">
            <div>
              <span>Model B</span>
            </div>
            <ModelSelect
              models={models}
              value={modelB}
              disabled={disabled}
              accent="indigo"
              ariaLabel="Model B"
              onChange={onModelBChange}
            />
          </div>

          <div className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="The AI judge that grades both answers on accuracy, relevance, and how well they cite the document."
            >
              <span className="inline-flex cursor-help items-center gap-1 text-slate-400 hover:text-slate-200">
                <Scale className="h-3 w-3 text-indigo-400" />
                <span>Judge Model</span>
              </span>
            </Tooltip>
            <ModelSelect
              models={models}
              value={judgeModel}
              disabled={disabled}
              accent="slate"
              ariaLabel="Judge Model"
              onChange={onJudgeModelChange}
            />
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
          <label className="space-y-1 text-xs text-cyan-300">
            <Tooltip
              align="left"
              position="bottom"
              focusable={false}
              content="First document-splitting setup tested on Side A."
            >
              <span className="cursor-help transition-colors hover:text-cyan-200">Strategy A</span>
            </Tooltip>
            <div className="relative">
              <select
                value={indexAId}
                disabled={disabled}
                onChange={(event) => onIndexAChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-cyan-500/30 bg-slate-900 py-2 pl-2.5 pr-8 text-sm text-slate-100 focus:border-cyan-400 focus:outline-none"
              >
                {readyIndexes.map((idx) => (
                  <option key={idx.id} value={idx.id}>
                    {formatIndexOption(idx)}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </label>

          <label className="space-y-1 text-xs text-indigo-300">
            <Tooltip
              align="left"
              position="bottom"
              focusable={false}
              content="Second document-splitting setup tested on Side B."
            >
              <span className="cursor-help transition-colors hover:text-indigo-200">Strategy B</span>
            </Tooltip>
            <div className="relative">
              <select
                value={indexBId}
                disabled={disabled}
                onChange={(event) => onIndexBChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-indigo-500/30 bg-slate-900 py-2 pl-2.5 pr-8 text-sm text-slate-100 focus:border-indigo-400 focus:outline-none"
              >
                {readyIndexes.map((idx) => (
                  <option key={idx.id} value={idx.id}>
                    {formatIndexOption(idx)}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </label>

          <div className="space-y-1 text-xs text-slate-400">
            <div>
              <span>Shared Model</span>
            </div>
            <ModelSelect
              models={models}
              value={modelA}
              disabled={disabled}
              accent="slate"
              ariaLabel="Shared Model"
              onChange={onModelAChange}
            />
          </div>

          <div className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content="The AI judge that grades both answers on accuracy, relevance, and how well they cite the document."
            >
              <span className="inline-flex cursor-help items-center gap-1 text-slate-400 hover:text-slate-200">
                <Scale className="h-3 w-3 text-indigo-400" />
                <span>Judge Model</span>
              </span>
            </Tooltip>
            <ModelSelect
              models={models}
              value={judgeModel}
              disabled={disabled}
              accent="slate"
              ariaLabel="Judge Model"
              onChange={onJudgeModelChange}
            />
          </div>
        </div>
      )}
      </div>
    </div>
  );
}
