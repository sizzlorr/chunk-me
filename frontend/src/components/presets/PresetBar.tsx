import { BookmarkPlus, Check, ChevronDown, Loader2, Settings2, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { apiClient } from "../../api/client";
import type {
  ChunkingConfig,
  ChunkingPreset,
  ConfigPreset,
  ConfigPresetCreate,
  PipelinePreset,
  SessionRole,
  SidePipelineConfig,
} from "../../api/types";
import { ManagePresetsModal } from "./ManagePresetsModal";

interface BasePresetBarProps {
  presets: ConfigPreset[];
  authRole: SessionRole;
  label?: string;
  disabled?: boolean;
  onPresetsChanged: () => void;
}

interface ChunkingPresetBarProps extends BasePresetBarProps {
  kind: "chunking";
  currentConfig: ChunkingConfig;
  onApply: (preset: ChunkingPreset) => void;
}

interface PipelinePresetBarProps extends BasePresetBarProps {
  kind: "pipeline";
  currentConfig: SidePipelineConfig;
  onApply: (preset: PipelinePreset) => void;
}

type PresetBarProps = ChunkingPresetBarProps | PipelinePresetBarProps;

export function PresetBar(props: PresetBarProps) {
  const {
    kind,
    presets,
    currentConfig,
    authRole,
    label = "Presets",
    disabled = false,
    onPresetsChanged,
  } = props;
  const saveTitleId = useId();
  const [saveOpen, setSaveOpen] = useState(false);
  const [manageOpen, setManageOpen] = useState(false);
  const [appliedName, setAppliedName] = useState<string | null>(null);
  const appliedTimerRef = useRef<number | null>(null);

  const [overwriteId, setOverwriteId] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [isPublic, setIsPublic] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const scopedPresets = presets.filter((p) => p.kind === kind);
  const ownedPresets = scopedPresets.filter((p) => p.is_owner || authRole === "admin");
  const publicPresets = scopedPresets.filter((p) => p.is_public);
  const privatePresets = scopedPresets.filter((p) => !p.is_public);

  useEffect(() => {
    return () => {
      if (appliedTimerRef.current !== null) {
        window.clearTimeout(appliedTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!saveOpen) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !saving) {
        event.stopPropagation();
        setSaveOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [saveOpen, saving]);

  function openSaveDialog() {
    setOverwriteId("");
    setName("");
    setDescription("");
    setIsPublic(false);
    setSaveError(null);
    setSaveOpen(true);
  }

  function handleOverwriteChange(nextId: string) {
    setOverwriteId(nextId);
    const existing = ownedPresets.find((p) => p.id === nextId);
    if (existing) {
      setName(existing.name);
      setDescription(existing.description);
      setIsPublic(existing.is_public);
    } else {
      setName("");
      setDescription("");
      setIsPublic(false);
    }
  }

  async function handleSaveSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setSaveError("Preset name is required.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      if (overwriteId) {
        await apiClient.updatePreset(overwriteId, {
          name: trimmed,
          description: description.trim(),
          config: currentConfig,
          ...(authRole === "admin" ? { is_public: isPublic } : {}),
        });
      } else {
        const body: ConfigPresetCreate =
          props.kind === "chunking"
            ? {
                kind: "chunking",
                name: trimmed,
                description: description.trim(),
                is_public: authRole === "admin" ? isPublic : false,
                config: props.currentConfig,
              }
            : {
                kind: "pipeline",
                name: trimmed,
                description: description.trim(),
                is_public: authRole === "admin" ? isPublic : false,
                config: props.currentConfig,
              };
        await apiClient.createPreset(body);
      }
      setSaveOpen(false);
      onPresetsChanged();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save preset.");
    } finally {
      setSaving(false);
    }
  }

  function triggerApply(preset: ConfigPreset) {
    if (disabled) {
      return;
    }
    if (props.kind === "chunking" && preset.kind === "chunking") {
      props.onApply(preset);
    } else if (props.kind === "pipeline" && preset.kind === "pipeline") {
      props.onApply(preset);
    } else {
      return;
    }
    setAppliedName(preset.name);
    if (appliedTimerRef.current !== null) {
      window.clearTimeout(appliedTimerRef.current);
    }
    appliedTimerRef.current = window.setTimeout(() => {
      setAppliedName(null);
      appliedTimerRef.current = null;
    }, 2000);
  }

  function handleSelectPreset(presetId: string) {
    const found = scopedPresets.find((p) => p.id === presetId);
    if (found) {
      triggerApply(found);
    }
  }

  const kindLabel = kind === "chunking" ? "Chunking" : "Pipeline";
  const accessibleLabel = label.toLowerCase();

  return (
    <div className="space-y-1.5 rounded-lg border border-slate-800/90 bg-slate-950/60 p-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-[10px] font-semibold uppercase tracking-wider text-slate-400">
            {label}
          </span>
          {appliedName && (
            <span
              role="status"
              className="inline-flex min-w-0 items-center gap-1 truncate rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300"
            >
              <Check className="h-2.5 w-2.5 shrink-0" />
              <span className="truncate">Applied</span>
            </span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            disabled={disabled}
            onClick={openSaveDialog}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-cyan-500/35 bg-cyan-500/10 px-2 py-1 text-[11px] font-medium text-cyan-200 transition hover:bg-cyan-500/20 disabled:cursor-not-allowed disabled:opacity-50"
            title={`Save current ${kindLabel.toLowerCase()} config as preset`}
            aria-label={`Save ${accessibleLabel}`}
          >
            <BookmarkPlus className="h-3 w-3" />
            <span>Save</span>
          </button>

          <button
            type="button"
            onClick={() => setManageOpen(true)}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] font-medium text-slate-300 transition hover:border-slate-600 hover:text-white"
            title={`Manage ${kindLabel.toLowerCase()} presets`}
            aria-label={`Manage ${accessibleLabel}`}
          >
            <Settings2 className="h-3 w-3" />
            <span>Manage</span>
          </button>
        </div>
      </div>

      <div className="relative">
        <select
          value=""
          disabled={disabled}
          aria-label={`Apply ${accessibleLabel}`}
          onChange={(e) => handleSelectPreset(e.target.value)}
          className="h-8 w-full appearance-none rounded-lg border border-slate-800 bg-slate-900 pl-2.5 pr-7 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50"
        >
          <option value="">
            {scopedPresets.length === 0 ? "No presets saved" : "Apply preset..."}
          </option>
          {publicPresets.length > 0 && (
            <optgroup label="Public">
              {publicPresets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </optgroup>
          )}
          {privatePresets.length > 0 && (
            <optgroup label="Private">
              {privatePresets.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </optgroup>
          )}
        </select>
        <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
      </div>

      {saveOpen &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby={saveTitleId}
            onClick={() => {
              if (!saving) {
                setSaveOpen(false);
              }
            }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
          >
            <div
              onClick={(e) => e.stopPropagation()}
              className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-2xl"
            >
              <div className="mb-3 flex items-center justify-between gap-2">
                <div>
                  <h2 id={saveTitleId} className="text-sm font-bold text-slate-100">
                    Save {kindLabel} Preset
                  </h2>
                  <p className="text-xs text-slate-400">
                    Reusable across any document (does not bind to a specific index)
                  </p>
                </div>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => setSaveOpen(false)}
                  className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 disabled:opacity-50"
                  aria-label="Close save preset modal"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <form onSubmit={(e) => void handleSaveSubmit(e)} className="space-y-3">
                {saveError && (
                  <div
                    role="alert"
                    className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200"
                  >
                    {saveError}
                  </div>
                )}

                {ownedPresets.length > 0 && (
                  <label className="block space-y-1 text-xs">
                    <span className="font-medium text-slate-300">Action</span>
                    <select
                      value={overwriteId}
                      onChange={(e) => handleOverwriteChange(e.target.value)}
                      className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
                    >
                      <option value="">Create new preset</option>
                      {ownedPresets.map((p) => (
                        <option key={p.id} value={p.id}>
                          Update existing: {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}

                <label className="block space-y-1 text-xs">
                  <span className="font-medium text-slate-300">Preset Name</span>
                  <input
                    type="text"
                    required
                    maxLength={120}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder={
                      kind === "chunking"
                        ? "e.g., Technical PDF 800/100"
                        : "e.g., Hybrid + FlashRank"
                    }
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                  />
                </label>

                <label className="block space-y-1 text-xs">
                  <span className="font-medium text-slate-300">
                    Description <span className="text-slate-500">(optional)</span>
                  </span>
                  <input
                    type="text"
                    maxLength={500}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Short note on when to use this config"
                    className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none"
                  />
                </label>

                {authRole === "admin" && (
                  <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                    <input
                      type="checkbox"
                      checked={isPublic}
                      onChange={(e) => setIsPublic(e.target.checked)}
                      className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                    />
                    <span>Public / Global (visible to all sessions)</span>
                  </label>
                )}

                <div className="flex items-center justify-end gap-2 pt-1">
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => setSaveOpen(false)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:text-white disabled:opacity-50"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={saving || !name.trim()}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                  >
                    {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    <span>{overwriteId ? "Update Preset" : "Save Preset"}</span>
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body
        )}

      <ManagePresetsModal
        open={manageOpen}
        kind={kind}
        presets={scopedPresets}
        authRole={authRole}
        applyDisabled={disabled}
        onClose={() => setManageOpen(false)}
        onApply={triggerApply}
        onChanged={onPresetsChanged}
      />
    </div>
  );
}
