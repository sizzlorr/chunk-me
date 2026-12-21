import {
  ArrowLeft,
  BarChart3,
  Check,
  Download,
  FolderOpen,
  Globe,
  Link2,
  Loader2,
  Lock,
  Pencil,
  RotateCcw,
  Trash2,
  Upload,
} from "lucide-react";
import { useState } from "react";
import type { BenchmarkReportDetail } from "../../api/types";
import { copyText } from "../ui/CopyButton";
import type { ParsedResultsDataset } from "./parseResultsJson";

interface ReportHeaderActionsProps {
  reportIdOrSlug: string | null;
  reportDetail: BenchmarkReportDetail | null;
  dataset: ParsedResultsDataset | null;
  isAdmin: boolean;
  canManageReport: boolean;
  isCustomDataset: boolean;
  editingReport: boolean;
  publishingExisting: boolean;
  canExportCsv: boolean;
  onOpenWorkbench: () => void;
  onNavigate: (to: string) => void;
  onQuickPublish: () => void;
  onToggleEdit: () => void;
  onOpenDeleteConfirm: () => void;
  onOpenPublishModal: () => void;
  onTriggerUpload: () => void;
  onResetDefault: () => void;
  onExportCsv: () => void;
}

export function ReportHeaderActions({
  reportIdOrSlug,
  reportDetail,
  dataset,
  isAdmin,
  canManageReport,
  isCustomDataset,
  editingReport,
  publishingExisting,
  canExportCsv,
  onOpenWorkbench,
  onNavigate,
  onQuickPublish,
  onToggleEdit,
  onOpenDeleteConfirm,
  onOpenPublishModal,
  onTriggerUpload,
  onResetDefault,
  onExportCsv,
}: ReportHeaderActionsProps) {
  const [copiedLink, setCopiedLink] = useState(false);

  async function handleCopyShareLink() {
    const ok = await copyText(window.location.href);
    if (ok) {
      setCopiedLink(true);
      window.setTimeout(() => setCopiedLink(false), 1500);
    }
  }

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onOpenWorkbench}
            className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-cyan-500/45 hover:text-cyan-200"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>Workbench</span>
          </button>

          {reportIdOrSlug !== null && (
            <button
              type="button"
              onClick={() => onNavigate("/results")}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-indigo-500/45 hover:text-indigo-200"
            >
              <FolderOpen className="h-3.5 w-3.5" />
              <span>All Results</span>
            </button>
          )}

          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-indigo-500/35 bg-indigo-500/15 text-indigo-300">
              <BarChart3 className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-sm font-bold tracking-tight text-slate-100 sm:text-base">
                  {reportDetail
                    ? reportDetail.title
                    : reportIdOrSlug !== null
                      ? "Benchmark Report"
                      : "ChunkMe Experiment Results"}
                </h1>
                {reportDetail && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                      reportDetail.is_public
                        ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                        : "border-slate-700 bg-slate-900 text-slate-300"
                    }`}
                  >
                    {reportDetail.is_public ? (
                      <Globe className="h-2.5 w-2.5" />
                    ) : (
                      <Lock className="h-2.5 w-2.5" />
                    )}
                    <span>{reportDetail.is_public ? "Public" : "Private"}</span>
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-400">
                {reportDetail ? (
                  <>
                    Doc:{" "}
                    <span className="font-mono text-slate-300">
                      {reportDetail.document_filename}
                    </span>
                  </>
                ) : reportIdOrSlug !== null ? (
                  <>
                    Report:{" "}
                    <span className="font-mono text-slate-300">{reportIdOrSlug}</span>
                  </>
                ) : (
                  <>
                    Source:{" "}
                    <span className="font-mono text-slate-300">
                      {dataset?.sourceLabel ?? "data-tests/results.json"}
                    </span>
                  </>
                )}
                {dataset?.modelsUsed.length ? (
                  <>
                    {" · Model: "}
                    <span className="font-mono text-cyan-300">
                      {dataset.modelsUsed.join(", ")}
                    </span>
                  </>
                ) : null}
                {dataset?.judgeModels.length ? (
                  <>
                    {" · Judge: "}
                    <span className="font-mono text-indigo-300">
                      {dataset.judgeModels.join(", ")}
                    </span>
                  </>
                ) : null}
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {reportDetail && (
            <button
              type="button"
              onClick={() => void handleCopyShareLink()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 transition hover:border-cyan-500/45 hover:text-cyan-200"
            >
              {copiedLink ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" />
                  <span className="text-emerald-300">Copied Link</span>
                </>
              ) : (
                <>
                  <Link2 className="h-3.5 w-3.5 text-cyan-400" />
                  <span>Copy Link</span>
                </>
              )}
            </button>
          )}
          {canManageReport && (
            <>
              {isAdmin && reportDetail && !reportDetail.is_public && (
                <button
                  type="button"
                  disabled={publishingExisting}
                  onClick={onQuickPublish}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 font-semibold text-emerald-200 transition hover:bg-emerald-500/25 disabled:opacity-45"
                >
                  {publishingExisting ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Globe className="h-3.5 w-3.5" />
                  )}
                  <span>{publishingExisting ? "Publishing..." : "Publish"}</span>
                </button>
              )}
              <button
                type="button"
                onClick={onToggleEdit}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 transition hover:border-indigo-500/50 hover:text-indigo-200"
              >
                <Pencil className="h-3.5 w-3.5 text-indigo-400" />
                <span>{editingReport ? "Close Editor" : "Edit Report"}</span>
              </button>
              <button
                type="button"
                onClick={onOpenDeleteConfirm}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/35 bg-rose-500/10 px-3 py-1.5 font-medium text-rose-200 transition hover:bg-rose-500/20"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Delete</span>
              </button>
            </>
          )}
          {!reportIdOrSlug && (
            <>
              {isAdmin && dataset && (
                <button
                  type="button"
                  onClick={onOpenPublishModal}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-3 py-1.5 font-semibold text-emerald-200 transition hover:bg-emerald-500/25"
                >
                  <Globe className="h-3.5 w-3.5" />
                  <span>Publish Report</span>
                </button>
              )}
              <button
                type="button"
                onClick={onTriggerUpload}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 transition hover:border-indigo-500/50 hover:text-indigo-200"
              >
                <Upload className="h-3.5 w-3.5 text-indigo-400" />
                <span>Load JSON</span>
              </button>
              {isCustomDataset && (
                <button
                  type="button"
                  onClick={onResetDefault}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 transition hover:border-slate-700 hover:text-white"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  <span>Reset Default</span>
                </button>
              )}
            </>
          )}
          <button
            type="button"
            disabled={!canExportCsv}
            onClick={onExportCsv}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-45"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Export CSV</span>
          </button>
        </div>
      </div>
    </header>
  );
}
