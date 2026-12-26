import { AlertTriangle, Loader2, Play, X } from "lucide-react";
import { useEffect, useId } from "react";
import { createPortal } from "react-dom";

export interface ConfirmModalProps {
  open: boolean;
  title: string;
  description: string;
  detail?: string;
  tone?: "danger" | "primary";
  confirmLabel?: string;
  cancelLabel?: string;
  confirming?: boolean;
  onConfirm: () => void | Promise<void>;
  onCancel: () => void;
}

export function ConfirmModal({
  open,
  title,
  description,
  detail,
  tone = "danger",
  confirmLabel = "Delete",
  cancelLabel = "Cancel",
  confirming = false,
  onConfirm,
  onCancel,
}: ConfirmModalProps) {
  const titleId = useId();
  const descId = useId();

  useEffect(() => {
    if (!open) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !confirming) {
        onCancel();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [confirming, onCancel, open]);

  if (!open || typeof document === "undefined") {
    return null;
  }

  const isPrimary = tone === "primary";
  const badgeCls = isPrimary
    ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
    : "bg-[var(--status-danger-soft)] text-[var(--status-danger)]";
  const confirmBtnCls = isPrimary
    ? "bg-[var(--accent-primary)] text-[var(--accent-on-primary)] hover:opacity-90"
    : "bg-[var(--status-danger)] text-[var(--bg-canvas)] hover:opacity-90";

  return createPortal(
    <div
      onClick={(event) => {
        if (event.target === event.currentTarget && !confirming) {
          onCancel();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-sm"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        className="w-full max-w-md rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-5 [box-shadow:var(--shadow-floating)]"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${badgeCls}`}
            >
              {isPrimary ? (
                <Play className="h-4 w-4 fill-current" />
              ) : (
                <AlertTriangle className="h-4 w-4" />
              )}
            </span>
            <h2 id={titleId} className="text-sm font-semibold text-[var(--text-primary)]">
              {title}
            </h2>
          </div>

          <button
            type="button"
            disabled={confirming}
            onClick={onCancel}
            aria-label="Close confirmation dialog"
            className="rounded-full p-1.5 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-45"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-3.5 space-y-2.5">
          <p id={descId} className="text-xs leading-relaxed text-[var(--text-secondary)]">
            {description}
          </p>
          {detail && (
            <div className="rounded-xl bg-[var(--bg-surface-elevated)] px-3 py-2 font-mono text-xs text-[var(--text-primary)] break-words">
              {detail}
            </div>
          )}
        </div>

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={confirming}
            onClick={onCancel}
            className="inline-flex h-8 items-center justify-center rounded-full border border-[var(--border-strong)] bg-transparent px-3.5 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-not-allowed disabled:opacity-45"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            disabled={confirming}
            onClick={() => void onConfirm()}
            className={`inline-flex h-8 items-center justify-center gap-1.5 rounded-full px-4 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-60 ${confirmBtnCls}`}
          >
            {confirming && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            <span>{confirmLabel}</span>
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
