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
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/50 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Saved Benchmark Reports ({reports.length})
          </h2>
          <p className="text-[11px] text-slate-400">
            Persisted self-contained reports stored in PostgreSQL
          </p>
        </div>

        {isAdmin && onPublishClick && (
          <button
            type="button"
            disabled={!canPublish}
            onClick={onPublishClick}
            className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-500/25 disabled:opacity-45"
          >
            <Upload className="h-3.5 w-3.5" />
            <span>Publish Report</span>
          </button>
        )}
      </div>

      {isAdmin && loadError ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/35 px-4 py-3 text-xs text-rose-200"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>Could not load saved reports: {loadError}</span>
          </div>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/40 bg-rose-900/40 px-2.5 py-1 text-xs font-medium text-rose-100 hover:bg-rose-900/60"
            >
              <RefreshCw className="h-3 w-3" />
              <span>Retry</span>
            </button>
          )}
        </div>
      ) : reports.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-slate-700/90 bg-slate-950/50 px-4 py-8 text-center">
          <p className="text-xs text-slate-400">
            No benchmark reports are persisted in PostgreSQL yet.
          </p>
          {onPublishClick && (
            <button
              type="button"
              disabled={!canPublish}
              onClick={onPublishClick}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-45"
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
                ? "text-emerald-300"
                : failB === failA
                  ? "text-amber-300"
                  : "text-rose-300";
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectReport(target)}
                className="flex flex-col justify-between rounded-xl border border-slate-800/90 bg-slate-950/65 p-3.5 text-left transition hover:border-cyan-500/45 hover:bg-slate-900/80"
              >
                <div className="space-y-1.5">
                  <div className="flex items-start justify-between gap-2">
                    <span className="line-clamp-2 text-sm font-semibold text-slate-100">
                      {item.title}
                    </span>
                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${
                        item.is_public
                          ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                          : "border-slate-700 bg-slate-900 text-slate-300"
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
                  <p className="truncate font-mono text-[11px] text-slate-400">
                    {item.document_filename}
                  </p>
                </div>
                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2 font-mono text-[11px] text-slate-400">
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
