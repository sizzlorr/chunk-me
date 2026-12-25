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
          className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-sm"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="flex max-h-[calc(100vh-2rem)] w-full max-w-xl flex-col overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] [box-shadow:var(--shadow-floating)]"
          >
            <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-5 py-3.5">
              <div>
                <h2 id={titleId} className="text-sm font-semibold text-[var(--text-primary)]">
                  Manage {kindLabel} Presets (
                  <span className="font-mono tabular-nums">{presets.length}</span>)
                </h2>
                <p className="text-xs text-[var(--text-muted)]">
                  Reusable, document-agnostic {kindLabel.toLowerCase()} configurations
                </p>
              </div>
              <button
                type="button"
                disabled={Boolean(busyId)}
                onClick={onClose}
                className="cursor-pointer rounded-full p-1 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
                aria-label="Close manage presets modal"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex-1 space-y-2.5 overflow-y-auto px-5 py-4">
              {error && (
                <div
                  role="alert"
                  className="rounded-xl bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]"
                >
                  {error}
                </div>
              )}

              {presets.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-8 text-center text-xs text-[var(--text-muted)]">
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
                      className="rounded-xl bg-[var(--bg-surface)] p-3"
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
                            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
                          />
                          <input
                            type="text"
                            maxLength={500}
                            value={editDescription}
                            onChange={(e) => setEditDescription(e.target.value)}
                            placeholder="Optional description"
                            aria-label="Edit preset description"
                            className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none"
                          />
                          {authRole === "admin" && (
                            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[var(--text-secondary)]">
                              <input
                                type="checkbox"
                                checked={editPublic}
                                onChange={(e) => setEditPublic(e.target.checked)}
                                className="rounded accent-[var(--accent-primary)]"
                              />
                              <span>Public / Global (visible to all sessions)</span>
                            </label>
                          )}
                          <div className="flex items-center justify-end gap-2">
                            <button
                              type="button"
                              disabled={isBusy}
                              onClick={() => setEditingId(null)}
                              className="cursor-pointer rounded-full bg-[var(--bg-surface-elevated)] px-3 py-1 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
                            >
                              Cancel
                            </button>
                            <button
                              type="submit"
                              disabled={isBusy || !editName.trim()}
                              className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-[var(--accent-primary)] px-3 py-1 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:opacity-50"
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
                              <span className="truncate text-xs font-semibold text-[var(--text-primary)]">
                                {preset.name}
                              </span>
                              <span
                                className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                                  preset.is_public
                                    ? "bg-[var(--status-success-soft)] text-[var(--status-success)]"
                                    : "bg-[var(--bg-surface-elevated)] text-[var(--text-muted)]"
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
                              <p className="text-[11px] leading-snug text-[var(--text-muted)]">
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
                              className="cursor-pointer rounded-full bg-[var(--accent-soft)] px-2.5 py-1 text-[11px] font-medium text-[var(--accent-primary)] transition hover:opacity-85 disabled:opacity-50"
                            >
                              Apply
                            </button>
                            {canEdit && (
                              <>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => startEdit(preset)}
                                  className="cursor-pointer rounded-full p-1.5 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
                                  aria-label={`Edit preset ${preset.name}`}
                                  title="Edit preset"
                                >
                                  <Pencil className="h-3.5 w-3.5" />
                                </button>
                                <button
                                  type="button"
                                  disabled={isBusy}
                                  onClick={() => setPendingDelete(preset)}
                                  className="cursor-pointer rounded-full p-1.5 text-[var(--text-muted)] transition hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)] disabled:opacity-50"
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
