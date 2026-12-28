import { Check, CloudUpload, ExternalLink, Link2, Loader2, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { apiClient } from "../../api/client";
import type { BenchmarkReportDetail, PublishToProdResponse } from "../../api/types";
import { copyText } from "../ui/CopyButton";

interface PublishToProdModalProps {
  open: boolean;
  report: BenchmarkReportDetail;
  targetBaseUrl: string;
  hasDefaultPasscode: boolean;
  onClose: () => void;
}

const INPUT_CLS =
  "w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none";

export function PublishToProdModal({
  open,
  report,
  targetBaseUrl,
  hasDefaultPasscode,
  onClose,
}: PublishToProdModalProps) {
  const [slug, setSlug] = useState("");
  const [passcode, setPasscode] = useState("");
  const [isPublic, setIsPublic] = useState(true);
  const [overwriteExisting, setOverwriteExisting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PublishToProdResponse | null>(null);
  const [copiedUrl, setCopiedUrl] = useState(false);

  useEffect(() => {
    if (!open) {
      return;
    }
    setSlug(report.slug ?? "");
    setPasscode("");
    setIsPublic(true);
    setOverwriteExisting(false);
    setError(null);
    setResult(null);
    setCopiedUrl(false);
  }, [open, report.id, report.slug]);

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

  const normalizedTarget = targetBaseUrl.replace(/\/+$/, "");
  const previewSlug = slug.trim() || report.slug || "<id>";
  const previewUrl = `${normalizedTarget}/results/${previewSlug}`;

  async function handleCopyRemoteUrl() {
    if (!result) {
      return;
    }
    const ok = await copyText(result.remote_url);
    if (ok) {
      setCopiedUrl(true);
      window.setTimeout(() => setCopiedUrl(false), 1500);
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!hasDefaultPasscode && !passcode.trim()) {
      setError("Enter the production admin passcode.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const response = await apiClient.publishResultToProd(report.slug ?? report.id, {
        slug: slug.trim() || null,
        passcode: passcode.trim() || null,
        is_public: isPublic,
        overwrite_existing: overwriteExisting,
      });
      setResult(response);
      setPasscode("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to publish report to production.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="publish-to-prod-modal-title"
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
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[var(--side-a-soft)] text-[var(--side-a)]">
              <CloudUpload className="h-4 w-4" />
            </span>
            <div>
              <h2
                id="publish-to-prod-modal-title"
                className="text-sm font-semibold text-[var(--text-primary)]"
              >
                Publish to production
              </h2>
              <p className="text-xs text-[var(--text-muted)]">
                Local dev only · Push &ldquo;{report.title}&rdquo; ({report.run_count} runs)
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="cursor-pointer rounded-full p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
            aria-label="Close publish to prod modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {result ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-success-soft)] p-3.5 text-xs text-[var(--status-success)]">
              <div className="font-semibold">
                {result.action === "updated"
                  ? "Updated on production"
                  : "Published to production"}
              </div>
              <p className="mt-1 break-all font-mono text-[11px] opacity-90">
                {result.remote_url}
              </p>
            </div>

            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => void handleCopyRemoteUrl()}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                {copiedUrl ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-[var(--status-success)]" />
                    <span className="text-[var(--status-success)]">Copied URL</span>
                  </>
                ) : (
                  <>
                    <Link2 className="h-3.5 w-3.5" />
                    <span>Copy URL</span>
                  </>
                )}
              </button>
              <a
                href={result.remote_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-4 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] hover:opacity-90"
              >
                <span>Open on Prod</span>
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
              <button
                type="button"
                onClick={onClose}
                className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                Close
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

            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2.5 text-xs">
              <div className="flex items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
                <span>Target (PUBLIC_BASE_URL)</span>
                <span className="font-mono text-[var(--text-secondary)]">{normalizedTarget}</span>
              </div>
              <div className="mt-1 truncate font-mono text-[11px] text-[var(--side-a)]">
                {previewUrl}
              </div>
            </div>

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-secondary)]">
                Slug on production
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

            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-secondary)]">
                Production admin passcode
              </span>
              <input
                type="password"
                autoComplete="off"
                required={!hasDefaultPasscode}
                placeholder={
                  hasDefaultPasscode
                    ? "Leave blank to use ADMIN_PASSCODE from local .env"
                    : "Enter production ADMIN_PASSCODE"
                }
                value={passcode}
                onChange={(e) => setPasscode(e.target.value)}
                className={`${INPUT_CLS} font-mono`}
              />
            </label>

            <div className="space-y-2 pt-0.5">
              <label className="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={isPublic}
                  onChange={(e) => setIsPublic(e.target.checked)}
                  className="rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
                />
                <span>Publish publicly on production</span>
              </label>

              <label className="flex items-center gap-2 text-xs text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={overwriteExisting}
                  onChange={(e) => setOverwriteExisting(e.target.checked)}
                  className="rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
                />
                <span>Update title, visibility &amp; conclusions if slug already exists</span>
              </label>
            </div>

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
                disabled={submitting || (!hasDefaultPasscode && !passcode.trim())}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-4 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <CloudUpload className="h-3.5 w-3.5" />
                )}
                <span>{submitting ? "Publishing..." : "Publish to Prod"}</span>
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
