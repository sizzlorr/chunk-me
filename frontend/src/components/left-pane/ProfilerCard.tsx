import { AlertTriangle, Bot, Sparkles } from "lucide-react";
import type {
  ConfidenceTier,
  DocumentFeatures,
  ProfilerRecommendation,
} from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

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
  const p95Tokens = features.paragraph_token_p95 ?? 0;
  const maxCodeTokens = features.max_code_block_tokens ?? 0;
  const lateCodePct = Math.round((features.late_code_ratio ?? 0) * 100);
  const tokensTooltipParts = [
    "Approximate length in tokens (roughly 3–4 characters each). Helps pick the right passage size.",
  ];
  if (p95Tokens > 0) {
    tokensTooltipParts.push(`P95 paragraph: ${Math.round(p95Tokens)} tok.`);
  }
  if (features.has_mixed_code_and_prose) {
    tokensTooltipParts.push("Mixed prose & code detected.");
  }

  const codeTooltipParts = [
    "Share of the document that is code. Code-heavy files usually work better with bounded chunks so listings stay intact.",
  ];
  if (maxCodeTokens > 0) {
    codeTooltipParts.push(`Longest listing: ${maxCodeTokens} tok.`);
  }
  if (lateCodePct > 0) {
    codeTooltipParts.push(`Second-half code share: ${lateCodePct}%.`);
  }

  const stats: Array<{
    label: string;
    value: string;
    align: "left" | "center" | "right";
    tooltip: string;
  }> = [
    {
      label: "Format",
      value: features.detected_format.toUpperCase(),
      align: "left",
      tooltip:
        "File type detected automatically so the app can read your document accurately.",
    },
    {
      label: "Tokens",
      value: features.token_count.toLocaleString(),
      align: "center",
      tooltip: tokensTooltipParts.join(" "),
    },
    {
      label: "Pages",
      value: String(features.page_count),
      align: "right",
      tooltip:
        "Number of pages in the file (Markdown and text files count as 1 page).",
    },
    {
      label: "Headers",
      value: String(features.header_count),
      align: "left",
      tooltip: `${features.header_count} section headings found. Lots of headings usually mean splitting by heading works well.`,
    },
    {
      label: "Code",
      value: `${Math.round(features.code_ratio * 100)}%`,
      align: "center",
      tooltip: codeTooltipParts.join(" "),
    },
    {
      label: "Tables",
      value: `${features.table_line_count} lines`,
      align: "right",
      tooltip:
        "Table lines found in the file. Helps avoid cutting a table in half when splitting the document.",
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

  return (
    <div className="space-y-3 rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-sm font-semibold text-indigo-200">
          <Bot className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate" title={heading}>
            {heading}
          </span>
        </div>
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

      <div className="grid grid-cols-3 gap-1.5">
        {stats.map((stat) => (
          <Tooltip
            key={stat.label}
            align={stat.align}
            position="top"
            className="w-full"
            content={stat.tooltip}
          >
            <div className="w-full min-w-0 cursor-help rounded-lg border border-slate-800/80 bg-slate-950/60 px-2.5 py-1.5 transition-colors hover:border-slate-700">
              <div className="text-xs text-slate-400">{stat.label}</div>
              <div className="truncate font-mono text-xs font-medium text-slate-200">
                {stat.value}
              </div>
            </div>
          </Tooltip>
        ))}
      </div>

      {recommendation && (
        <div className="space-y-2 rounded-lg border border-indigo-500/20 bg-slate-950/60 p-3 text-sm leading-relaxed text-slate-300">
          <div className="text-xs font-semibold uppercase tracking-wider text-indigo-300">
            Recommended: {recommendation.recommended_config.strategy.replace("_", "-")}
          </div>
          <p>{recommendation.reasoning}</p>

          {riskWarnings.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-950/25 p-2.5 text-xs text-amber-100/90">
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
    </div>
  );
}