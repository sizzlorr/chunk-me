import { AlertCircle, Globe, Lock, RefreshCw, Upload } from "lucide-react";
import type { BenchmarkReportSummary } from "../../api/types";

interface SavedReportsDirectoryProps {
  reports: BenchmarkReportSummary[];
  isAdmin: boolean;
  loadError?: string | null;
  canPublish?: boolean;
  onSelectReport: (target: string) => void;
  onPublishClick?: () => void;
  onRetry?: () => void;
}

export function SavedReportsDirectory({
  reports,
  isAdmin,
  loadError = null,
  canPublish = false,
  onSelectReport,
  onPublishClick,
  onRetry,
}: SavedReportsDirectoryProps) {
  if (!isAdmin && reports.length === 0) {
    return null;
  }

  return (
    <section className="rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-4 [box-shadow:var(--shadow-pane)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">
            Saved benchmark reports ({reports.length})
          </h2>
          <p className="text-[11px] text-[var(--text-muted)]">
            Persisted self-contained reports stored in PostgreSQL
          </p>
        </div>

        {isAdmin && onPublishClick && (
          <button
            type="button"
            disabled={!canPublish}
            onClick={onPublishClick}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--status-success-soft)] px-3 py-1.5 text-xs font-medium text-[var(--status-success)] transition hover:opacity-85 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Upload className="h-3.5 w-3.5" />
            <span>Publish Report</span>
          </button>
        )}
      </div>

      {isAdmin && loadError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-4 py-3 text-xs text-[var(--status-danger)]"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>Could not load saved reports: {loadError}</span>
          </div>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-pane)] px-2.5 py-1 text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Retry</span>
            </button>
          )}
        </div>
      ) : reports.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-8 text-center">
          <p className="text-xs text-[var(--text-muted)]">
            No benchmark reports are persisted in PostgreSQL yet.
          </p>
          {onPublishClick && (
            <button
              type="button"
              disabled={!canPublish}
              onClick={onPublishClick}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Globe className="h-3.5 w-3.5" />
              <span>Publish Current Results</span>
            </button>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
          {reports.map((item) => {
            const target = item.slug ?? item.id;
            const failA = item.failure_taxonomy.side_a.total_failures;
            const failB = item.failure_taxonomy.side_b.total_failures;
            const missToneClass =
              (failA === 0 && failB === 0) || failB < failA
                ? "text-[var(--status-success)]"
                : failB === failA
                  ? "text-[var(--status-warning)]"
                  : "text-[var(--status-danger)]";
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectReport(target)}
                className="flex cursor-pointer flex-col justify-between rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-3.5 text-left transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)]"
              >
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <span className="line-clamp-2 text-sm font-semibold text-[var(--text-primary)]">
                      {item.title}
                    </span>
                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                        item.is_public
                          ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                          : "bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)]"
                      }`}
                    >
                      {item.is_public ? (
                        <Globe className="h-2.5 w-2.5" />
                      ) : (
                        <Lock className="h-2.5 w-2.5" />
                      )}
                      <span>{item.is_public ? "Public" : "Private"}</span>
                    </span>
                  </div>
                  <p className="truncate font-mono text-[11px] text-[var(--text-muted)]">
                    {item.document_filename}
                  </p>
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border-subtle)] pt-2 font-mono text-[11px] text-[var(--text-muted)]">
                  <span>
                    {item.run_count} runs · ${item.total_cost_usd.toFixed(4)}
                  </span>
                  <span
                    className={missToneClass}
                    title={`RAG quality misses across ${item.run_count} A/B runs (${item.run_count * 2} side evals): Side A ${failA} vs Side B ${failB}`}
                  >
                    {failA === 0 && failB === 0 ? "0 misses" : `A ${failA} → B ${failB} misses`}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
