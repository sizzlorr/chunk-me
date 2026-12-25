import { ChevronDown } from "lucide-react";
import {
  RERANKER_MODELS,
  type FtsMode,
  type ModelCatalogItem,
  type ParentScoreAggregation,
  type RerankerModel,
  type RerankTarget,
  type RetrievalMode,
  type SidePipelineConfig,
} from "../../../api/types";
import {
  DEFAULT_LLM_RERANKER_MODEL,
  DEFAULT_RERANKER_MODEL,
} from "../../../utils/pipelineConfig";
import { Tooltip } from "../../ui/Tooltip";
import { ModelSelect } from "../ModelSelect";
import {
  CheckboxRow,
  countAdvancedOverrides,
  diffRingClass,
  StyledSelect,
} from "./FormPrimitives";

interface RetrievalSettingsSectionProps {
  sideLabel?: string;
  accent: "cyan" | "indigo";
  config: SidePipelineConfig;
  otherConfig?: SidePipelineConfig;
  onChange: (next: SidePipelineConfig) => void;
  models: ModelCatalogItem[];
  isParentChild: boolean;
  disabled: boolean;
  focusCls: string;
  inputCls: string;
  sectionCardCls: string;
}

export function RetrievalSettingsSection({
  sideLabel,
  accent,
  config,
  otherConfig,
  onChange,
  models,
  isParentChild,
  disabled,
  focusCls,
  inputCls,
  sectionCardCls,
}: RetrievalSettingsSectionProps) {
  const diff = (changed: boolean) =>
    diffRingClass(Boolean(otherConfig && changed), accent) || "border-[var(--border-subtle)]";

  return (
    <div className={`space-y-2.5 ${sectionCardCls}`}>
      <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
        Retrieval
      </div>

      <div className="grid grid-cols-2 gap-2">
        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="left"
            position="top"
            focusable={false}
            content="How matching passages are found: Hybrid blends meaning and keywords, Dense uses meaning only, Sparse uses keywords only."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Search Mode
            </span>
          </Tooltip>
          <StyledSelect
            focusCls={focusCls}
            diffCls={diff(
              otherConfig !== undefined && config.retrieval_mode !== otherConfig.retrieval_mode
            )}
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

        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content="Maximum number of top passages shared with the AI model (1–25)."
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Top-K
            </span>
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
            className={`${inputCls} ${diff(
              otherConfig !== undefined && config.top_k !== otherConfig.top_k
            )}`}
          />
        </label>
      </div>

      <div className="space-y-2 border-t border-dashed border-[var(--border-subtle)] pt-2.5">
        <CheckboxRow
          label="Rerank Passages"
          tooltip="Re-score initial search matches with a cross-encoder or LLM listwise reranker to push the strongest passages to the top."
          tooltipAlign="left"
          value={config.use_reranker}
          ariaLabel="Toggle Reranker"
          disabled={disabled}
          accent={accent}
          highlighted={otherConfig !== undefined && config.use_reranker !== otherConfig.use_reranker}
          onChange={(next) => onChange({ ...config, use_reranker: next })}
        />

        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <label className="block space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="left"
              position="top"
              focusable={false}
              content="Choose the local FlashRank ONNX model (512-token cap) or the table-aware LLM Listwise reranker (1500 tokens/passage)."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Reranker Model
              </span>
            </Tooltip>
            <StyledSelect
              focusCls={focusCls}
              diffCls={diff(
                otherConfig !== undefined &&
                  (config.reranker_model ?? DEFAULT_RERANKER_MODEL) !==
                    (otherConfig.reranker_model ?? DEFAULT_RERANKER_MODEL)
              )}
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

          <div className="space-y-1 text-xs text-[var(--text-secondary)]">
            <Tooltip
              align="right"
              position="top"
              focusable={false}
              content="Choose which LLM ranks candidate passages when LLM Listwise is active (table-aware listwise ranking via selected LLM; up to 1500 tok/passage, incurs AI spend)."
            >
              <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                Reranker LLM
              </span>
            </Tooltip>
            <ModelSelect
              models={models}
              value={config.llm_reranker_model ?? DEFAULT_LLM_RERANKER_MODEL}
              disabled={disabled || !config.use_reranker || config.reranker_model !== "llm_listwise"}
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
        </div>
      </div>

      <div className="grid grid-cols-1 gap-2 border-t border-dashed border-[var(--border-subtle)] pt-2.5 sm:grid-cols-2 sm:items-end">
        <CheckboxRow
          label="Parent Hydration"
          tooltip={`Expand matched child snippets to their full parent passage before sending to the AI.${!isParentChild ? " Requires a Parent-Child index." : ""}`}
          tooltipAlign="left"
          value={config.hydrate_parents}
          ariaLabel="Toggle Parent Hydration"
          disabled={disabled || !isParentChild}
          accent={accent}
          highlighted={
            otherConfig !== undefined && config.hydrate_parents !== otherConfig.hydrate_parents
          }
          onChange={(next) => onChange({ ...config, hydrate_parents: next })}
        />

        <label className="space-y-1 text-xs text-[var(--text-secondary)]">
          <Tooltip
            align="right"
            position="top"
            focusable={false}
            content={`Whether FlashRank scores concise child snippets before hydration (recommended) or full parent passages.${!isParentChild ? " Requires a Parent-Child index." : ""}`}
          >
            <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
              Rerank Target
            </span>
          </Tooltip>
          <StyledSelect
            focusCls={focusCls}
            diffCls={diff(
              otherConfig !== undefined && config.rerank_target !== otherConfig.rerank_target
            )}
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
    </div>
  );
}

interface AdvancedSearchTuningSectionProps {
  accent: "cyan" | "indigo";
  config: SidePipelineConfig;
  otherConfig?: SidePipelineConfig;
  onChange: (next: SidePipelineConfig) => void;
  isParentChild: boolean;
  disabled: boolean;
  showAdvanced: boolean;
  onToggleAdvanced: () => void;
  focusCls: string;
  inputCls: string;
  sectionCardCls: string;
}

export function AdvancedSearchTuningSection({
  accent,
  config,
  otherConfig,
  onChange,
  isParentChild,
  disabled,
  showAdvanced,
  onToggleAdvanced,
  focusCls,
  inputCls,
  sectionCardCls,
}: AdvancedSearchTuningSectionProps) {
  const isHybrid = config.retrieval_mode === "hybrid_rrf";
  const usesSparse = config.retrieval_mode !== "dense_only";
  const diff = (changed: boolean) =>
    diffRingClass(Boolean(otherConfig && changed), accent) || "border-[var(--border-subtle)]";
  const advModifiedCount = countAdvancedOverrides(config, isParentChild);

  return (
    <div className={sectionCardCls}>
      <button
        type="button"
        aria-expanded={showAdvanced}
        onClick={onToggleAdvanced}
        className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md py-0.5 text-left text-xs font-medium text-[var(--text-secondary)] transition hover:text-[var(--text-primary)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
      >
        <span className="inline-flex items-center gap-1.5">
          <ChevronDown
            className={`h-3.5 w-3.5 transition-transform ${showAdvanced ? "rotate-180" : ""}`}
          />
          <span className="text-[11px] font-semibold uppercase tracking-wider">
            Advanced Search Tuning
          </span>
        </span>
        {advModifiedCount > 0 && (
          <span className="rounded-full bg-[var(--accent-soft)] px-2 py-0.5 font-mono text-[10px] font-medium tabular-nums text-[var(--accent-primary)]">
            {advModifiedCount} modified
          </span>
        )}
      </button>

      {showAdvanced && (
        <div className="mt-2.5 space-y-2.5 border-t border-dashed border-[var(--border-subtle)] pt-2.5">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content={`Smoothing constant k in Reciprocal Rank Fusion (default 60). Lower values amplify top-1 hits.${!isHybrid ? " Applies in Hybrid RRF mode." : ""}`}
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                  RRF k
                </span>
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
                className={`${inputCls} ${diff(
                  otherConfig !== undefined && config.rrf_k !== otherConfig.rrf_k
                )}`}
              />
            </label>

            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <Tooltip
                align="center"
                position="top"
                focusable={false}
                content={`Weight applied to meaning-based vector ranking in RRF fusion.${!isHybrid ? " Applies in Hybrid RRF mode." : ""}`}
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                  Dense Wt
                </span>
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
                className={`${inputCls} ${diff(
                  otherConfig !== undefined && config.dense_weight !== otherConfig.dense_weight
                )}`}
              />
            </label>

            <label className="col-span-2 space-y-1 text-xs text-[var(--text-secondary)] sm:col-span-1">
              <Tooltip
                align="right"
                position="top"
                focusable={false}
                content={`Weight applied to keyword full-text ranking in RRF fusion.${!isHybrid ? " Applies in Hybrid RRF mode." : ""}`}
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                  Sparse Wt
                </span>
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
                className={`${inputCls} ${diff(
                  otherConfig !== undefined && config.sparse_weight !== otherConfig.sparse_weight
                )}`}
              />
            </label>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content="Multiplier applied to Top-K for the first-stage candidate pool (default 4)."
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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
                className={`${inputCls} ${diff(
                  otherConfig !== undefined &&
                    config.candidate_multiplier !== otherConfig.candidate_multiplier
                )}`}
              />
            </label>

            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <Tooltip
                align="center"
                position="top"
                focusable={false}
                content="Minimum number of first-stage candidates fetched per search leg (default 30)."
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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
                      min_candidates: Number.isFinite(n) ? Math.max(5, Math.min(200, n)) : null,
                    });
                  }
                }}
                className={`${inputCls} ${diff(
                  otherConfig !== undefined && config.min_candidates !== otherConfig.min_candidates
                )}`}
              />
            </label>

            <label className="col-span-2 space-y-1 text-xs text-[var(--text-secondary)] sm:col-span-1">
              <Tooltip
                align="right"
                position="top"
                focusable={false}
                content="Exact candidate pool cap sent to FlashRank (1–200). Leave blank for Auto (max(3×K, 20))."
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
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
                      rerank_pool_size: Number.isFinite(n) ? Math.max(1, Math.min(200, n)) : null,
                    });
                  }
                }}
                className={`${inputCls} ${diff(
                  otherConfig !== undefined &&
                    (config.rerank_pool_size ?? null) !== (otherConfig.rerank_pool_size ?? null)
                )}`}
              />
            </label>
          </div>

          <div className="grid grid-cols-2 items-end gap-2 border-t border-dashed border-[var(--border-subtle)] pt-2.5">
            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content={`Strict Only requires all query words (pure PostgreSQL FTS baseline); Strict + OR Fallback widens empty hits; Always OR matches any word.${!usesSparse ? " Applies in Hybrid RRF or Sparse Only mode." : ""}`}
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                  Keyword Mode
                </span>
              </Tooltip>
              <StyledSelect
                focusCls={focusCls}
                diffCls={diff(
                  otherConfig !== undefined && config.fts_mode !== otherConfig.fts_mode
                )}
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
              tooltip={`Normalize keyword scores by passage length so longer passages don't win just by being longer.${!usesSparse ? " Applies in Hybrid RRF or Sparse Only mode." : ""}`}
              tooltipAlign="right"
              value={config.fts_length_norm}
              ariaLabel="Toggle Keyword Length Normalization"
              disabled={disabled || !usesSparse}
              accent={accent}
              highlighted={
                otherConfig !== undefined &&
                config.fts_length_norm !== otherConfig.fts_length_norm
              }
              onChange={(next) => onChange({ ...config, fts_length_norm: next })}
            />
          </div>

          <div className="space-y-1 border-t border-dashed border-[var(--border-subtle)] pt-2.5">
            <label className="space-y-1 text-xs text-[var(--text-secondary)]">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content={`How multiple matched child hits for the same parent passage are scored: Max keeps the strongest single child (MaxP), RRF Bonus adds a damped boost for extra child hits, and Sum adds all child scores (SumP).${!isParentChild || !config.hydrate_parents ? " Requires a Parent-Child index with Parent Hydration enabled." : ""}`}
              >
                <span className="cursor-help transition-colors hover:text-[var(--text-primary)]">
                  Parent Aggregation
                </span>
              </Tooltip>
              <StyledSelect
                focusCls={focusCls}
                diffCls={diff(
                  otherConfig !== undefined &&
                    (config.parent_score_aggregation ?? "max") !==
                      (otherConfig.parent_score_aggregation ?? "max")
                )}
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
