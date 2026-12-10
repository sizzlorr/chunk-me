import { ChevronDown, Columns2, GitCompareArrows, SlidersHorizontal } from "lucide-react";
import type { ArenaMode, IndexJobStatus, ModelCatalogItem } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

interface ArenaControlsProps {
  mode: ArenaMode;
  onModeChange: (mode: ArenaMode) => void;
  models: ModelCatalogItem[];
  readyIndexes: IndexJobStatus[];
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  topK: number;
  useReranker: boolean;
  disabled: boolean;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  onTopKChange: (k: number) => void;
  onUseRerankerChange: (enabled: boolean) => void;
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
  topK,
  useReranker,
  disabled,
  onIndexAChange,
  onIndexBChange,
  onModelAChange,
  onModelBChange,
  onTopKChange,
  onUseRerankerChange,
}: ArenaControlsProps) {
  const canCompareStrategies = readyIndexes.length >= 2;

  return (
    <div className="shrink-0 space-y-2.5 border-b border-slate-800/80 bg-slate-950/90 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900/90 p-0.5">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onModeChange("model_comparison")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition ${
              mode === "model_comparison"
                ? "bg-cyan-500/20 text-cyan-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" />
            <span>Model A vs B</span>
          </button>
          <button
            type="button"
            disabled={disabled || !canCompareStrategies}
            title={
              canCompareStrategies
                ? "Compare two chunking strategies side-by-side"
                : "Requires at least 2 ready indexes on this document"
            }
            onClick={() => onModeChange("strategy_comparison")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-45 ${
              mode === "strategy_comparison"
                ? "bg-indigo-500/20 text-indigo-200"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <GitCompareArrows className="h-3.5 w-3.5" />
            <span>Strategy A vs B</span>
          </button>
        </div>

        <div className="flex items-center gap-3 text-xs">
          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content="Top-K Chunks — number of highest-ranked retrieved chunks passed into each model's prompt context."
          >
            <label className="inline-flex items-center gap-1.5 text-slate-400">
              <SlidersHorizontal className="h-3.5 w-3.5 text-slate-500" />
              <span>Top-K</span>
              <div className="relative">
                <select
                  value={topK}
                  disabled={disabled}
                  onChange={(event) => onTopKChange(Number(event.target.value))}
                  className="appearance-none rounded-lg border border-slate-800 bg-slate-900 py-1 pl-2.5 pr-7 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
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
            content="Local ONNX Cross-Encoder Reranking — re-scores hybrid dense + sparse RRF candidates with FlashRank (MiniLM) for higher precision before generation."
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
        </div>
      </div>

      {mode === "model_comparison" ? (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <label className="space-y-1 text-[11px] text-slate-400">
            <span>Shared Strategy Index</span>
            <div className="relative">
              <select
                value={indexAId}
                disabled={disabled || readyIndexes.length === 0}
                onChange={(event) => onIndexAChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-slate-800 bg-slate-900 py-1.5 pl-2.5 pr-8 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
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

          <label className="space-y-1 text-[11px] text-cyan-300">
            <span>Model A</span>
            <div className="relative">
              <select
                value={modelA}
                disabled={disabled}
                onChange={(event) => onModelAChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-cyan-500/30 bg-slate-900 py-1.5 pl-2.5 pr-8 text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
              >
                {models.map((model) => (
                  <option key={model.id} value={model.id} disabled={!model.available}>
                    {model.label}
                    {!model.available ? " (API key missing)" : ""}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </label>

          <label className="space-y-1 text-[11px] text-indigo-300">
            <span>Model B</span>
            <div className="relative">
              <select
                value={modelB}
                disabled={disabled}
                onChange={(event) => onModelBChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-indigo-500/30 bg-slate-900 py-1.5 pl-2.5 pr-8 text-xs text-slate-100 focus:border-indigo-400 focus:outline-none"
              >
                {models.map((model) => (
                  <option key={model.id} value={model.id} disabled={!model.available}>
                    {model.label}
                    {!model.available ? " (API key missing)" : ""}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </label>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <label className="space-y-1 text-[11px] text-cyan-300">
            <span>Strategy A</span>
            <div className="relative">
              <select
                value={indexAId}
                disabled={disabled}
                onChange={(event) => onIndexAChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-cyan-500/30 bg-slate-900 py-1.5 pl-2.5 pr-8 text-xs text-slate-100 focus:border-cyan-400 focus:outline-none"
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

          <label className="space-y-1 text-[11px] text-indigo-300">
            <span>Strategy B</span>
            <div className="relative">
              <select
                value={indexBId}
                disabled={disabled}
                onChange={(event) => onIndexBChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-indigo-500/30 bg-slate-900 py-1.5 pl-2.5 pr-8 text-xs text-slate-100 focus:border-indigo-400 focus:outline-none"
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

          <label className="space-y-1 text-[11px] text-slate-400">
            <span>Shared Model</span>
            <div className="relative">
              <select
                value={modelA}
                disabled={disabled}
                onChange={(event) => onModelAChange(event.target.value)}
                className="w-full appearance-none rounded-lg border border-slate-800 bg-slate-900 py-1.5 pl-2.5 pr-8 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              >
                {models.map((model) => (
                  <option key={model.id} value={model.id} disabled={!model.available}>
                    {model.label}
                    {!model.available ? " (API key missing)" : ""}
                  </option>
                ))}
              </select>
              <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            </div>
          </label>
        </div>
      )}
    </div>
  );
}
