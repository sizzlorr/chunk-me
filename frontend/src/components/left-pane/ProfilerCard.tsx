import { Bot, Sparkles } from "lucide-react";
import type { DocumentFeatures, ProfilerRecommendation } from "../../api/types";

interface ProfilerCardProps {
  features: DocumentFeatures;
  recommendation?: ProfilerRecommendation | null;
}

export function ProfilerCard({ features, recommendation }: ProfilerCardProps) {
  const stats = [
    { label: "Format", value: features.detected_format.toUpperCase() },
    { label: "Tokens", value: features.token_count.toLocaleString() },
    { label: "Pages", value: String(features.page_count) },
    { label: "Headers", value: `${features.header_count} (${features.header_density_per_1k_tokens}/1k)` },
    { label: "Code", value: `${Math.round(features.code_ratio * 100)}%` },
    { label: "Tables", value: `${features.table_line_count} lines` },
  ];

  return (
    <div className="space-y-3 rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-xs font-semibold text-indigo-200">
          <Bot className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate" title="Document Structure & Profiler">
            Document Structure &amp; Profiler
          </span>
        </div>
        {recommendation && (
          <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 text-[10px] font-medium text-indigo-200">
            <Sparkles className="h-2.5 w-2.5 shrink-0" />
            {recommendation.used_fallback ? "Heuristic" : "AI"} ·{" "}
            {Math.round(recommendation.confidence * 100)}%
          </span>
        )}
      </div>

      <div className="grid grid-cols-3 gap-1.5">
        {stats.map((stat) => (
          <div
            key={stat.label}
            className="rounded-lg border border-slate-800/80 bg-slate-950/60 px-2 py-1.5"
          >
            <div className="text-[10px] text-slate-500">{stat.label}</div>
            <div className="truncate font-mono text-[11px] font-medium text-slate-200">
              {stat.value}
            </div>
          </div>
        ))}
      </div>

      {recommendation && (
        <div className="rounded-lg border border-indigo-500/20 bg-slate-950/60 p-2.5 text-xs leading-relaxed text-slate-300">
          <div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-indigo-300">
            Recommended: {recommendation.recommended_config.strategy.replace("_", "-")}
          </div>
          <p>{recommendation.reasoning}</p>
        </div>
      )}
    </div>
  );
}
