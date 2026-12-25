import { FileText, Lock, Trash2 } from "lucide-react";
import type { DocumentSummary } from "../../api/types";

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
  const demoDocs = documents.filter((doc) => doc.is_demo);
  const sessionDocs = documents.filter((doc) => !doc.is_demo);

  function renderGroup(
    title: string,
    items: DocumentSummary[],
    emptyLabel: string,
    options?: {
      onActionClick?: () => void;
      actionDisabled?: boolean;
    }
  ) {
    return (
      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5 px-1 text-[13px] font-medium text-[var(--text-secondary)]">
          <span>{title}</span>
          <span className="rounded-full bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[11px] font-medium tabular-nums text-[var(--text-muted)]">
            {items.length}
          </span>
        </div>
        {items.length === 0 ? (
          options?.onActionClick ? (
            <button
              type="button"
              onClick={options.onActionClick}
              disabled={options.actionDisabled}
              className="w-full cursor-pointer rounded-xl border border-dashed border-[var(--border-strong)] px-3 py-3 text-left text-xs text-[var(--text-muted)] transition hover:border-[var(--accent-primary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:cursor-wait disabled:opacity-50"
            >
              {emptyLabel}
            </button>
          ) : (
            <p className="rounded-xl border border-dashed border-[var(--border-subtle)] px-3 py-3 text-xs text-[var(--text-muted)]">
              {emptyLabel}
            </p>
          )
        ) : (
          <ul className="space-y-1">
            {items.map((doc) => {
              const selected = doc.id === selectedDocumentId;
              const readyCount = doc.indexes.filter((idx) => idx.status === "ready").length;
              return (
                <li key={doc.id}>
                  <div
                    className={`group flex items-center justify-between gap-2 rounded-xl px-2.5 py-2.5 transition ${
                      selected
                        ? "bg-[var(--accent-soft)] text-[var(--text-primary)]"
                        : "bg-[var(--bg-surface)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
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
    <div className="space-y-4">
      {renderGroup(
        "Session uploads",
        sessionDocs,
        "Click Upload above or drop a .pdf, .md, or .txt file onto the panel.",
        {
          onActionClick: onTriggerUpload,
          actionDisabled: uploading,
        }
      )}
      {renderGroup(
        "Demo workspace (read-only)",
        demoDocs,
        "No demo documents seeded yet."
      )}
    </div>
  );
}
