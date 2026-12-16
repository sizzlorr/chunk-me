import {
  ArrowLeftRight,
  Check,
  ChevronDown,
  Copy,
  Lock,
  RotateCcw,
  Scale,
  SlidersHorizontal,
} from "lucide-react";
import { useId, useState, type SelectHTMLAttributes } from "react";
import {
  RERANKER_MODELS,
  type ArenaMode,
  type ChunkingConfig,
  type ContextOrder,
  type FtsMode,
  type IndexJobStatus,
  type ModelCatalogItem,
  type ParentScoreAggregation,
  type RerankerModel,
  type RerankTarget,
  type RetrievalMode,
  type SidePipelineConfig,
} from "../../api/types";
import {
  createCleanBaselineSideConfig,
  createSideConfig,
  DEFAULT_LLM_RERANKER_MODEL,
  DEFAULT_RERANKER_MODEL,
  formatChunkingAdvancedTags,
} from "../../utils/pipelineConfig";
import { Tooltip } from "../ui/Tooltip";
import { ModelSelect } from "./ModelSelect";

interface PipelineConfigDrawerProps {
  mode: ArenaMode;
  configA: SidePipelineConfig;
  configB: SidePipelineConfig;
  onChangeA: (next: SidePipelineConfig) => void;
  onChangeB: (next: SidePipelineConfig) => void;
  readyIndexes: IndexJobStatus[];
  indexAId: string;
  indexBId: string;
  onIndexAChange: (id: string) => void;
  onIndexBChange: (id: string) => void;
  models: ModelCatalogItem[];
  modelA: string;
  modelB: string;
  judgeModel: string;
  runEval?: boolean;
  onModelAChange: (id: string) => void;
  onModelBChange: (id: string) => void;
  onJudgeModelChange: (id: string) => void;
  onRunEvalChange?: (next: boolean) => void;
  disabled?: boolean;
  onClose: () => void;
}

function formatCompactStrategyParams(config: ChunkingConfig): string {
  const suffix = [
    ...formatChunkingAdvancedTags(config),
    ...(config.contextual_prefix ? ["+prefix"] : []),
  ]
    .map((tag) => ` ${tag}`)
    .join("");
  switch (config.strategy) {
    case "recursive":
      return `${config.chunk_size}/${config.chunk_overlap}${suffix}`;
    case "parent_child":
      return `${config.parent_chunk_size}/${config.child_chunk_size}${suffix}`;
    case "semantic":
      return `t=${config.breakpoint_threshold}${config.max_chunk_size ? ` max=${config.max_chunk_size}` : ""}${suffix}`;
    case "markdown":
      return `max=${config.max_chunk_size}${suffix}`;
  }
}

function formatIndexOption(idx: IndexJobStatus, showParams: boolean): string {
  const name = idx.strategy.replace("_", "-");
  const providerTag = idx.config.embedding_provider === "openrouter" ? " · OpenRouter" : "";
  if (showParams) {
    return `${name}${providerTag} (${formatCompactStrategyParams(idx.config)} · ${idx.total_chunks} chunks)`;
  }
  return `${name}${providerTag} · ${idx.total_chunks} chunks`;
}

function StyledSelect({
  focusCls,
  className = "",
  children,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement> & { focusCls: string }) {
  return (
    <div className="relative">
      <select
        {...props}
        className={`h-8 w-full appearance-none rounded-lg border border-slate-800 bg-slate-900 pl-2.5 pr-7 text-xs text-slate-100 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${focusCls} ${className}`}
      >
        {children}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
    </div>
  );
}

function CheckboxRow({
  label,
  tooltip,
  tooltipAlign = "left",
  value,
  ariaLabel,
  disabled,
  accent,
  onChange,
}: {
  label: string;
  tooltip: string;
  tooltipAlign?: "left" | "center" | "right";
  value: boolean;
  ariaLabel: string;
  disabled?: boolean;
  accent: "cyan" | "indigo";
  onChange: (next: boolean) => void;
}) {
  const checkboxId = useId();
  const checkedCls = disabled
    ? "border-slate-600 bg-slate-700 text-slate-300"
    : accent === "cyan"
      ? "border-cyan-400 bg-cyan-500 text-slate-950"
      : "border-indigo-400 bg-indigo-500 text-white";
  const uncheckedCls = disabled
    ? "border-slate-800 bg-slate-900"
    : "border-slate-700 bg-slate-900 group-hover:border-slate-500";
  const ringCls =
    accent === "cyan"
      ? "peer-focus-visible:ring-cyan-500/60"
      : "peer-focus-visible:ring-indigo-500/60";

  return (
    <label
      htmlFor={checkboxId}
      className={`group inline-flex h-8 w-fit justify-self-start select-none items-center gap-2 ${
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer"
      }`}
    >
      <input
        id={checkboxId}
        type="checkbox"
        checked={value}
        disabled={disabled}
        aria-label={ariaLabel}
        onChange={(event) => onChange(event.target.checked)}
        className="peer sr-only"
      />
      <span
        aria-hidden="true"
        className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border transition-colors peer-focus-visible:ring-2 ${ringCls} ${
          value ? checkedCls : uncheckedCls
        }`}
      >
        {value && <Check className="h-3 w-3" strokeWidth={3} />}
      </span>
      <Tooltip align={tooltipAlign} position="top" focusable={false} content={tooltip}>
        <span className="text-xs text-slate-300 transition-colors group-hover:text-slate-100">
          {label}
        </span>
      </Tooltip>
    </label>
  );
}

function PipelineSettingsPanel({
  sideLabel,
  accent,
  config,
  onChange,
  models,
  isParentChild,
  modelSupportsTemp,
  tempHelperText,
  disabled,
  showAdvanced,
}: {
  sideLabel?: string;
  accent: "cyan" | "indigo";
  config: SidePipelineConfig;
  onChange: (next: SidePipelineConfig) => void;
  models: ModelCatalogItem[];
  isParentChild: boolean;
  modelSupportsTemp: boolean;
  tempHelperText?: string;
  disabled: boolean;
  showAdvanced: boolean;
}) {
  const isSideB = accent === "indigo";
  const isHybrid = config.retrieval_mode === "hybrid_rrf";
  const usesSparse = config.retrieval_mode !== "dense_only";
  const borderCls = sideLabel
    ? isSideB
      ? "border-indigo-500/25"
      : "border-cyan-500/25"
    : "border-slate-800/80";
  const focusCls = isSideB ? "focus:border-indigo-500" : "focus:border-cyan-500";
  const badgeCls = isSideB
    ? "border-indigo-500/35 bg-indigo-500/15 text-indigo-200"
    : "border-cyan-500/35 bg-cyan-500/15 text-cyan-200";
  const inputCls = `h-8 w-full rounded-lg border border-slate-800 bg-slate-900 px-2.5 text-xs text-slate-100 placeholder:text-slate-600 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${focusCls}`;

  return (
    <div className={`space-y-2.5 rounded-xl border bg-slate-950/70 p-2.5 ${borderCls}`}>
      {sideLabel && (
        <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-2">
          <span
            className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase ${badgeCls}`}
          >
            {sideLabel}
          </span>
        </div>
      )}

      {/* Core Retrieval */}
      <div className="space-y-2">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Retrieval &amp; Context
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="How matching passages are found: Hybrid blends meaning and keywords, Dense uses meaning only, Sparse uses keywords only."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Search Mode
              </span>
            </Tooltip>
            <StyledSelect
              focusCls={focusCls}
              value={config.retrieval_mode}
              disabled={disabled}
              onChange={(event) =>
                onChange({ ...config, retrieval_mode: event.target.value as RetrievalMode })
              }
            >
              <option value="hybrid_rrf">Hybrid RRF</option>
              <option value="dense_only">Dense Only</option>
              <option value="sparse_only">Sparse Only</option>
            </StyledSelect>
          </label>

          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Maximum number of top passages shared with the AI model (1–25)."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">Top-K</span>
            </Tooltip>
            <input
              type="number"
              min={1}
              max={25}
              disabled={disabled}
              value={config.top_k}
              onChange={(event) => {
                const n = Number(event.target.value);
                onChange({ ...config, top_k: Number.isFinite(n) ? Math.max(1, Math.min(25, n)) : 5 });
              }}
              className={inputCls}
            />
          </label>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Optional token cap on retrieved context so strategies can be compared at equal context volume. Leave blank for no cap."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Max Context Tokens
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={128000}
              placeholder="No cap"
              disabled={disabled}
              value={config.max_context_tokens ?? ""}
              onChange={(event) => {
                const raw = event.target.value.trim();
                if (raw === "") {
                  onChange({ ...config, max_context_tokens: null });
                } else {
                  const n = Number(raw);
                  onChange({
                    ...config,
                    max_context_tokens: Number.isFinite(n) ? Math.max(64, Math.min(128000, n)) : null,
                  });
                }
              }}
              className={inputCls}
            />
          </label>

          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content={`Whether FlashRank scores concise child snippets before hydration (recommended) or full parent passages.${!isParentChild ? " Requires a Parent-Child index." : ""}`}
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Rerank Target
              </span>
            </Tooltip>
            <StyledSelect
              focusCls={focusCls}
              value={config.rerank_target}
              disabled={disabled || !isParentChild || !config.use_reranker || !config.hydrate_parents}
              onChange={(event) =>
                onChange({ ...config, rerank_target: event.target.value as RerankTarget })
              }
            >
              <option value="child">Child → Parent</option>
              <option value="parent">Parent Passage</option>
            </StyledSelect>
          </label>
        </div>

        <div className="pt-0.5">
          <div className="grid grid-cols-2 gap-2">
            <CheckboxRow
              label="Rerank Passages"
              tooltip="Re-score initial search matches with a cross-encoder or LLM listwise reranker to push the strongest passages to the top."
              tooltipAlign="left"
              value={config.use_reranker}
              ariaLabel="Toggle Reranker"
              disabled={disabled}
              accent={accent}
              onChange={(next) => onChange({ ...config, use_reranker: next })}
            />
            <CheckboxRow
              label="Parent Hydration"
              tooltip={`Expand matched child snippets to their full parent passage before sending to the AI.${!isParentChild ? " Requires a Parent-Child index." : ""}`}
              tooltipAlign="right"
              value={config.hydrate_parents}
              ariaLabel="Toggle Parent Hydration"
              disabled={disabled || !isParentChild}
              accent={accent}
              onChange={(next) => onChange({ ...config, hydrate_parents: next })}
            />
          </div>
        </div>

        <div className="space-y-1">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Choose the local FlashRank ONNX model (512-token cap) or the table-aware LLM Listwise reranker (1500 tokens/passage)."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Reranker Model
              </span>
            </Tooltip>
            <StyledSelect
              focusCls={focusCls}
              aria-label={sideLabel ? `${sideLabel} Reranker Model` : "Reranker Model"}
              value={config.reranker_model ?? DEFAULT_RERANKER_MODEL}
              disabled={disabled || !config.use_reranker}
              onChange={(event) => {
                const selected = event.target.value as RerankerModel;
                onChange({
                  ...config,
                  reranker_model: selected === DEFAULT_RERANKER_MODEL ? null : selected,
                  llm_reranker_model:
                    selected === "llm_listwise" ? (config.llm_reranker_model ?? null) : null,
                });
              }}
            >
              {RERANKER_MODELS.map((opt) => (
                <option key={opt.id} value={opt.id} title={opt.hint}>
                  {opt.label}
                </option>
              ))}
            </StyledSelect>
          </label>
          {config.use_reranker && config.reranker_model === "llm_listwise" && (
            <div className="space-y-1.5 pt-1">
              <div className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Choose which LLM ranks candidate passages when LLM Listwise is active."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">
                    Reranker LLM
                  </span>
                </Tooltip>
                <ModelSelect
                  models={models}
                  value={config.llm_reranker_model ?? DEFAULT_LLM_RERANKER_MODEL}
                  disabled={disabled || !config.use_reranker}
                  accent={accent}
                  size="sm"
                  ariaLabel={sideLabel ? `${sideLabel} Reranker LLM` : "Reranker LLM"}
                  onChange={(modelId) =>
                    onChange({
                      ...config,
                      llm_reranker_model: modelId === DEFAULT_LLM_RERANKER_MODEL ? null : modelId,
                    })
                  }
                />
              </div>
              <p className="text-[11px] text-amber-300/85">
                Table-aware listwise ranking via selected LLM (up to 1500 tok/passage; incurs AI spend).
              </p>
            </div>
          )}
        </div>
      </div>

      {/* Prompt & Context */}
      <div className="space-y-2 border-t border-slate-800/70 pt-2.5">
        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
          Prompt &amp; Generation
        </div>

        <div className="grid grid-cols-3 gap-2">
          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Order in which retrieved passages are placed into the AI prompt."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Context Order
              </span>
            </Tooltip>
            <StyledSelect
              focusCls={focusCls}
              value={config.context_order}
              disabled={disabled}
              onChange={(event) =>
                onChange({ ...config, context_order: event.target.value as ContextOrder })
              }
            >
              <option value="relevance">Relevance</option>
              <option value="document_order">Doc Order</option>
              <option value="lost_in_middle">Lost-in-Mid</option>
            </StyledSelect>
          </label>

          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="center"
              position="top"
              focusable={false}
              content="Controls answer creativity (0.0 = focused & deterministic, higher = more varied)."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Temperature
              </span>
            </Tooltip>
            <input
              type="number"
              step="0.1"
              min={0}
              max={1.5}
              disabled={disabled || !modelSupportsTemp}
              value={config.temperature}
              onChange={(event) => {
                const n = Number(event.target.value);
                onChange({
                  ...config,
                  temperature: Number.isFinite(n) ? Math.max(0, Math.min(1.5, n)) : 0.2,
                });
              }}
              className={inputCls}
            />
            {tempHelperText && (
              <p className="text-[10px] text-amber-300/80">{tempHelperText}</p>
            )}
          </label>

          <label className="space-y-1 text-xs text-slate-400">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Maximum length of the AI's reply in tokens (64–8192)."
            >
              <span className="cursor-help transition-colors hover:text-slate-200">
                Max Tokens
              </span>
            </Tooltip>
            <input
              type="number"
              min={64}
              max={8192}
              step={64}
              disabled={disabled}
              value={config.max_tokens}
              onChange={(event) => {
                const n = Number(event.target.value);
                onChange({
                  ...config,
                  max_tokens: Number.isFinite(n) ? Math.max(64, Math.min(8192, n)) : 2048,
                });
              }}
              className={inputCls}
            />
          </label>
        </div>

        <div className="grid grid-cols-2 gap-2 pt-1">
          <CheckboxRow
            label="Strict Citations"
            tooltip="Require inline [1] citations on every claim. Turn off to let the model write freely without citation markers."
            tooltipAlign="left"
            value={config.strict_citations}
            ariaLabel="Toggle Strict Citations"
            disabled={disabled}
            accent={accent}
            onChange={(next) => onChange({ ...config, strict_citations: next })}
          />
          <CheckboxRow
            label="Metadata Headers"
            tooltip="Show Page and Section labels above each passage in the prompt."
            tooltipAlign="right"
            value={config.include_metadata_headers}
            ariaLabel="Toggle Metadata Headers"
            disabled={disabled}
            accent={accent}
            onChange={(next) => onChange({ ...config, include_metadata_headers: next })}
          />
        </div>
      </div>

      {/* Advanced Retrieval Tuning */}
      {showAdvanced && (
        <div className="space-y-2 border-t border-slate-800/70 pt-2.5">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Advanced Search Tuning
          </div>

          <div className="space-y-1">
            <div className="grid grid-cols-3 gap-2">
              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Smoothing constant k in Reciprocal Rank Fusion (default 60). Lower values amplify top-1 hits."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">RRF k</span>
                </Tooltip>
                <input
                  type="number"
                  min={1}
                  max={1000}
                  disabled={disabled || !isHybrid}
                  value={config.rrf_k}
                  onChange={(event) => {
                    const n = Number(event.target.value);
                    onChange({
                      ...config,
                      rrf_k: Number.isFinite(n) ? Math.max(1, Math.min(1000, n)) : 60,
                    });
                  }}
                  className={inputCls}
                />
              </label>

              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="center"
                  position="top"
                  focusable={false}
                  content="Weight applied to meaning-based vector ranking in RRF fusion."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">Dense Wt</span>
                </Tooltip>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={10}
                  disabled={disabled || !isHybrid}
                  value={config.dense_weight}
                  onChange={(event) => {
                    const n = Number(event.target.value);
                    onChange({
                      ...config,
                      dense_weight: Number.isFinite(n) ? Math.max(0, Math.min(10, n)) : 1,
                    });
                  }}
                  className={inputCls}
                />
              </label>

              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="right"
                  position="top"
                  focusable={false}
                  content="Weight applied to keyword full-text ranking in RRF fusion."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">Sparse Wt</span>
                </Tooltip>
                <input
                  type="number"
                  step="0.1"
                  min={0}
                  max={10}
                  disabled={disabled || !isHybrid}
                  value={config.sparse_weight}
                  onChange={(event) => {
                    const n = Number(event.target.value);
                    onChange({
                      ...config,
                      sparse_weight: Number.isFinite(n) ? Math.max(0, Math.min(10, n)) : 1,
                    });
                  }}
                  className={inputCls}
                />
              </label>
            </div>
            {!isHybrid && (
              <p className="text-[11px] text-slate-500">
                RRF weights apply in Hybrid RRF search mode.
              </p>
            )}
          </div>

          <div className="grid grid-cols-3 gap-2">
            <label className="space-y-1 text-xs text-slate-400">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content="Multiplier applied to Top-K for the first-stage candidate pool (default 4)."
              >
                <span className="cursor-help transition-colors hover:text-slate-200">
                  Pool Multiplier
                </span>
              </Tooltip>
              <input
                type="number"
                min={1}
                max={20}
                placeholder="Default (4)"
                disabled={disabled}
                value={config.candidate_multiplier ?? ""}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === "") {
                    onChange({ ...config, candidate_multiplier: null });
                  } else {
                    const n = Number(raw);
                    onChange({
                      ...config,
                      candidate_multiplier: Number.isFinite(n)
                        ? Math.max(1, Math.min(20, n))
                        : null,
                    });
                  }
                }}
                className={inputCls}
              />
            </label>

            <label className="space-y-1 text-xs text-slate-400">
              <Tooltip
                align="center"
                position="top"
                focusable={false}
                content="Minimum number of first-stage candidates fetched per search leg (default 30)."
              >
                <span className="cursor-help transition-colors hover:text-slate-200">
                  Min Candidates
                </span>
              </Tooltip>
              <input
                type="number"
                min={5}
                max={200}
                placeholder="Default (30)"
                disabled={disabled}
                value={config.min_candidates ?? ""}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === "") {
                    onChange({ ...config, min_candidates: null });
                  } else {
                    const n = Number(raw);
                    onChange({
                      ...config,
                      min_candidates: Number.isFinite(n)
                        ? Math.max(5, Math.min(200, n))
                        : null,
                    });
                  }
                }}
                className={inputCls}
              />
            </label>

            <label className="space-y-1 text-xs text-slate-400">
              <Tooltip
                align="right"
                position="top"
                focusable={false}
                content="Exact candidate pool cap sent to FlashRank (1–200). Leave blank for Auto (max(3×K, 20))."
              >
                <span className="cursor-help transition-colors hover:text-slate-200">
                  Rerank Pool
                </span>
              </Tooltip>
              <input
                type="number"
                min={1}
                max={200}
                placeholder="Auto (3×K, ≥20)"
                disabled={disabled || !config.use_reranker}
                value={config.rerank_pool_size ?? ""}
                onChange={(event) => {
                  const raw = event.target.value.trim();
                  if (raw === "") {
                    onChange({ ...config, rerank_pool_size: null });
                  } else {
                    const n = Number(raw);
                    onChange({
                      ...config,
                      rerank_pool_size: Number.isFinite(n)
                        ? Math.max(1, Math.min(200, n))
                        : null,
                    });
                  }
                }}
                className={inputCls}
              />
            </label>
          </div>

          <div className="space-y-1">
            <div className="grid grid-cols-2 items-end gap-2">
              <label className="space-y-1 text-xs text-slate-400">
                <Tooltip
                  align="left"
                  position="top"
                  focusable={false}
                  content="Strict Only requires all query words (pure PostgreSQL FTS baseline); Strict + OR Fallback widens empty hits; Always OR matches any word."
                >
                  <span className="cursor-help transition-colors hover:text-slate-200">
                    Keyword Mode
                  </span>
                </Tooltip>
                <StyledSelect
                  focusCls={focusCls}
                  value={config.fts_mode}
                  disabled={disabled || !usesSparse}
                  onChange={(event) =>
                    onChange({ ...config, fts_mode: event.target.value as FtsMode })
                  }
                >
                  <option value="strict_with_or_fallback">Strict + OR Fallback</option>
                  <option value="strict_only">Strict Only</option>
                  <option value="always_or">Always OR</option>
                </StyledSelect>
              </label>

              <CheckboxRow
                label="Length Norm"
                tooltip="Normalize keyword scores by passage length so longer passages don't win just by being longer."
                tooltipAlign="right"
                value={config.fts_length_norm}
                ariaLabel="Toggle Keyword Length Normalization"
                disabled={disabled || !usesSparse}
                accent={accent}
                onChange={(next) => onChange({ ...config, fts_length_norm: next })}
              />
            </div>
            {!usesSparse && (
              <p className="text-[11px] text-slate-500">
                Keyword settings apply in Hybrid RRF or Sparse Only mode.
              </p>
            )}
          </div>

          <div className="space-y-1 pt-0.5">
            <label className="space-y-1 text-xs text-slate-400">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content={`How multiple matched child hits for the same parent passage are scored: Max keeps the strongest single child (MaxP), RRF Bonus adds a damped boost for extra child hits, and Sum adds all child scores (SumP).${!isParentChild || !config.hydrate_parents ? " Requires a Parent-Child index with Parent Hydration enabled." : ""}`}
              >
                <span className="cursor-help transition-colors hover:text-slate-200">
                  Parent Aggregation
                </span>
              </Tooltip>
              <StyledSelect
                focusCls={focusCls}
                value={config.parent_score_aggregation ?? "max"}
                disabled={disabled || !isParentChild || !config.hydrate_parents}
                onChange={(event) =>
                  onChange({
                    ...config,
                    parent_score_aggregation: event.target.value as ParentScoreAggregation,
                  })
                }
              >
                <option value="max">Max (First-Hit)</option>
                <option value="rrf_bonus">RRF Bonus (Multi-Hit)</option>
                <option value="sum">Sum (All Hits)</option>
              </StyledSelect>
            </label>
          </div>
        </div>
      )}
    </div>
  );
}

export function PipelineConfigDrawer({
  mode,
  configA,
  configB,
  onChangeA,
  onChangeB,
  readyIndexes,
  indexAId,
  indexBId,
  onIndexAChange,
  onIndexBChange,
  models,
  modelA,
  modelB,
  judgeModel,
  runEval = true,
  onModelAChange,
  onModelBChange,
  onJudgeModelChange,
  onRunEvalChange,
  disabled = false,
  onClose,
}: PipelineConfigDrawerProps) {
  const [showAdvanced, setShowAdvanced] = useState(false);

  const indexA = readyIndexes.find((idx) => idx.id === indexAId);
  const indexB = readyIndexes.find((idx) => idx.id === indexBId);
  const strategyCounts = new Map<string, number>();
  for (const idx of readyIndexes) {
    strategyCounts.set(idx.strategy, (strategyCounts.get(idx.strategy) ?? 0) + 1);
  }
  const duplicateStrategies = new Set<string>(
    Array.from(strategyCounts.entries())
      .filter(([, count]) => count > 1)
      .map(([strategy]) => strategy)
  );
  const modelASpec = models.find((m) => m.id === modelA);
  const modelBSpec = models.find((m) => m.id === modelB);
  const modelASupportsTemp = modelASpec?.supports_temperature ?? true;
  const modelBSupportsTemp = modelBSpec?.supports_temperature ?? true;
  const sharedIsParentChild = indexA?.strategy === "parent_child";
  const strategyIsParentChild =
    indexA?.strategy === "parent_child" || indexB?.strategy === "parent_child";

  const sharedTempSupported =
    mode === "model_comparison" ? modelASupportsTemp || modelBSupportsTemp : modelASupportsTemp;
  const sharedTempHelperText =
    mode === "model_comparison"
      ? !sharedTempSupported
        ? "Fixed by selected models"
        : !modelASupportsTemp || !modelBSupportsTemp
          ? "Fixed on one selected model"
          : undefined
      : !modelASupportsTemp
        ? "Fixed by selected model"
        : undefined;

  const headerTitle =
    mode === "model_comparison"
      ? "Configure Model Comparison (A vs B)"
      : mode === "strategy_comparison"
        ? "Configure Strategy Comparison (A vs B)"
        : "Configure Pipeline Ablation (A vs B)";

  function handleSwapSides() {
    if (mode === "model_comparison") {
      const prevModelA = modelA;
      onModelAChange(modelB);
      onModelBChange(prevModelA);
      return;
    }
    if (mode === "strategy_comparison") {
      onIndexAChange(indexBId);
      onIndexBChange(indexAId);
      return;
    }
    const prevA = { ...configA };
    onChangeA({ ...configB });
    onChangeB(prevA);
  }

  return (
    <div className="flex max-h-[calc(100vh-8.5rem)] flex-col rounded-xl border border-slate-700/80 bg-slate-900/95 shadow-xl">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-t-xl border-b border-slate-800/80 px-3 py-2">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-200">
          <SlidersHorizontal className="h-3.5 w-3.5 text-cyan-400" />
          <span>{headerTitle}</span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {mode === "ablation" && (
            <button
              type="button"
              disabled={disabled}
              onClick={() => onChangeB({ ...configA })}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs font-medium text-slate-300 transition hover:border-cyan-500/40 hover:text-cyan-200 disabled:opacity-50"
            >
              <Copy className="h-3 w-3" />
              <span>Copy A → B</span>
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={handleSwapSides}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs font-medium text-slate-300 transition hover:border-indigo-500/40 hover:text-indigo-200 disabled:opacity-50"
          >
            <ArrowLeftRight className="h-3 w-3" />
            <span>Swap A ↔ B</span>
          </button>
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Disable FlashRank reranking, Parent Hydration, Metadata Headers, and OR keyword fallback to benchmark a clean baseline."
          >
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                onChangeA(createCleanBaselineSideConfig());
                if (mode === "ablation") {
                  onChangeB(createCleanBaselineSideConfig());
                }
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-2 py-1 text-xs font-medium text-emerald-200 transition hover:border-emerald-400/60 hover:bg-emerald-500/20 disabled:opacity-50"
            >
              <span>Clean Baseline</span>
            </button>
          </Tooltip>
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              onChangeA(createSideConfig());
              if (mode === "ablation") {
                onChangeB(createSideConfig());
              }
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs font-medium text-slate-300 transition hover:border-slate-600 hover:text-white disabled:opacity-50"
          >
            <RotateCcw className="h-3 w-3" />
            <span>Reset Defaults</span>
          </button>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-1 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/25"
          >
            <Check className="h-3.5 w-3.5" />
            <span>Done</span>
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-3 py-2.5">
        {mode === "ablation" && (
          <>
            <div className="space-y-2 rounded-xl border border-slate-800/90 bg-slate-950/60 p-2.5">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <Lock className="h-3 w-3 text-cyan-400" />
                <span>Shared Baseline — held constant across Side A &amp; B</span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div className="space-y-1 text-xs text-slate-400">
                  <span className="block">Shared Model</span>
                  <ModelSelect
                    models={models}
                    value={modelA}
                    disabled={disabled}
                    accent="cyan"
                    size="sm"
                    ariaLabel="Shared Model"
                    onChange={onModelAChange}
                  />
                </div>

                <label className="space-y-1 text-xs text-slate-400">
                  <span className="block">Shared Chunking Index</span>
                  <StyledSelect
                    focusCls="focus:border-cyan-500"
                    value={indexAId}
                    disabled={disabled || readyIndexes.length === 0}
                    aria-label="Shared Chunking Index"
                    onChange={(event) => onIndexAChange(event.target.value)}
                  >
                    {readyIndexes.length === 0 ? (
                      <option value="">No ready indexes</option>
                    ) : (
                      readyIndexes.map((idx) => (
                        <option key={idx.id} value={idx.id}>
                          {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                        </option>
                      ))
                    )}
                  </StyledSelect>
                </label>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
              <PipelineSettingsPanel
                sideLabel="Side A"
                accent="cyan"
                config={configA}
                onChange={onChangeA}
                models={models}
                isParentChild={sharedIsParentChild}
                modelSupportsTemp={modelASupportsTemp}
                tempHelperText={sharedTempHelperText}
                disabled={disabled}
                showAdvanced={showAdvanced}
              />
              <PipelineSettingsPanel
                sideLabel="Side B"
                accent="indigo"
                config={configB}
                onChange={onChangeB}
                models={models}
                isParentChild={sharedIsParentChild}
                modelSupportsTemp={modelASupportsTemp}
                tempHelperText={sharedTempHelperText}
                disabled={disabled}
                showAdvanced={showAdvanced}
              />
            </div>
          </>
        )}

        {mode === "model_comparison" && (
          <>
            <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
              <div className="space-y-2 rounded-xl border border-cyan-500/25 bg-slate-950/70 p-2.5">
                <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-1.5">
                  <span className="rounded border border-cyan-500/35 bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-cyan-200">
                    Side A
                  </span>
                </div>
                <div className="space-y-1 text-xs text-slate-400">
                  <span className="block">Model A</span>
                  <ModelSelect
                    models={models}
                    value={modelA}
                    disabled={disabled}
                    accent="cyan"
                    size="sm"
                    ariaLabel="Side A Model"
                    onChange={onModelAChange}
                  />
                </div>
              </div>

              <div className="space-y-2 rounded-xl border border-indigo-500/25 bg-slate-950/70 p-2.5">
                <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-1.5">
                  <span className="rounded border border-indigo-500/35 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-indigo-200">
                    Side B
                  </span>
                </div>
                <div className="space-y-1 text-xs text-slate-400">
                  <span className="block">Model B</span>
                  <ModelSelect
                    models={models}
                    value={modelB}
                    disabled={disabled}
                    accent="indigo"
                    size="sm"
                    ariaLabel="Side B Model"
                    onChange={onModelBChange}
                  />
                </div>
              </div>
            </div>

            <div className="space-y-2 rounded-xl border border-slate-800/90 bg-slate-950/50 p-2.5">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <Lock className="h-3 w-3 text-cyan-400" />
                <span>Shared Baseline &amp; Pipeline Settings</span>
              </div>
              <label className="block space-y-1 text-xs text-slate-400">
                <span className="block">Shared Chunking Index</span>
                <StyledSelect
                  focusCls="focus:border-cyan-500"
                  value={indexAId}
                  disabled={disabled || readyIndexes.length === 0}
                  aria-label="Shared Chunking Index"
                  onChange={(event) => onIndexAChange(event.target.value)}
                >
                  {readyIndexes.length === 0 ? (
                    <option value="">No ready indexes</option>
                  ) : (
                    readyIndexes.map((idx) => (
                      <option key={idx.id} value={idx.id}>
                        {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                      </option>
                    ))
                  )}
                </StyledSelect>
              </label>

              <PipelineSettingsPanel
                accent="cyan"
                config={configA}
                onChange={onChangeA}
                models={models}
                isParentChild={sharedIsParentChild}
                modelSupportsTemp={sharedTempSupported}
                tempHelperText={sharedTempHelperText}
                disabled={disabled}
                showAdvanced={showAdvanced}
              />
            </div>
          </>
        )}

        {mode === "strategy_comparison" && (
          <>
            <div className="grid grid-cols-1 gap-2.5 xl:grid-cols-2">
              <div className="space-y-2 rounded-xl border border-cyan-500/25 bg-slate-950/70 p-2.5">
                <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-1.5">
                  <span className="rounded border border-cyan-500/35 bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-cyan-200">
                    Side A
                  </span>
                </div>
                <label className="block space-y-1 text-xs text-slate-400">
                  <span className="block">Chunking Index A</span>
                  <StyledSelect
                    focusCls="focus:border-cyan-500"
                    value={indexAId}
                    disabled={disabled || readyIndexes.length === 0}
                    aria-label="Side A Chunking Index"
                    onChange={(event) => onIndexAChange(event.target.value)}
                  >
                    {readyIndexes.length === 0 ? (
                      <option value="">No ready indexes</option>
                    ) : (
                      readyIndexes.map((idx) => (
                        <option key={idx.id} value={idx.id}>
                          {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                        </option>
                      ))
                    )}
                  </StyledSelect>
                </label>
              </div>

              <div className="space-y-2 rounded-xl border border-indigo-500/25 bg-slate-950/70 p-2.5">
                <div className="flex items-center justify-between gap-2 border-b border-slate-800/80 pb-1.5">
                  <span className="rounded border border-indigo-500/35 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-indigo-200">
                    Side B
                  </span>
                </div>
                <label className="block space-y-1 text-xs text-slate-400">
                  <span className="block">Chunking Index B</span>
                  <StyledSelect
                    focusCls="focus:border-indigo-500"
                    value={indexBId}
                    disabled={disabled || readyIndexes.length === 0}
                    aria-label="Side B Chunking Index"
                    onChange={(event) => onIndexBChange(event.target.value)}
                  >
                    {readyIndexes.length === 0 ? (
                      <option value="">No ready indexes</option>
                    ) : (
                      readyIndexes.map((idx) => (
                        <option key={idx.id} value={idx.id}>
                          {formatIndexOption(idx, duplicateStrategies.has(idx.strategy))}
                        </option>
                      ))
                    )}
                  </StyledSelect>
                </label>
              </div>
            </div>

            <div className="space-y-2 rounded-xl border border-slate-800/90 bg-slate-950/50 p-2.5">
              <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                <Lock className="h-3 w-3 text-cyan-400" />
                <span>Shared Baseline &amp; Pipeline Settings</span>
              </div>
              <div className="space-y-1 text-xs text-slate-400">
                <span className="block">Shared Model</span>
                <ModelSelect
                  models={models}
                  value={modelA}
                  disabled={disabled}
                  accent="cyan"
                  size="sm"
                  ariaLabel="Shared Model"
                  onChange={onModelAChange}
                />
              </div>

              <PipelineSettingsPanel
                accent="cyan"
                config={configA}
                onChange={onChangeA}
                models={models}
                isParentChild={strategyIsParentChild}
                modelSupportsTemp={modelASupportsTemp}
                tempHelperText={sharedTempHelperText}
                disabled={disabled}
                showAdvanced={showAdvanced}
              />
            </div>
          </>
        )}
      </div>

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-b-xl border-t border-slate-800/80 bg-slate-900/95 px-3 py-2">
        <button
          type="button"
          onClick={() => setShowAdvanced((prev) => !prev)}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium text-slate-400 transition hover:text-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500/60"
        >
          <ChevronDown
            className={`h-3.5 w-3.5 transition-transform ${showAdvanced ? "rotate-180" : ""}`}
          />
          <span>{showAdvanced ? "Hide Advanced Search Tuning" : "Show Advanced Search Tuning"}</span>
        </button>

        <div className="flex flex-wrap items-center gap-2">
          {onRunEvalChange && (
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Toggle automatic LLM-as-a-Judge evaluation after streaming. Turn Off for latency-only runs at lower API RPM."
            >
              <button
                type="button"
                role="switch"
                aria-checked={runEval}
                disabled={disabled}
                onClick={() => onRunEvalChange(!runEval)}
                className={`inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
                  runEval
                    ? "border-indigo-500/45 bg-indigo-500/15 text-indigo-200"
                    : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    runEval ? "bg-indigo-400" : "bg-slate-600"
                  }`}
                />
                <span>Run AI Judge: {runEval ? "On" : "Off"}</span>
              </button>
            </Tooltip>
          )}
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="The AI judge that grades both answers on accuracy, relevance, and how well they cite the document."
          >
            <span className="inline-flex cursor-help items-center gap-1.5 text-xs text-slate-400 transition-colors hover:text-slate-200">
              <Scale className="h-3.5 w-3.5 text-indigo-400" />
              <span>AI Judge</span>
            </span>
          </Tooltip>
          <div className="w-56">
            <ModelSelect
              models={models}
              value={judgeModel}
              disabled={disabled || !runEval}
              accent="slate"
              size="sm"
              dropdownPosition="top"
              ariaLabel="Judge Model"
              onChange={onJudgeModelChange}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
