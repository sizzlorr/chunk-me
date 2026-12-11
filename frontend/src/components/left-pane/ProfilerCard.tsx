import { Bot, Sparkles } from "lucide-react";
import type { DocumentFeatures, ProfilerRecommendation } from "../../api/types";
import { Tooltip } from "../ui/Tooltip";

interface ProfilerCardProps {
  features: DocumentFeatures;
  recommendation?: ProfilerRecommendation | null;
}

export function ProfilerCard({ features, recommendation }: ProfilerCardProps) {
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
      tooltip:
        "Approximate length in tokens (roughly 3–4 characters each). Helps pick the right passage size.",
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
      tooltip:
        "Share of the document that is code. Code-heavy files usually work better with larger passages so snippets stay intact.",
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

  return (
    <div className="space-y-3 rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-sm font-semibold text-indigo-200">
          <Bot className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate" title={heading}>
            {heading}
          </span>
        </div>
        {recommendation && (
          <Tooltip
            align="right"
            position="bottom"
            className="shrink-0"
            content={
              recommendation.used_fallback
                ? `Suggested using built-in rules (${Math.round(recommendation.confidence * 100)}% confidence) based on your file's length, headings, tables, and code.`
                : `Suggested by AI (${Math.round(recommendation.confidence * 100)}% confidence) based on your file's length, headings, tables, and code.`
            }
          >
            <span className="inline-flex shrink-0 cursor-help items-center gap-1 whitespace-nowrap rounded-full border border-indigo-400/30 bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-200 transition hover:border-indigo-400/60">
              <Sparkles className="h-3 w-3 shrink-0" />
              {recommendation.used_fallback ? "Heuristic" : "AI"} ·{" "}
              {Math.round(recommendation.confidence * 100)}%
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
        <div className="rounded-lg border border-indigo-500/20 bg-slate-950/60 p-3 text-sm leading-relaxed text-slate-300">
          <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-indigo-300">
            Recommended: {recommendation.recommended_config.strategy.replace("_", "-")}
          </div>
          <p>{recommendation.reasoning}</p>
        </div>
      )}
    </div>
  );
}
