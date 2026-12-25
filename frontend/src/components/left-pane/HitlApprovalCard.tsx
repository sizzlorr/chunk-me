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
    <div className="space-y-2.5 rounded-2xl border border-[var(--border-subtle)] bg-[var(--status-warning-soft)] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-[13px] font-medium text-[var(--status-warning)]">
          Human-in-the-loop approval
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
            className={`cursor-pointer rounded-full px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
              useCleanBaseline
                ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                : "bg-[var(--bg-pane)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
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
              className={`cursor-pointer rounded-full px-2.5 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
                useAlternativeConfig
                  ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                  : "bg-[var(--bg-pane)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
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
              className="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-full bg-[var(--bg-pane)] text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
      <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
        Review or customize the Profiler Agent&apos;s chunking and embedding settings before
        starting background indexing.
      </p>
      <div className="rounded-xl bg-[var(--bg-pane)] p-2.5">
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
    </div>
  );
}
