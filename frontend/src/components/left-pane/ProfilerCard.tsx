import { AlertTriangle, Bot, ChevronDown, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import type {
  ConfidenceTier,
  DocumentFeatures,
  ProfilerRecommendation,
} from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

function formatCompactTokens(tokens: number): string {
  if (tokens >= 1000) {
    return `${(tokens / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  }
  return String(tokens);
}

function formatCodePercentage(ratio: number): string {
  if (ratio <= 0) {
    return "0%";
  }
  const pct = Math.round(ratio * 100);
  return pct === 0 ? "<1%" : `${pct}%`;
}

export function formatProfilerCompactSummary(features: DocumentFeatures): string {
  const figureCount = features.figure_count ?? 0;
  return [
    features.detected_format.toUpperCase(),
    `${features.page_count}p`,
    `${formatCompactTokens(features.token_count)} tok`,
    `${features.header_count} hdr`,
    `${features.table_line_count} tbl`,
    ...(figureCount > 0 ? [`${figureCount} fig`] : []),
  ].join(" · ");
}

export function resolveConfidenceTier(recommendation: ProfilerRecommendation): ConfidenceTier {
  if (recommendation.confidence_tier) {
    return recommendation.confidence_tier;
  }
  if (recommendation.confidence >= 0.8) {
    return "high";
  }
  if (recommendation.confidence >= 0.65) {
    return "medium";
  }
  return "low";
}

export function tierBadgeClasses(tier: ConfidenceTier): string {
  switch (tier) {
    case "high":
      return "bg-[var(--status-success-soft)] text-[var(--status-success)]";
    case "medium":
      return "bg-[var(--status-warning-soft)] text-[var(--status-warning)]";
    case "low":
      return "bg-[var(--status-danger-soft)] text-[var(--status-danger)]";
  }
}

export function formatTierLabel(tier: ConfidenceTier): string {
  switch (tier) {
    case "high":
      return "High";
    case "medium":
      return "Medium";
    case "low":
      return "Low";
  }
}

interface ProfilerCardProps {
  features: DocumentFeatures;
  recommendation?: ProfilerRecommendation | null;
}

export function ProfilerCard({ features, recommendation }: ProfilerCardProps) {
  const [expanded, setExpanded] = useState<boolean>(() => Boolean(recommendation));

  useEffect(() => {
    if (recommendation) {
      setExpanded(true);
    }
  }, [recommendation]);
  const p95Tokens = features.paragraph_token_p95 ?? 0;
  const maxCodeTokens = features.max_code_block_tokens ?? 0;
  const lateCodeRatio = features.late_code_ratio ?? 0;
  const tokensExtras: string[] = [];
  if (p95Tokens > 0) {
    tokensExtras.push(`P95 paragraph: ${Math.round(p95Tokens)} tok.`);
  }
  if (features.has_mixed_code_and_prose) {
    tokensExtras.push("Mixed prose & code detected.");
  }

  const codeExtras: string[] = [];
  if (maxCodeTokens > 0) {
    codeExtras.push(`Longest listing: ${maxCodeTokens} tok.`);
  }
  if (lateCodeRatio > 0) {
    codeExtras.push(`Second-half code share: ${formatCodePercentage(lateCodeRatio)}.`);
  }

  const strippedCount = features.header_footer_blocks_stripped ?? 0;
  const headerSamples = features.header_footer_samples ?? [];
  const pagesExtras: string[] = [];
  if (strippedCount > 0) {
    pagesExtras.push(
      `Detected ${strippedCount} repeating header/footer block${strippedCount === 1 ? "" : "s"} for optional cleanup.${
        headerSamples.length > 0 ? ` Samples: "${headerSamples.slice(0, 2).join('", "')}"` : ""
      }`
    );
  }

  const dotLeaderLines = features.dot_leader_line_count ?? 0;
  const dotLeaderRatio = features.dot_leader_char_ratio ?? 0;
  const tablesExtras: string[] = [];
  if (dotLeaderLines > 0) {
    tablesExtras.push(
      `Dot-leader bloat: ${dotLeaderLines} line${dotLeaderLines === 1 ? "" : "s"} (${formatCodePercentage(dotLeaderRatio)} of chars).`
    );
  }
  const figureCount = features.figure_count ?? 0;
  const figureSamples = features.figure_samples ?? [];
  if (figureCount > 0) {
    pagesExtras.push(
      `Extracted ${figureCount} PDF diagram${figureCount === 1 ? "" : "s"} for optional Vision AI indexing.${
        figureSamples.length > 0 ? ` Samples: "${figureSamples.slice(0, 2).join('", "')}"` : ""
      }`
    );
  }

  const stats: Array<{
    label: string;
    value: string;
    align: "left" | "center" | "right";
    numeric?: boolean;
    tooltip?: string;
  }> = [
    {
      label: "Format",
      value: features.detected_format.toUpperCase(),
      align: "left",
      numeric: false,
    },
    {
      label: "Tokens",
      value: features.token_count.toLocaleString(),
      align: "center",
      numeric: true,
      tooltip: tokensExtras.length > 0 ? tokensExtras.join(" ") : undefined,
    },
    {
      label: "Pages",
      value: String(features.page_count),
      align: "right",
      numeric: true,
      tooltip: pagesExtras.length > 0 ? pagesExtras.join(" ") : undefined,
    },
    {
      label: "Headers",
      value: String(features.header_count),
      align: "left",
      numeric: true,
    },
    {
      label: "Code",
      value: formatCodePercentage(features.code_ratio),
      align: "center",
      numeric: true,
      tooltip: codeExtras.length > 0 ? codeExtras.join(" ") : undefined,
    },
    {
      label: "Tables",
      value: `${features.table_line_count} lines`,
      align: "right",
      numeric: true,
      tooltip: tablesExtras.length > 0 ? tablesExtras.join(" ") : undefined,
    },
  ];

  const tier = recommendation ? resolveConfidenceTier(recommendation) : null;
  const confidencePct = recommendation ? Math.round(recommendation.confidence * 100) : 0;
  const calibrationFactors = recommendation?.calibration_factors ?? [];
  const riskWarnings = recommendation?.risk_warnings ?? [];

  const badgeTooltip = recommendation
    ? [
        recommendation.used_fallback
          ? `Suggested using built-in rules (${formatTierLabel(tier!)} confidence, ${confidencePct}%).`
          : `Suggested by AI (${formatTierLabel(tier!)} confidence, ${confidencePct}%).`,
        calibrationFactors.length > 0
          ? `Calibration: ${calibrationFactors.join(" · ")}`
          : "",
      ]
        .filter(Boolean)
        .join(" ")
    : "";

  const heading = recommendation ? "Document structure & profiler" : "Document structure";
  const compactSummary = formatProfilerCompactSummary(features);

  return (
    <div className="space-y-2.5 rounded-2xl bg-[var(--bg-surface)] p-3">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-1.5 text-left text-[13px] font-medium text-[var(--text-secondary)] transition hover:text-[var(--text-primary)]"
        >
          <Bot className="h-4 w-4 shrink-0 text-[var(--side-b)]" />
          <span className="truncate" title={heading}>
            {heading}
          </span>
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </button>
        {recommendation && tier && (
          <Tooltip align="right" position="bottom" className="shrink-0" content={badgeTooltip}>
            <span
              className={`inline-flex shrink-0 cursor-help items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium ${tierBadgeClasses(tier)}`}
            >
              <Sparkles className="h-3 w-3 shrink-0" />
              <span>
                {recommendation.used_fallback ? "Heuristic" : "AI"} · {formatTierLabel(tier)} (
                <span className="font-mono tabular-nums">{confidencePct}%</span>)
              </span>
            </span>
          </Tooltip>
        )}
      </div>

      {!expanded ? (
        <div className="truncate font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
          {compactSummary}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-x-3 gap-y-2.5 border-t border-[var(--border-subtle)] pt-2.5">
            {stats.map((stat) => {
              const tile = (
                <div className={`w-full min-w-0 ${stat.tooltip ? "cursor-help" : ""}`}>
                  <div className="text-[11px] text-[var(--text-muted)]">{stat.label}</div>
                  <div
                    className={`mt-0.5 truncate text-xs font-medium text-[var(--text-primary)] ${
                      stat.numeric ? "font-mono tabular-nums" : ""
                    }`}
                  >
                    {stat.value}
                  </div>
                </div>
              );

              if (!stat.tooltip) {
                return <div key={stat.label}>{tile}</div>;
              }

              return (
                <Tooltip
                  key={stat.label}
                  align={stat.align}
                  position="top"
                  className="w-full"
                  content={stat.tooltip}
                >
                  {tile}
                </Tooltip>
              );
            })}
          </div>

          {recommendation && (
            <div className="space-y-2 border-t border-[var(--border-subtle)] pt-2.5 text-xs leading-relaxed text-[var(--text-secondary)]">
              <div className="text-[12px] font-medium text-[var(--side-b)]">
                Recommended: {recommendation.recommended_config.strategy.replace("_", "-")}
              </div>
              <p>{recommendation.reasoning}</p>

              {riskWarnings.length > 0 && (
                <div className="rounded-xl bg-[var(--status-warning-soft)] p-2.5 text-xs text-[var(--text-primary)]">
                  <div className="mb-1 flex items-center gap-1.5 font-medium text-[var(--status-warning)]">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>Risk &amp; trade-offs</span>
                  </div>
                  <ul className="list-disc space-y-1 pl-4 leading-snug text-[var(--text-secondary)]">
                    {riskWarnings.map((warning) => (
                      <li key={warning}>{warning}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
