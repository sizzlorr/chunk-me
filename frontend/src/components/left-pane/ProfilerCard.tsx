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

interface ProfilerCardProps {
  features: DocumentFeatures;
  recommendation?: ProfilerRecommendation | null;
}

function resolveConfidenceTier(recommendation: ProfilerRecommendation): ConfidenceTier {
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

function tierBadgeClasses(tier: ConfidenceTier): string {
  switch (tier) {
    case "high":
      return "border-emerald-400/35 bg-emerald-500/15 text-emerald-200 hover:border-emerald-400/60";
    case "medium":
      return "border-amber-400/35 bg-amber-500/15 text-amber-200 hover:border-amber-400/60";
    case "low":
      return "border-rose-400/35 bg-rose-500/15 text-rose-200 hover:border-rose-400/60";
  }
}

function formatTierLabel(tier: ConfidenceTier): string {
  switch (tier) {
    case "high":
      return "High";
    case "medium":
      return "Medium";
    case "low":
      return "Low";
  }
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
    tooltip?: string;
  }> = [
    {
      label: "Format",
      value: features.detected_format.toUpperCase(),
      align: "left",
    },
    {
      label: "Tokens",
      value: features.token_count.toLocaleString(),
      align: "center",
      tooltip: tokensExtras.length > 0 ? tokensExtras.join(" ") : undefined,
    },
    {
      label: "Pages",
      value: String(features.page_count),
      align: "right",
      tooltip: pagesExtras.length > 0 ? pagesExtras.join(" ") : undefined,
    },
    {
      label: "Headers",
      value: String(features.header_count),
      align: "left",
    },
    {
      label: "Code",
      value: formatCodePercentage(features.code_ratio),
      align: "center",
      tooltip: codeExtras.length > 0 ? codeExtras.join(" ") : undefined,
    },
    {
      label: "Tables",
      value: `${features.table_line_count} lines`,
      align: "right",
      tooltip: tablesExtras.length > 0 ? tablesExtras.join(" ") : undefined,
    },
  ];

  const heading = recommendation ? "Document Structure & Profiler" : "Document Structure";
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

  const compactSummaryParts = [
    features.detected_format.toUpperCase(),
    `${features.page_count}p`,
    `${formatCompactTokens(features.token_count)} tok`,
    `${features.header_count} hdr`,
    `${features.table_line_count} tbl`,
    ...(figureCount > 0 ? [`${figureCount} fig`] : []),
  ];

  return (
    <div className="space-y-2.5 rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-2.5">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          aria-expanded={expanded}
          className="flex min-w-0 flex-1 items-center gap-1.5 text-left text-sm font-semibold text-indigo-200 transition hover:text-indigo-100"
        >
          <Bot className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate" title={heading}>
            {heading}
          </span>
          <ChevronDown
            className={`h-3.5 w-3.5 shrink-0 text-indigo-400 transition-transform ${
              expanded ? "rotate-180" : ""
            }`}
          />
        </button>
        {recommendation && tier && (
          <Tooltip
            align="right"
            position="bottom"
            className="shrink-0"
            content={badgeTooltip}
          >
            <span
              className={`inline-flex shrink-0 cursor-help items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium transition ${tierBadgeClasses(tier)}`}
            >
              <Sparkles className="h-3 w-3 shrink-0" />
              {recommendation.used_fallback ? "Heuristic" : "AI"} · {formatTierLabel(tier)} (
              {confidencePct}%)
            </span>
          </Tooltip>
        )}
      </div>

      {!expanded ? (
        <div className="truncate font-mono text-[11px] text-slate-400">
          {compactSummaryParts.join(" · ")}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-1.5">
            {stats.map((stat) => {
              const tile = (
                <div
                  className={`w-full min-w-0 rounded-lg border border-slate-800/80 bg-slate-950/60 px-2 py-1 transition-colors hover:border-slate-700 ${
                    stat.tooltip ? "cursor-help" : ""
                  }`}
                >
                  <div className="text-[11px] text-slate-400">{stat.label}</div>
                  <div className="truncate font-mono text-xs font-medium text-slate-200">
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
            <div className="space-y-2 rounded-lg border border-indigo-500/20 bg-slate-950/60 p-2.5 text-sm leading-relaxed text-slate-300">
              <div className="text-xs font-semibold uppercase tracking-wider text-indigo-300">
                Recommended: {recommendation.recommended_config.strategy.replace("_", "-")}
              </div>
              <p>{recommendation.reasoning}</p>

              {riskWarnings.length > 0 && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-950/25 p-2 text-xs text-amber-100/90">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold text-amber-200">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                    <span>Risk &amp; Trade-offs</span>
                  </div>
                  <ul className="list-disc space-y-1 pl-4 leading-snug text-amber-100/85">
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