import { Loader2, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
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

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="save-report-modal-title"
      onClick={() => {
        if (!submitting) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="max-h-[calc(100vh-2rem)] w-full max-w-lg overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-2xl"
      >
        <div className="mb-4 flex items-center justify-between gap-2">
          <div>
            <h2 id="save-report-modal-title" className="text-sm font-bold text-slate-100">
              Save / Publish Benchmark Report
            </h2>
            <p className="text-xs text-slate-400">
              Persist {completedItems.length} completed batch{" "}
              {completedItems.length === 1 ? "run" : "runs"} as a self-contained snapshot
            </p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
            aria-label="Close save report modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {savedReport ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-emerald-500/35 bg-emerald-950/25 p-3.5 text-xs text-emerald-100">
              <div className="font-semibold">Report saved successfully</div>
              <p className="mt-1 font-mono text-[11px] text-emerald-200/90">
                /results/{savedReport.slug ?? savedReport.id}
              </p>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:text-white"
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
                  className="rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400"
                >
                  Open Report →
                </button>
              )}
            </div>
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
            {error && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200">
                {error}
              </div>
            )}

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-slate-300">Report Title</span>
              <input
                type="text"
                required
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </label>

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-slate-300">
                Custom URL Slug <span className="text-slate-500">(optional)</span>
              </span>
              <input
                type="text"
                maxLength={80}
                placeholder="auto-generated-from-title"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
              />
            </label>

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-slate-300">
                Conclusions (Markdown, optional)
              </span>
              <textarea
                rows={4}
                value={conclusions}
                onChange={(e) => setConclusions(e.target.value)}
                placeholder="Summarize key findings, tradeoffs, and failure modes..."
                className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
              />
            </label>

            {authRole === "admin" ? (
              <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={isPublic}
                  onChange={(e) => setIsPublic(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                />
                <span>Publish publicly (visible on /results without login)</span>
              </label>
            ) : (
              <p className="text-[11px] text-slate-400">
                Demo sessions save reports privately to the active session.
              </p>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={submitting}
                onClick={onClose}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:text-white disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || !title.trim()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
              >
                {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>Save Report</span>
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
