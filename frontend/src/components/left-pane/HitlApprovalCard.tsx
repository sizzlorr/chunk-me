import { X } from "lucide-react";
import { useEffect, useState } from "react";
import type {
  ChunkingConfig,
  ConfigPreset,
  DocumentSummary,
  ProfilerRecommendation,
  SessionRole,
} from "../../api/types";
import { StrategyForm, type EmbeddingProviderAvailability } from "./StrategyForm";

const CLEAN_BASELINE_CHUNKING_CONFIG: ChunkingConfig = {
  strategy: "recursive",
  chunk_size: 512,
  chunk_overlap: 64,
  separators: ["\n\n", "\n", ". ", " ", ""],
  contextual_prefix: false,
  embedding_provider: "gemini",
  strip_headers_footers: false,
  normalize_dot_leaders: false,
  table_format: "markdown",
  include_figures: false,
};

function formatStrategyLabel(strategy: ChunkingConfig["strategy"]): string {
  switch (strategy) {
    case "parent_child":
      return "Parent-Child";
    case "semantic":
      return "Semantic";
    case "recursive":
      return "Recursive";
    case "markdown":
      return "Markdown";
  }
}

interface HitlApprovalCardProps {
  document: DocumentSummary;
  recommendation: ProfilerRecommendation | null;
  approving: boolean;
  dismissing?: boolean;
  providerAvailability: EmbeddingProviderAvailability;
  presets: ConfigPreset[];
  authRole: SessionRole;
  onPresetsChanged?: () => void;
  onApprove: (config: ChunkingConfig, name: string | null) => void;
  onCancel?: () => void;
}

export function HitlApprovalCard({
  document,
  recommendation,
  approving,
  dismissing = false,
  providerAvailability,
  presets,
  authRole,
  onPresetsChanged,
  onApprove,
  onCancel,
}: HitlApprovalCardProps) {
  const [useAlternativeConfig, setUseAlternativeConfig] = useState(false);
  const [useCleanBaseline, setUseCleanBaseline] = useState(false);

  useEffect(() => {
    setUseAlternativeConfig(false);
    setUseCleanBaseline(false);
  }, [document.id]);

  return (
    <div className="space-y-2.5 rounded-xl border border-amber-500/40 bg-amber-950/20 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-semibold text-amber-200">
          Human-in-the-Loop Approval
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={approving || dismissing}
            onClick={() => {
              const next = !useCleanBaseline;
              setUseCleanBaseline(next);
              if (next) {
                setUseAlternativeConfig(false);
              }
            }}
            className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
              useCleanBaseline
                ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/30"
                : "border-slate-700 bg-slate-900/80 text-slate-300 hover:border-slate-500 hover:text-white"
            }`}
          >
            {useCleanBaseline ? "Profiler Config" : "Clean Baseline"}
          </button>
          {recommendation?.alternative_config && (
            <button
              type="button"
              disabled={approving || dismissing}
              onClick={() => {
                setUseCleanBaseline(false);
                setUseAlternativeConfig((prev) => !prev);
              }}
              className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
                useAlternativeConfig
                  ? "border-cyan-400/50 bg-cyan-500/20 text-cyan-200 hover:bg-cyan-500/30"
                  : "border-amber-400/40 bg-amber-500/15 text-amber-100 hover:border-amber-300/60 hover:bg-amber-500/25"
              }`}
            >
              {useAlternativeConfig
                ? `Back to ${formatStrategyLabel(recommendation.recommended_config.strategy)}`
                : `Switch to ${formatStrategyLabel(recommendation.alternative_config.strategy)}`}
            </button>
          )}
          {onCancel && (
            <button
              type="button"
              disabled={approving || dismissing}
              onClick={onCancel}
              aria-label="Cancel Profiler approval"
              title="Cancel Profiler approval"
              className="inline-flex h-6 w-6 items-center justify-center rounded-lg border border-slate-700 bg-slate-900/80 text-slate-400 transition hover:border-slate-500 hover:text-white disabled:opacity-50"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
      <p className="text-xs leading-relaxed text-amber-100/80">
        Review or customize the Profiler Agent&apos;s chunking and embedding settings before
        starting background indexing.
      </p>
      <StrategyForm
        key={`${document.id}-${recommendation ? "hydrated" : "fallback"}-${useCleanBaseline ? "baseline" : "rec"}`}
        initialConfig={
          useCleanBaseline
            ? CLEAN_BASELINE_CHUNKING_CONFIG
            : ((useAlternativeConfig && recommendation?.alternative_config
                ? recommendation.alternative_config
                : recommendation?.recommended_config) ?? CLEAN_BASELINE_CHUNKING_CONFIG)
        }
        submitLabel="Approve & Index"
        submitting={approving}
        cancelling={dismissing}
        hasCleanedText={document.has_cleaned_text ?? false}
        figureCount={document.figure_count ?? document.features?.figure_count ?? 0}
        providerAvailability={providerAvailability}
        presets={presets}
        authRole={authRole}
        onPresetsChanged={onPresetsChanged}
        onSubmit={onApprove}
        onCancel={onCancel}
      />
    </div>
  );
}
