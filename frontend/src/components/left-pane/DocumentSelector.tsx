import { ChevronDown, FileText, Lock, Trash2 } from "lucide-react";
import { useState } from "react";
import type { DocumentSummary } from "../../api/types";

const DEMO_COLLAPSED_STORAGE_KEY = "chunkme_demo_docs_collapsed_v2";
const SESSION_COLLAPSED_STORAGE_KEY = "chunkme_session_docs_collapsed_v1";

function loadDemoCollapsed(): boolean {
  try {
    return window.localStorage.getItem(DEMO_COLLAPSED_STORAGE_KEY) !== "false";
  } catch {
    return false;
  }
}

function loadSessionCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SESSION_COLLAPSED_STORAGE_KEY) === "true";
  } catch {
    return false;
  }
}

interface DocumentSelectorProps {
  documents: DocumentSummary[];
  selectedDocumentId: string | null;
  uploading?: boolean;
  onTriggerUpload?: () => void;
  onSelect: (documentId: string) => void;
  onDelete: (documentId: string) => void;
  deletingId: string | null;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function DocumentSelector({
  documents,
  selectedDocumentId,
  uploading = false,
  onTriggerUpload,
  onSelect,
  onDelete,
  deletingId,
}: DocumentSelectorProps) {
  const [demoCollapsed, setDemoCollapsed] = useState<boolean>(() => loadDemoCollapsed());
  const [sessionCollapsed, setSessionCollapsed] = useState<boolean>(() => loadSessionCollapsed());
  const demoDocs = documents.filter((doc) => doc.is_demo);
  const sessionDocs = documents.filter((doc) => !doc.is_demo);
  const hasSelectedDemo = demoDocs.some((doc) => doc.id === selectedDocumentId);
  const hasSelectedSession = sessionDocs.some((doc) => doc.id === selectedDocumentId);

  function handleToggleDemo() {
    setDemoCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(DEMO_COLLAPSED_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage write failures.
      }
      return next;
    });
  }

  function handleToggleSession() {
    setSessionCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SESSION_COLLAPSED_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage write failures.
      }
      return next;
    });
  }

  function renderGroup(
    title: string,
    items: DocumentSummary[],
    emptyLabel: string,
    options?: {
      collapsible?: { collapsed: boolean; hasActiveItem?: boolean; onToggle: () => void };
      onActionClick?: () => void;
      actionDisabled?: boolean;
    }
  ) {
    const collapsible = options?.collapsible;
    return (
      <div className="space-y-1">
        {collapsible ? (
          <button
            type="button"
            aria-expanded={!collapsible.collapsed}
            onClick={collapsible.onToggle}
            className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-1.5 py-1 text-left text-[13px] font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <span className="flex items-center gap-1.5">
              <span>{title}</span>
              <span className="rounded-full bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-muted)]">
                {items.length}
              </span>
              {collapsible.collapsed && collapsible.hasActiveItem && (
                <span
                  className="h-1.5 w-1.5 rounded-full bg-[var(--accent-primary)]"
                  title="Your selected document is inside this collapsed section"
                />
              )}
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-200 ${
                collapsible.collapsed ? "-rotate-90" : ""
              }`}
            />
          </button>
        ) : (
          <div className="flex items-center gap-1.5 px-1.5 py-1 text-[13px] font-medium text-[var(--text-secondary)]">
            <span>{title}</span>
            <span className="rounded-full bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-muted)]">
              {items.length}
            </span>
          </div>
        )}
        {collapsible?.collapsed ? null : items.length === 0 ? (
          options?.onActionClick ? (
            <button
              type="button"
              onClick={options.onActionClick}
              disabled={options.actionDisabled}
              className="w-full cursor-pointer rounded-xl border border-dashed border-[var(--border-strong)] px-3 py-2.5 text-left text-xs text-[var(--text-muted)] transition hover:border-[var(--accent-primary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-wait disabled:opacity-50"
            >
              {emptyLabel}
            </button>
          ) : (
            <p className="rounded-xl border border-dashed border-[var(--border-subtle)] px-3 py-2.5 text-xs text-[var(--text-muted)]">
              {emptyLabel}
            </p>
          )
        ) : (
          <ul className="space-y-0.5">
            {items.map((doc) => {
              const selected = doc.id === selectedDocumentId;
              const readyCount = doc.indexes.filter((idx) => idx.status === "ready").length;
              return (
                <li key={doc.id}>
                  <div
                    className={`group flex items-center justify-between gap-1.5 rounded-xl px-2 py-2 transition ${
                      selected
                        ? "bg-[var(--accent-soft)] text-[var(--text-primary)]"
                        : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelect(doc.id)}
                      className="flex min-w-0 flex-1 cursor-pointer items-start gap-2.5 text-left"
                    >
                      <FileText
                        className={`mt-0.5 h-4 w-4 shrink-0 ${
                          selected
                            ? "text-[var(--accent-primary)]"
                            : "text-[var(--text-muted)] group-hover:text-[var(--text-secondary)]"
                        }`}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-[13px] font-medium">{doc.filename}</span>
                          {doc.is_demo && (
                            <span className="inline-flex shrink-0 items-center gap-0.5 rounded-full bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-muted)]">
                              <Lock className="h-2.5 w-2.5" />
                              Demo
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-[var(--text-muted)]">
                          <span className="font-mono tabular-nums">
                            {formatBytes(doc.byte_size)}
                          </span>
                          <span>·</span>
                          <span>
                            <span className="font-mono tabular-nums">
                              {readyCount}/{doc.indexes.length}
                            </span>{" "}
                            ready
                          </span>
                          {doc.profiler_thread_id && (
                            <span className="rounded-full bg-[var(--status-warning-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-warning)]">
                              Awaiting approval
                            </span>
                          )}
                        </div>
                      </div>
                    </button>

                    {!doc.is_demo && (
                      <button
                        type="button"
                        onClick={() => onDelete(doc.id)}
                        disabled={deletingId === doc.id}
                        aria-label={`Delete ${doc.filename}`}
                        className="cursor-pointer rounded-full p-1.5 text-[var(--text-muted)] transition hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)] disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {renderGroup(
        "Demo workspace (read-only)",
        demoDocs,
        "No demo documents seeded yet.",
        {
          collapsible: {
            collapsed: demoCollapsed,
            hasActiveItem: hasSelectedDemo,
            onToggle: handleToggleDemo,
          },
        }
      )}
      {renderGroup(
        "Session uploads",
        sessionDocs,
        "Click + above or drop a .pdf, .md, or .txt file here.",
        {
          collapsible: {
            collapsed: sessionCollapsed,
            hasActiveItem: hasSelectedSession,
            onToggle: handleToggleSession,
          },
          onActionClick: onTriggerUpload,
          actionDisabled: uploading,
        }
      )}
    </div>
  );
}
