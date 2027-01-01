import { Loader2, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { apiClient } from "../../api/client";
import type { ArenaMode, BenchmarkReportDetail, SessionRole } from "../../api/types";
import type { BatchQueueItem } from "./BatchRunnerPanel";

interface SaveBenchmarkReportModalProps {
  open: boolean;
  documentId: string;
  documentFilename: string;
  mode: ArenaMode;
  sideALabel: string;
  sideBLabel: string;
  modelA: string;
  modelB: string;
  judgeModel: string;
  runEval: boolean;
  authRole: SessionRole;
  completedItems: BatchQueueItem[];
  onClose: () => void;
  onOpenResultReport?: (idOrSlug: string) => void;
}

export function SaveBenchmarkReportModal({
  open,
  documentId,
  documentFilename,
  mode,
  sideALabel,
  sideBLabel,
  modelA,
  modelB,
  judgeModel,
  runEval,
  authRole,
  completedItems,
  onClose,
  onOpenResultReport,
}: SaveBenchmarkReportModalProps) {
  const [title, setTitle] = useState("");
  const [slug, setSlug] = useState("");
  const [conclusions, setConclusions] = useState("");
  const [isPublic, setIsPublic] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedReport, setSavedReport] = useState<BenchmarkReportDetail | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    setTitle(`${documentFilename} — ${sideALabel} vs ${sideBLabel}`.slice(0, 200));
    setSlug("");
    setConclusions("");
    setIsPublic(false);
    setError(null);
    setSavedReport(null);
  }, [open, documentId, documentFilename, sideALabel, sideBLabel]);

  useEffect(() => {
    if (!open) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !submitting) {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose, open, submitting]);

  if (!open) {
    return null;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (completedItems.length === 0) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const created = await apiClient.createResult({
        title: title.trim().slice(0, 200),
        slug: slug.trim() || null,
        document_filename: documentFilename,
        is_public: authRole === "admin" ? isPublic : false,
        conclusions_md: conclusions,
        side_a_label: sideALabel,
        side_b_label: sideBLabel,
        arena_run_ids: completedItems.map((item) => item.run!.id),
        run_tags: completedItems.map((item) => ({
          run_id: item.run!.id,
          expect_abstention: Boolean(item.expectAbstention),
          expected_facts: item.expectedFacts,
          category: item.expectAbstention ? "abstention_probe" : undefined,
        })),
        experiment_meta: {
          mode,
          model_a: modelA,
          model_b: mode === "model_comparison" ? modelB : modelA,
          judge_model: runEval ? judgeModel : null,
          source: "batch_runner",
        },
      });
      setSavedReport(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save benchmark report.");
    } finally {
      setSubmitting(false);
    }
  }

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="save-report-modal-title"
      onClick={() => {
        if (!submitting) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-[2px]"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="max-h-[calc(100vh-2rem)] w-full max-w-lg overflow-y-auto rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-5 shadow-[var(--shadow-floating)]"
      >
        <div className="mb-4 flex items-center justify-between gap-2">
          <div>
            <h2
              id="save-report-modal-title"
              className="text-sm font-bold text-[var(--text-primary)]"
            >
              Save / Publish Benchmark Report
            </h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Persist {completedItems.length} completed batch{" "}
              {completedItems.length === 1 ? "run" : "runs"} as a self-contained snapshot
            </p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="cursor-pointer rounded-lg p-1 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
            aria-label="Close save report modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {savedReport ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-success-soft)] p-3.5 text-xs text-[var(--status-success)]">
              <div className="font-semibold">Report saved successfully</div>
              <p className="mt-1 font-mono text-[11px] opacity-90">
                /results/{savedReport.slug ?? savedReport.id}
              </p>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={onClose}
                className="cursor-pointer rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                Close
              </button>
              {onOpenResultReport && (
                <button
                  type="button"
                  onClick={() => {
                    const target = savedReport.slug ?? savedReport.id;
                    onClose();
                    onOpenResultReport(target);
                  }}
                  className="cursor-pointer rounded-lg bg-[var(--accent-primary)] px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90"
                >
                  Open Report →
                </button>
              )}
            </div>
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
            {error && (
              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]">
                {error}
              </div>
            )}

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-primary)]">Report Title</span>
              <input
                type="text"
                required
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs text-[var(--text-primary)] focus:border-[var(--border-strong)] focus:outline-none"
              />
            </label>

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-primary)]">
                Custom URL Slug{" "}
                <span className="font-normal text-[var(--text-muted)]">(optional)</span>
              </span>
              <input
                type="text"
                maxLength={80}
                placeholder="auto-generated-from-title"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 font-mono text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--border-strong)] focus:outline-none"
              />
            </label>

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-primary)]">
                Conclusions (Markdown, optional)
              </span>
              <textarea
                rows={4}
                value={conclusions}
                onChange={(e) => setConclusions(e.target.value)}
                placeholder="Summarize key findings, tradeoffs, and failure modes..."
                className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 font-mono text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--border-strong)] focus:outline-none"
              />
            </label>

            {authRole === "admin" ? (
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={isPublic}
                  onChange={(e) => setIsPublic(e.target.checked)}
                  className="rounded border-[var(--border-strong)] bg-[var(--bg-surface)] accent-[var(--accent-primary)]"
                />
                <span>Publish publicly (visible on /results without login)</span>
              </label>
            ) : (
              <p className="text-[11px] text-[var(--text-muted)]">
                Demo sessions save reports privately to the active session.
              </p>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={submitting}
                onClick={onClose}
                className="cursor-pointer rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || !title.trim()}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[var(--accent-primary)] px-3.5 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:opacity-50"
              >
                {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>Save Report</span>
              </button>
            </div>
          </form>
        )}
      </div>
    </div>,
    document.body
  );
}
