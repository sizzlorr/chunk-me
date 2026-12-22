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
      <div className="space-y-1.5">
        {collapsible ? (
          <button
            type="button"
            aria-expanded={!collapsible.collapsed}
            onClick={collapsible.onToggle}
            className="flex w-full items-center justify-between gap-2 text-left text-xs font-semibold uppercase tracking-wider text-slate-400 transition hover:text-slate-200"
          >
            <span className="flex items-center gap-1.5">
              <span>{title}</span>
              <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-400">
                {items.length}
              </span>
              {collapsible.collapsed && collapsible.hasActiveItem && (
                <span
                  className="h-1.5 w-1.5 rounded-full bg-cyan-400"
                  title="Your selected document is inside this collapsed section"
                />
              )}
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 shrink-0 transition-transform duration-200 ${
                collapsible.collapsed ? "-rotate-90" : ""
              }`}
            />
          </button>
        ) : (
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-400">
            <span>
              {title}
            </span>
            <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-400">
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
              className="w-full rounded-lg border border-dashed border-slate-800 px-3 py-2 text-left text-sm text-slate-400 transition hover:border-cyan-500/50 hover:bg-slate-900/50 hover:text-slate-200 disabled:cursor-wait disabled:opacity-50"
            >
              {emptyLabel}
            </button>
          ) : (
            <p className="rounded-lg border border-dashed border-slate-800 px-3 py-2 text-sm text-slate-400">
              {emptyLabel}
            </p>
          )
        ) : (
          <ul className="space-y-1.5">
            {items.map((doc) => {
              const selected = doc.id === selectedDocumentId;
              const readyCount = doc.indexes.filter((idx) => idx.status === "ready").length;
              return (
                <li key={doc.id}>
                  <div
                    className={`flex items-center justify-between gap-2 rounded-xl border px-2.5 py-2 transition ${
                      selected
                        ? "border-cyan-500/60 bg-cyan-950/30 text-slate-100"
                        : "border-slate-800/80 bg-slate-900/50 text-slate-300 hover:border-slate-700 hover:bg-slate-900"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => onSelect(doc.id)}
                      className="flex min-w-0 flex-1 items-start gap-2.5 text-left"
                    >
                      <FileText
                        className={`mt-0.5 h-4 w-4 shrink-0 ${
                          selected ? "text-cyan-400" : "text-slate-500"
                        }`}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="truncate text-sm font-medium">{doc.filename}</span>
                          {doc.is_demo && (
                            <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-slate-800 px-1.5 py-0.5 text-[11px] font-medium text-slate-400">
                              <Lock className="h-2.5 w-2.5" />
                              Demo
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex items-center gap-2 text-xs text-slate-400">
                          <span>{formatBytes(doc.byte_size)}</span>
                          <span>·</span>
                          <span>
                            {readyCount}/{doc.indexes.length} ready
                          </span>
                          {doc.profiler_thread_id && (
                            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] font-medium text-amber-300">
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
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-rose-950/60 hover:text-rose-300 disabled:opacity-50"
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
    <div className="space-y-4">
      {renderGroup(
          "Demo Workspace (Read-Only)",
          demoDocs,
          "No demo documents seeded yet.", {
        collapsible: {
          collapsed: demoCollapsed,
          hasActiveItem: hasSelectedDemo,
          onToggle: handleToggleDemo,
        },
      })}
      {renderGroup(
        "Session Uploads",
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
