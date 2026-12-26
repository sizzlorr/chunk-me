import { AlertTriangle, Clock, Coins, Cpu, RefreshCw, Zap } from "lucide-react";
import type { ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ArenaSide, CitationCheckResult, SideMetrics } from "../../api/types";
import { formatDurationMs } from "../../utils/format";
import {
  SafeMarkdownImage,
  SafeMarkdownLink,
  safeMarkdownUrlTransform,
} from "../../utils/safeMarkdown";
import { CopyButton } from "../ui/CopyButton";
import { Tooltip } from "../ui/Tooltip";
import { ProviderIcon } from "./ModelSelect";

interface StreamColumnProps {
  side: ArenaSide;
  title: string;
  modelId?: string;
  provider?: "gemini" | "openrouter";
  subtitle: string;
  retrievalTooltip?: string;
  content: string;
  metrics: SideMetrics;
  rerankCostUsd?: number;
  rerankInputTokens?: number;
  rerankOutputTokens?: number;
  sharedRetrieval?: boolean;
  citationCheck?: CitationCheckResult | null;
  maxCitationIndex?: number;
  streaming: boolean;
  retrying?: boolean;
  retryDisabled?: boolean;
  retryModelLabel?: string | null;
  onRetry?: () => void;
  onCitationClick: (citationNumber: number) => void;
}

function formatCost(cost: number): string {
  if (cost === 0) {
    return "$0.0000";
  }
  if (cost < 0.0001) {
    return `$${cost.toFixed(6)}`;
  }
  return `$${cost.toFixed(4)}`;
}

function formatProviderError(
  rawError: string,
  modelName: string,
  retryModelLabel?: string | null
): { summary: string; hint: string; raw: string } {
  const lower = rawError.toLowerCase();

  if (
    lower.includes("503") ||
    lower.includes("unavailable") ||
    lower.includes("high demand") ||
    lower.includes("overloaded")
  ) {
    return {
      summary: `${modelName} is temporarily overloaded (HTTP 503).`,
      hint: "This is a temporary provider capacity spike — retry shortly or switch to another model.",
      raw: rawError,
    };
  }

  if (
    lower.includes("429") ||
    lower.includes("resource_exhausted") ||
    lower.includes("rate limit") ||
    lower.includes("quota")
  ) {
    return {
      summary: `Rate limit or quota reached for ${modelName} (HTTP 429).`,
      hint: "Wait a moment before retrying or choose a different model.",
      raw: rawError,
    };
  }

  if (
    lower.includes("404") ||
    lower.includes("not_found") ||
    lower.includes("no longer available")
  ) {
    return {
      summary: `${modelName} is unavailable or deprecated by the provider (HTTP 404).`,
      hint: retryModelLabel
        ? `Click Switch & Retry to relaunch with ${retryModelLabel}, or select another model above.`
        : "Select another model from the dropdown.",
      raw: rawError,
    };
  }

  if (
    lower.includes("401") ||
    lower.includes("403") ||
    lower.includes("unauthenticated") ||
    lower.includes("permission_denied") ||
    lower.includes("provider returned error")
  ) {
    const code = lower.includes("401") || lower.includes("unauthenticated") ? "401" : "403";
    return {
      summary: `Provider rejected the request for ${modelName} (HTTP ${code}).`,
      hint: "Verify your API key/credits or try another model.",
      raw: rawError,
    };
  }

  if (lower.includes("timeout") || lower.includes("timed out") || lower.includes("deadline")) {
    return {
      summary: `${modelName} timed out before completing the response.`,
      hint: "Click Retry or switch to a faster model.",
      raw: rawError,
    };
  }

  if (
    lower.includes("connection") ||
    lower.includes("network") ||
    lower.includes("failed to fetch")
  ) {
    return {
      summary: `Network error while streaming from ${modelName}.`,
      hint: "Check connectivity and click Retry.",
      raw: rawError,
    };
  }

  if (
    lower.includes("max_tokens") ||
    lower.includes("output token limit") ||
    lower.includes("hidden reasoning")
  ) {
    return {
      summary: `${modelName} hit the output token limit before producing visible text.`,
      hint: "Hidden reasoning tokens consumed the token budget. Click Retry, increase Max Tokens, or switch to another model.",
      raw: rawError,
    };
  }

  const withoutPrefix = rawError
    .replace(/^(?:Gemini|OpenRouter) streaming failed:\s*/i, "")
    .trim();
  const embeddedMsgMatch = withoutPrefix.match(/['"]message['"]\s*:\s*['"]([^'"]+)['"]/i);
  const extracted = (embeddedMsgMatch?.[1] ?? withoutPrefix).trim();
  const capped = extracted.length > 160 ? `${extracted.slice(0, 157)}...` : extracted;

  return {
    summary: capped || `${modelName} failed to generate a response.`,
    hint: "Click Retry or switch to another model.",
    raw: rawError,
  };
}

function linkifyCitations(markdown: string): string {
  // Convert inline [1] and [2, 5] markers outside code spans/blocks into individual citation links.
  const segments = markdown.split(/(```[\s\S]*?```|`[^`\n]+`)/g);
  return segments
    .map((segment, index) => {
      if (index % 2 === 1) {
        return segment;
      }
      return segment
        .replace(
          /(?<!!)\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\(|:)/g,
          (_match, group: string) =>
            group
              .split(/\s*[,;]\s*/)
              .map((num) => `[[${num.trim()}]](#cite-${num.trim()})`)
              .join(" ")
        )
        .replace(/(\(#cite-\d{1,3}\))[ \t]+([.,;:!?])/g, "$1$2");
    })
    .join("");
}

export function StreamColumn({
  side,
  title,
  modelId,
  provider,
  subtitle,
  retrievalTooltip,
  content,
  metrics,
  rerankCostUsd,
  rerankInputTokens,
  rerankOutputTokens,
  sharedRetrieval = false,
  citationCheck = null,
  maxCitationIndex,
  streaming,
  retrying = false,
  retryDisabled = false,
  retryModelLabel = null,
  onRetry,
  onCitationClick,
}: StreamColumnProps) {
  const dotCls = side === "a" ? "bg-[var(--side-a)]" : "bg-[var(--side-b)]";
  const badgeStyle =
    side === "a"
      ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
      : "bg-[var(--side-b-soft)] text-[var(--side-b)]";

  const preparedMarkdown = linkifyCitations(content);
  const isTruncated = Boolean(
    metrics.finish_reason && /max_tokens|length/i.test(metrics.finish_reason)
  );
  const isCompletedEmpty = Boolean(
    !streaming && !retrying && !content.trim() && !metrics.error && metrics.total_ms > 0
  );
  const effectiveError =
    metrics.error ??
    (isCompletedEmpty
      ? isTruncated
        ? `Model reached its output token limit (${metrics.output_tokens || "max_tokens"} tok) before producing visible text (often caused by hidden reasoning tokens).`
        : "Model completed without returning any visible text."
      : null);
  const canRetry = Boolean(effectiveError && onRetry);
  const formattedError = effectiveError
    ? formatProviderError(effectiveError, title, retryModelLabel)
    : null;
  const hasEmptyFailure = Boolean(effectiveError && !content.trim());
  const canCopyAnswer = Boolean(content.trim() && !streaming && !retrying);

  return (
    <div className="flex min-w-0 flex-col rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3.5 py-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span
              className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 font-sans text-[11px] font-semibold ${badgeStyle}`}
            >
              <span aria-hidden="true" className={`h-2 w-2 rounded-full ${dotCls}`} />
              <span>Side {side.toUpperCase()}</span>
            </span>
            <Tooltip
              align="left"
              position="bottom"
              className="min-w-0"
              content={modelId ? `Model ID: ${modelId}` : title}
            >
              <span className="inline-flex min-w-0 max-w-full cursor-help items-center gap-1.5">
                {provider && <ProviderIcon provider={provider} />}
                <span className="truncate text-sm font-semibold text-[var(--text-primary)]">
                  {title}
                </span>
              </span>
            </Tooltip>
          </div>
          <Tooltip
            align="left"
            position="bottom"
            className="mt-0.5 max-w-full"
            content={
              retrievalTooltip ??
              "The setup used and how many document passages were shared with this model."
            }
          >
            <span className="cursor-help truncate font-sans text-xs text-[var(--text-muted)] transition-colors hover:text-[var(--text-secondary)]">
              {subtitle}
            </span>
          </Tooltip>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          {(streaming || retrying) && !metrics.error && metrics.total_ms === 0 && (
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--accent-primary)]">
              <span className="h-1.5 w-1.5 animate-ping rounded-full bg-[var(--accent-primary)]" />
              {retrying ? "Retrying" : "Streaming"}
            </span>
          )}

          {canCopyAnswer && (
            <CopyButton
              text={content}
              label={`Copy Side ${side.toUpperCase()} answer`}
              tooltipPosition="bottom"
            />
          )}

          {canRetry && (
            <Tooltip
              align="right"
              position="bottom"
              focusable={false}
              content={
                retryModelLabel
                  ? `Relaunch this side using ${retryModelLabel}`
                  : "Retry this side"
              }
            >
              <button
                type="button"
                onClick={(event) => {
                  event.stopPropagation();
                  onRetry?.();
                }}
                disabled={retryDisabled || retrying}
                aria-label={`Retry Side ${side.toUpperCase()}`}
                className="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-[var(--status-danger-soft)] px-2.5 py-1 text-xs font-medium text-[var(--status-danger)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${retrying ? "animate-spin" : ""}`} />
                <span>
                  {retrying ? "Retrying" : retryModelLabel ? "Switch & Retry" : "Retry"}
                </span>
              </button>
            </Tooltip>
          )}
        </div>
      </div>

      <div className="min-h-[92px] flex-1 px-4 py-3.5">
        {content ? (
          <div className="chunkme-prose">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              skipHtml
              urlTransform={safeMarkdownUrlTransform}
              components={{
                img: SafeMarkdownImage,
                a({ href, children }: { href?: string; children?: ReactNode }) {
                  if (href && href.startsWith("#cite-")) {
                    const num = Number(href.slice(6));
                    const isInvalid =
                      (citationCheck?.invalid_indices.includes(num) ?? false) ||
                      (maxCitationIndex !== undefined && (num < 1 || num > maxCitationIndex));
                    const isVerified =
                      !isInvalid &&
                      citationCheck !== null &&
                      citationCheck !== undefined &&
                      citationCheck.valid_indices.includes(num);
                    const chipStateCls = isInvalid
                      ? "chunkme-cite-chip-invalid"
                      : isVerified
                        ? "chunkme-cite-chip-verified"
                        : "";
                    const pillTitle = isInvalid
                      ? `Citation [${num}] doesn't match any source passage`
                      : isVerified
                        ? `Verified source [${num}] — click to read passage`
                        : `Click to read source passage [${num}]`;

                    return (
                      <button
                        type="button"
                        onClick={() => onCitationClick(num)}
                        className={`chunkme-cite-chip cursor-pointer font-mono tabular-nums ${chipStateCls}`}
                        title={pillTitle}
                      >
                        {children}
                      </button>
                    );
                  }
                  return <SafeMarkdownLink href={href}>{children}</SafeMarkdownLink>;
                },
              }}
            >
              {preparedMarkdown}
            </ReactMarkdown>
          </div>
        ) : effectiveError ? null : streaming || retrying ? (
          <span className="text-sm text-[var(--text-muted)]">
            {retrying ? "Relaunching request..." : "Waiting for first token..."}
          </span>
        ) : (
          <span className="text-sm text-[var(--text-muted)]">No response yet.</span>
        )}

        {formattedError && (
          <div className="mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-2.5 text-sm text-[var(--status-danger)]">
            <div className="flex min-w-0 items-start gap-2">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="min-w-0 flex-1 space-y-1">
                <p className="text-sm font-medium">{formattedError.summary}</p>
                <p className="text-xs leading-snug text-[var(--text-secondary)]">
                  {formattedError.hint}
                </p>
                <details className="pt-1">
                  <summary className="cursor-pointer select-none text-xs font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)]">
                    Technical details
                  </summary>
                  <pre className="mt-1.5 overflow-x-auto whitespace-pre-wrap break-words rounded-lg border border-[var(--border-subtle)] bg-[var(--code-bg)] p-2 font-mono text-xs text-[var(--text-secondary)]">
                    {formattedError.raw}
                  </pre>
                </details>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="flex items-center gap-3.5 overflow-x-auto whitespace-nowrap border-t border-[var(--border-subtle)] px-3.5 py-2 font-mono text-[11px] tabular-nums text-[var(--text-muted)]">
        {hasEmptyFailure ? (
          <>
            <span className="inline-flex shrink-0 items-center rounded-full bg-[var(--status-danger-soft)] px-2 py-0.5 font-sans text-[11px] font-medium text-[var(--status-danger)]">
              Failed
            </span>
            {metrics.total_ms > 0 && (
              <span className="inline-flex shrink-0 items-center gap-1">
                <Clock className="h-3 w-3" />
                {formatDurationMs(metrics.total_ms)}
              </span>
            )}
            {metrics.input_tokens + metrics.output_tokens > 0 && (
              <span className="inline-flex shrink-0 items-center gap-1">
                <Cpu className="h-3 w-3" />
                {`${metrics.input_tokens}→${metrics.output_tokens} tok`}
              </span>
            )}
            {isTruncated && (
              <span className="inline-flex shrink-0 items-center rounded-full bg-[var(--status-warning-soft)] px-2 py-0.5 font-sans text-[11px] font-medium text-[var(--status-warning)]">
                Truncated
              </span>
            )}
          </>
        ) : (
          <>
            <Tooltip
              align="left"
              position="top"
              content="Time to first word — how quickly the answer starts appearing. Lower feels faster."
            >
              <span className="inline-flex shrink-0 cursor-help items-center gap-1 transition-colors hover:text-[var(--text-primary)]">
                <Zap className="h-3 w-3" />
                TTFT {metrics.ttft_ms !== null ? formatDurationMs(metrics.ttft_ms) : "—"}
              </span>
            </Tooltip>

            <span className="inline-flex shrink-0 items-center gap-1">
              <Clock className="h-3 w-3" />
              {metrics.total_ms > 0 ? formatDurationMs(metrics.total_ms) : "—"}
            </span>

            <Tooltip
              align="center"
              position="top"
              content="Text sent to the AI (your question + passages) → text written in the reply, measured in tokens."
            >
              <span className="inline-flex shrink-0 cursor-help items-center gap-1 transition-colors hover:text-[var(--text-primary)]">
                <Cpu className="h-3 w-3" />
                {metrics.input_tokens + metrics.output_tokens > 0
                  ? `${metrics.input_tokens}→${metrics.output_tokens} tok`
                  : "—"}
              </span>
            </Tooltip>

            <Tooltip
              align="right"
              position="top"
              content={(() => {
                const safeRerankCost = rerankCostUsd ?? 0;
                const totalCostUsd = metrics.cost_usd + safeRerankCost;
                const rerankTokLabel =
                  (rerankInputTokens ?? 0) + (rerankOutputTokens ?? 0) > 0
                    ? ` (${rerankInputTokens ?? 0}→${rerankOutputTokens ?? 0} tok)`
                    : "";
                return safeRerankCost > 0
                  ? `Total pipeline cost: ${formatCost(totalCostUsd)} — Answer ${formatCost(metrics.cost_usd)} + LLM Rerank ${formatCost(safeRerankCost)}${rerankTokLabel}${sharedRetrieval ? " (shared retrieval)" : ""}.`
                  : "Estimated cost for generating this answer.";
              })()}
            >
              <span className="inline-flex shrink-0 cursor-help items-center gap-1 transition-colors hover:text-[var(--text-primary)]">
                <Coins className="h-3 w-3" />
                {formatCost(metrics.cost_usd + (rerankCostUsd ?? 0))}
              </span>
            </Tooltip>

            {isTruncated && (
              <Tooltip
                align="right"
                position="top"
                content="Answer hit the max output token limit and was cut off early."
              >
                <span className="inline-flex shrink-0 cursor-help items-center rounded-full bg-[var(--status-warning-soft)] px-2 py-0.5 font-sans text-[11px] font-medium text-[var(--status-warning)]">
                  Truncated
                </span>
              </Tooltip>
            )}
          </>
        )}
      </div>
    </div>
  );
}
