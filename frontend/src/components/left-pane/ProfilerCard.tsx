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
        "Detected document format used to choose the extraction parser (PyMuPDF for PDF, direct text parser for MD/TXT).",
    },
    {
      label: "Tokens",
      value: features.token_count.toLocaleString(),
      align: "center",
      tooltip:
        "Estimated total token count (tiktoken cl100k_base) used to size chunks and avoid context or quota limits.",
    },
    {
      label: "Pages",
      value: String(features.page_count),
      align: "right",
      tooltip:
        "Total page count extracted from PDF page boundaries (1 for Markdown and plain text files).",
    },
    {
      label: "Headers",
      value: `${features.header_count} (${features.header_density_per_1k_tokens}/1k)`,
      align: "left",
      tooltip:
        "Detected ATX Markdown headings (#, ##, ###) and heading density per 1,000 tokens — indicates whether Markdown Header chunking fits.",
    },
    {
      label: "Code",
      value: `${Math.round(features.code_ratio * 100)}%`,
      align: "center",
      tooltip:
        "Percentage of document text inside fenced code blocks — high code ratios benefit from larger or structure-aware chunks.",
    },
    {
      label: "Tables",
      value: `${features.table_line_count} lines`,
      align: "right",
      tooltip:
        "Number of Markdown or PDF table lines detected — helps the Profiler avoid splitting tabular rows mid-record.",
    },
  ];

  return (
    <div className="space-y-3 rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-[13px] font-semibold text-indigo-200">
          <Bot className="h-4 w-4 shrink-0 text-indigo-400" />
          <span className="truncate" title="Document Structure & Profiler">
            Document Structure &amp; Profiler
          </span>
        </div>
        {recommendation && (
          <Tooltip
            align="right"
            position="bottom"
            className="shrink-0"
            content={
              recommendation.used_fallback
                ? `Recommended by deterministic structural heuristics (AI fallback) with ${Math.round(recommendation.confidence * 100)}% confidence based on format, tokens, headers, tables, and code ratio.`
                : `Recommended by the LangGraph Profiler Agent (Gemini structured output) with ${Math.round(recommendation.confidence * 100)}% confidence based on extracted document structure (format, tokens, headers, tables, and code ratio).`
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
              <div className="text-[11px] text-slate-500">{stat.label}</div>
              <div className="truncate font-mono text-xs font-medium text-slate-200">
                {stat.value}
              </div>
            </div>
          </Tooltip>
        ))}
      </div>

      {recommendation && (
        <div className="rounded-lg border border-indigo-500/20 bg-slate-950/60 p-3 text-[13px] leading-relaxed text-slate-300">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-indigo-300">
            Recommended: {recommendation.recommended_config.strategy.replace("_", "-")}
          </div>
          <p>{recommendation.reasoning}</p>
        </div>
      )}
    </div>
  );
}
