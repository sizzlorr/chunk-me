import { FileText, Loader2, X } from "lucide-react";
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { apiClient } from "../../api/client";
import type { BenchmarkReportDetail } from "../../api/types";
import { buildBenchmarkReportPayload, type ParsedResultsDataset } from "./parseResultsJson";

const MAX_RUNS_PER_REPORT = 500;

interface PublishBenchmarkReportModalProps {
  open: boolean;
  dataset: ParsedResultsDataset;
  sideALabel: string;
  sideBLabel: string;
  onClose: () => void;
  onPublished: (created: BenchmarkReportDetail) => void;
  onOpenReport: (idOrSlug: string) => void;
}

const INPUT_CLS =
  "w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none";

export function PublishBenchmarkReportModal({
  open,
  dataset,
  sideALabel,
  sideBLabel,
  onClose,
  onPublished,
  onOpenReport,
}: PublishBenchmarkReportModalProps) {
  const [title, setTitle] = useState("");
  const [documentFilename, setDocumentFilename] = useState("");
  const [slug, setSlug] = useState("");
  const [labelA, setLabelA] = useState("");
  const [labelB, setLabelB] = useState("");
  const [conclusions, setConclusions] = useState("");
  const [isPublic, setIsPublic] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [publishedReport, setPublishedReport] = useState<BenchmarkReportDetail | null>(null);
  const mdInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    setTitle(`${sideALabel} vs ${sideBLabel} (${dataset.sourceLabel})`.slice(0, 200));
    setDocumentFilename(dataset.sourceLabel.slice(0, 255));
    setSlug("");
    setLabelA(sideALabel.slice(0, 160));
    setLabelB(sideBLabel.slice(0, 160));
    setConclusions("");
    setIsPublic(true);
    setError(null);
    setPublishedReport(null);
  }, [open, dataset.sourceLabel, sideALabel, sideBLabel]);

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

  async function handleMarkdownFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) {
      return;
    }
    try {
      const text = await file.text();
      setConclusions(text);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not read markdown file.");
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedFilename = documentFilename.trim();

    if (dataset.runs.length < 1 || dataset.runs.length > MAX_RUNS_PER_REPORT) {
      setError(
        `Reports must contain between 1 and ${MAX_RUNS_PER_REPORT} runs (found ${dataset.runs.length}).`
      );
      return;
    }
    if (!trimmedTitle || !trimmedFilename) {
      setError("Report title and document filename are required.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const payload = buildBenchmarkReportPayload(dataset, labelA, labelB);
      const created = await apiClient.createResult({
        title: trimmedTitle.slice(0, 200),
        slug: slug.trim() || null,
        document_filename: trimmedFilename.slice(0, 255),
        is_public: isPublic,
        conclusions_md: conclusions,
        side_a_label: labelA.trim().slice(0, 160) || null,
        side_b_label: labelB.trim().slice(0, 160) || null,
        payload,
        experiment_meta: {
          source: "results_page_publish",
          source_label: dataset.sourceLabel,
          models_used: dataset.modelsUsed,
          judge_models: dataset.judgeModels,
        },
      });
      setPublishedReport(created);
      onPublished(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to publish benchmark report.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="publish-report-modal-title"
      onClick={() => {
        if (!submitting) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="max-h-[calc(100vh-2rem)] w-full max-w-lg overflow-y-auto rounded-[24px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-5 [box-shadow:var(--shadow-floating)]"
      >
        <div className="mb-4 flex items-center justify-between gap-2">
          <div>
            <h2
              id="publish-report-modal-title"
              className="text-sm font-semibold text-[var(--text-primary)]"
            >
              Publish benchmark report
            </h2>
            <p className="text-xs text-[var(--text-muted)]">
              Persist {dataset.runs.length} {dataset.runs.length === 1 ? "run" : "runs"} from{" "}
              <span className="font-mono text-[var(--text-secondary)]">
                {dataset.sourceLabel}
              </span>{" "}
              into PostgreSQL
            </p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="cursor-pointer rounded-full p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
            aria-label="Close publish report modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {publishedReport ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-success-soft)] p-3.5 text-xs text-[var(--status-success)]">
              <div className="font-semibold">
                {publishedReport.is_public
                  ? "Report published publicly"
                  : "Report saved privately"}
              </div>
              <p className="mt-1 font-mono text-[11px] opacity-90">
                /results/{publishedReport.slug ?? publishedReport.id}
              </p>
            </div>
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={onClose}
                className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                Close
              </button>
              <button
                type="button"
                onClick={() => {
                  const target = publishedReport.slug ?? publishedReport.id;
                  onClose();
                  onOpenReport(target);
                }}
                className="cursor-pointer rounded-full bg-[var(--accent-primary)] px-4 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] hover:opacity-90"
              >
                Open Report →
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
            {error && (
              <div
                role="alert"
                className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]"
              >
                {error}
              </div>
            )}

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-secondary)]">Report title</span>
              <input
                type="text"
                required
                maxLength={200}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className={INPUT_CLS}
              />
            </label>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block space-y-1 text-xs">
                <span className="font-medium text-[var(--text-secondary)]">Document filename</span>
                <input
                  type="text"
                  required
                  maxLength={255}
                  value={documentFilename}
                  onChange={(e) => setDocumentFilename(e.target.value)}
                  className={`${INPUT_CLS} font-mono`}
                />
              </label>

              <label className="block space-y-1 text-xs">
                <span className="font-medium text-[var(--text-secondary)]">
                  Custom URL slug <span className="text-[var(--text-muted)]">(optional)</span>
                </span>
                <input
                  type="text"
                  maxLength={80}
                  placeholder="auto-generated-from-title"
                  value={slug}
                  onChange={(e) => setSlug(e.target.value)}
                  className={`${INPUT_CLS} font-mono`}
                />
              </label>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block space-y-1 text-xs">
                <span className="font-medium text-[var(--text-secondary)]">Side A label</span>
                <input
                  type="text"
                  maxLength={160}
                  value={labelA}
                  onChange={(e) => setLabelA(e.target.value)}
                  className={INPUT_CLS}
                />
              </label>

              <label className="block space-y-1 text-xs">
                <span className="font-medium text-[var(--text-secondary)]">Side B label</span>
                <input
                  type="text"
                  maxLength={160}
                  value={labelB}
                  onChange={(e) => setLabelB(e.target.value)}
                  className={INPUT_CLS}
                />
              </label>
            </div>

            <div className="space-y-1 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-[var(--text-secondary)]">
                  Conclusions (Markdown, optional)
                </span>
                <input
                  ref={mdInputRef}
                  type="file"
                  accept=".md,.markdown,.txt,text/markdown,text/plain"
                  onChange={(e) => void handleMarkdownFileChange(e)}
                  className="hidden"
                />
                <button
                  type="button"
                  onClick={() => mdInputRef.current?.click()}
                  className="inline-flex cursor-pointer items-center gap-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-[11px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  <FileText className="h-3 w-3" />
                  <span>Load .md</span>
                </button>
              </div>
              <textarea
                rows={4}
                value={conclusions}
                onChange={(e) => setConclusions(e.target.value)}
                placeholder="Summarize key findings, tradeoffs, and failure modes..."
                className={`${INPUT_CLS} font-mono`}
              />
            </div>

            <label className="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={isPublic}
                onChange={(e) => setIsPublic(e.target.checked)}
                className="rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
              />
              <span>Publish publicly (visible on /results without login)</span>
            </label>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                disabled={submitting}
                onClick={onClose}
                className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={
                  submitting ||
                  !title.trim() ||
                  !documentFilename.trim() ||
                  dataset.runs.length < 1 ||
                  dataset.runs.length > MAX_RUNS_PER_REPORT
                }
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-4 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                <span>Publish Report</span>
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
