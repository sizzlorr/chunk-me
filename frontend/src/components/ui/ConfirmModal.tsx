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
    ? "border-indigo-500/35 bg-indigo-500/15 text-indigo-300"
    : "border-rose-500/35 bg-rose-500/15 text-rose-300";
  const confirmBtnCls = isPrimary
    ? "bg-indigo-500 text-slate-950 hover:bg-indigo-400"
    : "bg-rose-600 text-white hover:bg-rose-500";

  return createPortal(
    <div
      onClick={(event) => {
        if (event.target === event.currentTarget && !confirming) {
          onCancel();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        className="w-full max-w-md rounded-2xl border border-slate-700/80 bg-slate-900 p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border ${badgeCls}`}
            >
              {isPrimary ? (
                <Play className="h-4 w-4 fill-current" />
              ) : (
                <AlertTriangle className="h-4 w-4" />
              )}
            </span>
            <h2 id={titleId} className="text-sm font-semibold text-slate-100">
              {title}
            </h2>
          </div>

          <button
            type="button"
            disabled={confirming}
            onClick={onCancel}
            aria-label="Close confirmation dialog"
            className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 disabled:opacity-45"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-3.5 space-y-2.5">
          <p id={descId} className="text-xs leading-relaxed text-slate-300">
            {description}
          </p>
          {detail && (
            <div className="rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2 font-mono text-xs text-slate-200 break-words">
              {detail}
            </div>
          )}
        </div>

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            disabled={confirming}
            onClick={onCancel}
            className="inline-flex h-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-950 px-3 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:text-white disabled:cursor-not-allowed disabled:opacity-45"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            disabled={confirming}
            onClick={() => void onConfirm()}
            className={`inline-flex h-8 items-center justify-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-60 ${confirmBtnCls}`}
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
