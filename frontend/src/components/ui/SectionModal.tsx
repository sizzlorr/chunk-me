import { ChevronRight, X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

export interface SidepanelSectionButtonProps {
  icon: ReactNode;
  title: string;
  summary?: ReactNode;
  badge?: ReactNode;
  tone?: "default" | "warning" | "accent";
  disabled?: boolean;
  active?: boolean;
  onClick: () => void;
  ariaLabel?: string;
}

export function SidepanelSectionButton({
  icon,
  title,
  summary,
  badge,
  tone = "default",
  disabled = false,
  active = false,
  onClick,
  ariaLabel,
}: SidepanelSectionButtonProps) {
  const toneClasses =
    tone === "warning"
      ? "border-[var(--border-subtle)] bg-[var(--status-warning-soft)] hover:border-[var(--border-strong)]"
      : tone === "accent"
        ? "border-[var(--border-subtle)] bg-[var(--accent-soft)] hover:border-[var(--border-strong)]"
        : active
          ? "border-[var(--accent-primary)] bg-[var(--accent-soft)]"
          : "border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)]";

  return (
    <button
      type="button"
      disabled={disabled}
      aria-label={ariaLabel}
      aria-haspopup="dialog"
      aria-expanded={active}
      onClick={onClick}
      className={`group flex w-full cursor-pointer flex-col rounded-2xl border px-3 py-2.5 text-left transition disabled:cursor-not-allowed disabled:opacity-50 ${toneClasses}`}
    >
      <div className="flex w-full items-center justify-between gap-2">
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <span className="inline-flex shrink-0 items-center">{icon}</span>
          <span className="truncate text-[13px] font-medium text-[var(--text-primary)]">
            {title}
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {badge}
          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform group-hover:translate-x-0.5 group-hover:text-[var(--text-primary)]" />
        </div>
      </div>
      {summary && (
        <div className="mt-1 truncate pl-6 text-xs text-[var(--text-muted)]">{summary}</div>
      )}
    </button>
  );
}

export interface SectionModalProps {
  open: boolean;
  title: string;
  subtitle?: string;
  icon?: ReactNode;
  badge?: ReactNode;
  headerActions?: ReactNode;
  maxWidth?: "max-w-lg" | "max-w-xl" | "max-w-2xl" | "max-w-3xl";
  onClose: () => void;
  children: ReactNode;
}

export function SectionModal({
  open,
  title,
  subtitle,
  icon,
  badge,
  headerActions,
  maxWidth = "max-w-xl",
  onClose,
  children,
}: SectionModalProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") {
        return;
      }
      const dialogs = document.querySelectorAll('[role="dialog"]');
      if (dialogs.length > 0 && dialogs[dialogs.length - 1] !== dialogRef.current) {
        return;
      }
      onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose, open]);

  if (!open || typeof document === "undefined") {
    return null;
  }

  return createPortal(
    <div
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
      className="fixed inset-0 z-[45] flex items-center justify-center bg-[var(--bg-scrim)] p-3 backdrop-blur-sm sm:p-4"
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        className={`flex max-h-[86vh] w-full ${maxWidth} flex-col overflow-hidden rounded-[24px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] shadow-[var(--shadow-floating)]`}
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-[var(--border-subtle)] px-4 py-3 sm:px-5">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            {icon && <span className="inline-flex shrink-0 items-center">{icon}</span>}
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 id={titleId} className="truncate text-sm font-semibold text-[var(--text-primary)]">
                  {title}
                </h2>
                {badge}
              </div>
              {subtitle && (
                <p className="mt-0.5 truncate text-xs text-[var(--text-muted)]">{subtitle}</p>
              )}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {headerActions}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close popup"
              className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-full text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">{children}</div>
      </div>
    </div>,
    document.body
  );
}
