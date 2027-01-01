import {
  ArrowLeft,
  BarChart3,
  Check,
  CloudUpload,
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
  onOpenPublishToProd?: () => void;
  prodPublishTargetUrl?: string | null;
  onToggleEdit: () => void;
  onOpenDeleteConfirm: () => void;
  onOpenPublishModal: () => void;
  onTriggerUpload: () => void;
  onResetDefault: () => void;
  onExportCsv: () => void;
}

const GHOST_BTN_CLS =
  "inline-flex shrink-0 cursor-pointer items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]";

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
  onOpenPublishToProd,
  prodPublishTargetUrl = null,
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
    <header className="sticky top-0 z-30 border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)]/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <div className="inline-flex items-center gap-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-0.5">
            <button type="button" onClick={onOpenWorkbench} className={GHOST_BTN_CLS}>
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>Workbench</span>
            </button>

            {reportIdOrSlug !== null && (
              <button
                type="button"
                onClick={() => onNavigate("/results")}
                className={GHOST_BTN_CLS}
              >
                <FolderOpen className="h-3.5 w-3.5" />
                <span>All Results</span>
              </button>
            )}
          </div>

          <div className="flex min-w-0 items-start gap-2.5 sm:items-center">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[var(--side-b-soft)] text-[var(--side-b)]">
              <BarChart3 className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-sm font-semibold tracking-tight text-[var(--text-primary)] sm:text-[15px]">
                  {reportDetail
                    ? reportDetail.title
                    : reportIdOrSlug !== null
                      ? "Benchmark Report"
                      : "ChunkMe Experiment Results"}
                </h1>
                {reportDetail && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      reportDetail.is_public
                        ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                        : "bg-[var(--bg-surface-elevated)] text-[var(--text-secondary)]"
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
              <p className="text-[11px] text-[var(--text-muted)] [overflow-wrap:anywhere]">
                {reportDetail ? (
                  <>
                    Doc:{" "}
                    <span className="font-mono text-[var(--text-secondary)]">
                      {reportDetail.document_filename}
                    </span>
                  </>
                ) : reportIdOrSlug !== null ? (
                  <>
                    Report:{" "}
                    <span className="font-mono text-[var(--text-secondary)]">
                      {reportIdOrSlug}
                    </span>
                  </>
                ) : (
                  <>
                    Source:{" "}
                    <span className="font-mono text-[var(--text-secondary)]">
                      {dataset?.sourceLabel ?? "data-tests/results.json"}
                    </span>
                  </>
                )}
                {dataset?.modelsUsed.length ? (
                  <>
                    {" · Model: "}
                    <span className="font-mono text-[var(--side-a)]">
                      {dataset.modelsUsed.join(", ")}
                    </span>
                  </>
                ) : null}
                {dataset?.judgeModels.length ? (
                  <>
                    {" · Judge: "}
                    <span className="font-mono text-[var(--side-b)]">
                      {dataset.judgeModels.join(", ")}
                    </span>
                  </>
                ) : null}
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <div className="inline-flex flex-wrap items-center gap-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-0.5 empty:hidden">
            {reportDetail && (
              <button
                type="button"
                onClick={() => void handleCopyShareLink()}
                className={GHOST_BTN_CLS}
              >
                {copiedLink ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-[var(--status-success)]" />
                    <span className="text-[var(--status-success)]">Copied Link</span>
                  </>
                ) : (
                  <>
                    <Link2 className="h-3.5 w-3.5 text-[var(--side-a)]" />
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
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--status-success-soft)] px-2.5 py-1.5 text-xs font-medium text-[var(--status-success)] transition hover:opacity-85 disabled:opacity-45"
                  >
                    {publishingExisting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Globe className="h-3.5 w-3.5" />
                    )}
                    <span>{publishingExisting ? "Publishing..." : "Publish"}</span>
                  </button>
                )}
                {isAdmin && reportDetail && prodPublishTargetUrl && onOpenPublishToProd && (
                  <button
                    type="button"
                    title={`Local dev only → ${prodPublishTargetUrl}`}
                    onClick={onOpenPublishToProd}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--side-a-soft)] px-2.5 py-1.5 text-xs font-medium text-[var(--side-a)] transition hover:opacity-85"
                  >
                    <CloudUpload className="h-3.5 w-3.5" />
                    <span>Publish to Prod</span>
                  </button>
                )}
                <button type="button" onClick={onToggleEdit} className={GHOST_BTN_CLS}>
                  <Pencil className="h-3.5 w-3.5 text-[var(--side-b)]" />
                  <span>{editingReport ? "Close Editor" : "Edit Report"}</span>
                </button>
                <button
                  type="button"
                  onClick={onOpenDeleteConfirm}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full px-2.5 py-1.5 text-xs font-medium text-[var(--status-danger)] transition hover:bg-[var(--status-danger-soft)]"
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
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--status-success-soft)] px-2.5 py-1.5 text-xs font-medium text-[var(--status-success)] transition hover:opacity-85"
                  >
                    <Globe className="h-3.5 w-3.5" />
                    <span>Publish Report</span>
                  </button>
                )}
                <button type="button" onClick={onTriggerUpload} className={GHOST_BTN_CLS}>
                  <Upload className="h-3.5 w-3.5 text-[var(--side-b)]" />
                  <span>Load JSON</span>
                </button>
                {isCustomDataset && (
                  <button type="button" onClick={onResetDefault} className={GHOST_BTN_CLS}>
                    <RotateCcw className="h-3.5 w-3.5" />
                    <span>Reset Default</span>
                  </button>
                )}
              </>
            )}
          </div>

          <button
            type="button"
            disabled={!canExportCsv}
            onClick={onExportCsv}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Export CSV</span>
          </button>
        </div>
      </div>
    </header>
  );
}
