import { FileText, Lock, Trash2 } from "lucide-react";
import type { DocumentSummary } from "../../api/types";

interface DocumentSelectorProps {
  documents: DocumentSummary[];
  selectedDocumentId: string | null;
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
  onSelect,
  onDelete,
  deletingId,
}: DocumentSelectorProps) {
  const demoDocs = documents.filter((doc) => doc.is_demo);
  const sessionDocs = documents.filter((doc) => !doc.is_demo);

  function renderGroup(title: string, items: DocumentSummary[], emptyLabel: string) {
    return (
      <div className="space-y-1.5">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          {title}
        </h3>
        {items.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-800 px-3 py-2 text-xs text-slate-500">
            {emptyLabel}
          </p>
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
                          <span className="truncate text-xs font-medium">{doc.filename}</span>
                          {doc.is_demo && (
                            <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
                              <Lock className="h-2.5 w-2.5" />
                              Demo
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 flex items-center gap-2 text-[11px] text-slate-500">
                          <span>{formatBytes(doc.byte_size)}</span>
                          <span>·</span>
                          <span>
                            {readyCount}/{doc.indexes.length} ready
                          </span>
                          {doc.profiler_thread_id && (
                            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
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
      {renderGroup("Demo Workspace (Read-Only)", demoDocs, "No demo documents seeded yet.")}
      {renderGroup("Session Uploads", sessionDocs, "Upload a .pdf, .md, or .txt file below.")}
    </div>
  );
}
