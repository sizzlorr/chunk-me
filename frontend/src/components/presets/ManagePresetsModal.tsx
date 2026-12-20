import { Check, Globe, Loader2, Lock, Pencil, Trash2, X } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import { apiClient } from "../../api/client";
import type { ConfigPreset, PresetKind, SessionRole } from "../../api/types";
import { ConfirmModal } from "../ui/ConfirmModal";

interface ManagePresetsModalProps {
  open: boolean;
  kind: PresetKind;
  presets: ConfigPreset[];
  authRole: SessionRole;
  applyDisabled?: boolean;
  onClose: () => void;
  onApply: (preset: ConfigPreset) => void;
  onChanged: () => void;
}

export function ManagePresetsModal({
  open,
  kind,
  presets,
  authRole,
  applyDisabled = false,
  onClose,
  onApply,
  onChanged,
}: ManagePresetsModalProps) {
  const titleId = useId();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editPublic, setEditPublic] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ConfigPreset | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setEditingId(null);
      setPendingDelete(null);
      setError(null);
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !busyId && !pendingDelete) {
        event.stopPropagation();
        if (editingId !== null) {
          setEditingId(null);
          return;
        }
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, busyId, pendingDelete, editingId, onClose]);

  if (!open || typeof document === "undefined") {
    return null;
  }

  function startEdit(preset: ConfigPreset) {
    setEditingId(preset.id);
    setEditName(preset.name);
    setEditDescription(preset.description);
    setEditPublic(preset.is_public);
    setError(null);
  }

  async function handleSaveEdit(preset: ConfigPreset) {
    const trimmed = editName.trim();
    if (!trimmed) {
      setError("Preset name cannot be blank.");
      return;
    }
    setBusyId(preset.id);
    setError(null);
    try {
      await apiClient.updatePreset(preset.id, {
        name: trimmed,
        description: editDescription.trim(),
        ...(authRole === "admin" ? { is_public: editPublic } : {}),
      });
      setEditingId(null);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update preset.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleConfirmDelete() {
    if (!pendingDelete) {
      return;
    }
    const target = pendingDelete;
    setBusyId(target.id);
    setError(null);
    try {
      await apiClient.deletePreset(target.id);
      if (editingId === target.id) {
        setEditingId(null);
      }
      setPendingDelete(null);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete preset.");
      setPendingDelete(null);
    } finally {
      setBusyId(null);
    }
  }

  const kindLabel = kind === "chunking" ? "Chunking" : "Pipeline";

  return (
    <>
      {createPortal(
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          onClick={() => {
            if (!busyId && !pendingDelete) {
              onClose();
            }
          }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="flex max-h-[calc(100vh-2rem)] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl"
          >
            <div className="flex items-center justify-between gap-2 border-b border-slate-800 px-5 py-3.5">
              <div>
                <h2 id={titleId} className="text-sm font-bold text-slate-100">
                  Manage {kindLabel} Presets ({presets.length})
                </h2>
                <p className="text-xs text-slate-400">
                  Reusable, document-agnostic {kindLabel.toLowerCase()} configurations
                </p>
              </div>
              <button
                type="button"
                disabled={Boolean(busyId)}
                onClick={onClose}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
                aria-label="Close manage presets modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-2.5 overflow-y-auto px-5 py-4">
              {error && (
                <div
                  role="alert"
                  className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200"
                >
                  {error}
                </div>
              )}

              {presets.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-700 bg-slate-950/50 px-4 py-8 text-center text-xs text-slate-400">
                  No saved {kindLabel.toLowerCase()} presets yet. Use &ldquo;Save&rdquo; in the
                  form to save your current configuration.
                </div>
              ) : (
                presets.map((preset) => {
                  const canEdit = preset.is_owner || authRole === "admin";
                  const isEditing = editingId === preset.id;
                  const isBusy = busyId === preset.id;

                  return (
                    <div
                      key={preset.id}
                      className="rounded-xl border border-slate-800 bg-slate-950/70 p-3"
                    >
                      {isEditing ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            void handleSaveEdit(preset);
                          }}
                          className="space-y-2.5"
                        >
                          <input
                            type="text"
                            maxLength={120}
                            value={editName}
                            onChange={(e) => setEditName(e.target.value)}
                            placeholder="Preset name"
                            aria-label="Edit preset name"
                            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                          />
                          <input
                            type="text"
                            maxLength={500}
                            value={editDescription}
                            onChange={(e) => setEditDescription(e.target.value)}
                            placeholder="Optional description"
                            aria-label="Edit preset description"
                            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
                          />
                          {authRole === "admin" && (
                            <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                              <input
                                type="checkbox"
                                checked={editPublic}
                                onChange={(e) => setEditPublic(e.target.checked)}
                                className="rounded border-slate-700 bg-slate-900 text-cyan-500"
                              />
                              <span>Public / Global (visible to all sessions)</span>
                            </label>
                          )}
                          <div className="flex items-center justify-end gap-2">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => setEditingId(null)}
                              className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-300 hover:text-white disabled:opacity-50"
                            >
                              Cancel
                            </button>
                            <button
                              type="submit"
                              disabled={isBusy || !editName.trim()}
                              className="inline-flex items-center gap-1 rounded-lg bg-cyan-500 px-2.5 py-1 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                            >
                              {isBusy ? (
                                <Loader2 className="h-3 w-3 animate-spin" />
                              ) : (
                                <Check className="h-3 w-3" />
                              )}
                              <span>Save</span>
                            </button>
                          </div>
                        </form>
                      ) : (
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="truncate text-xs font-semibold text-slate-100">
                                {preset.name}
                              </span>
                              <span
                                className={`inline-flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${
                                  preset.is_public
                                    ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                                    : "border-slate-700 bg-slate-900 text-slate-300"
                                }`}
                              >
                                {preset.is_public ? (
                                  <Globe className="h-2.5 w-2.5" />
                                ) : (
                                  <Lock className="h-2.5 w-2.5" />
                                )}
                                <span>{preset.is_public ? "Public" : "Private"}</span>
                              </span>
                            </div>
                            {preset.description && (
                              <p className="text-[11px] leading-snug text-slate-400">
                                {preset.description}
                              </p>
                            )}
                          </div>

                          <div className="flex shrink-0 items-center gap-1">
                            <button
                              type="button"
                              disabled={isBusy || applyDisabled}
                              onClick={() => {
                                onApply(preset);
                                onClose();
                              }}
                              className="rounded-lg border border-cyan-500/35 bg-cyan-500/10 px-2 py-1 text-[11px] font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
                            >
                              Apply
                            </button>
                            {canEdit && (
                              <>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => startEdit(preset)}
                                  className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
                                  aria-label={`Edit preset ${preset.name}`}
                                  title="Edit preset"
                                >
                                  <Pencil className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => setPendingDelete(preset)}
                                  className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-950/60 hover:text-rose-300 disabled:opacity-50"
                                  aria-label={`Delete preset ${preset.name}`}
                                  title="Delete preset"
                                >
                                  {isBusy ? (
                                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                  ) : (
                                    <Trash2 className="h-3.5 w-3.5" />
                                  )}
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>,
        document.body
      )}

      <ConfirmModal
        open={pendingDelete !== null}
        title={`Delete ${kindLabel.toLowerCase()} preset?`}
        description={
          pendingDelete
            ? `Permanently delete the ${pendingDelete.is_public ? "public" : "private"} preset "${pendingDelete.name}"? Existing document indexes are not affected.`
            : ""
        }
        detail={pendingDelete?.name}
        confirmLabel={busyId !== null ? "Deleting..." : "Delete Preset"}
        confirming={busyId !== null}
        onCancel={() => {
          if (!busyId) {
            setPendingDelete(null);
          }
        }}
        onConfirm={() => void handleConfirmDelete()}
      />
    </>
  );
}
