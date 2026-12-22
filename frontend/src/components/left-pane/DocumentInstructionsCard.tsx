import {
  AlertTriangle,
  Check,
  ChevronDown,
  Loader2,
  RotateCcw,
  ScrollText,
  Trash2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type { DocumentSummary } from "../../api/types";
import {
  GROUNDING_WARNING_HINT,
  INSTRUCTION_PRESETS,
  MAX_CUSTOM_INSTRUCTIONS_CHARS,
  clearDemoInstructions,
  loadDemoInstructions,
  saveDemoInstructions,
} from "../../utils/docInstructions";

interface DocumentInstructionsCardProps {
  document: DocumentSummary;
  onUpdated: (doc: DocumentSummary) => void;
  onDemoInstructionsChange?: () => void;
}

export function DocumentInstructionsCard({
  document,
  onUpdated,
  onDemoInstructionsChange,
}: DocumentInstructionsCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [draft, setDraft] = useState("");
  const [savedValue, setSavedValue] = useState("");
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const initial = document.is_demo
      ? loadDemoInstructions(document.id)
      : (document.custom_instructions ?? "");
    setDraft(initial);
    setSavedValue(initial.trim());
    setError(null);
    setJustSaved(false);
  }, [document.id, document.is_demo, document.custom_instructions]);

  const trimmedDraft = draft.trim();
  const isDirty = trimmedDraft !== savedValue;
  const isActive = savedValue.length > 0;

  async function handleSave() {
    setError(null);
    setJustSaved(false);
    const nextVal = trimmedDraft || null;
    if (document.is_demo) {
      saveDemoInstructions(document.id, trimmedDraft);
      setSavedValue(trimmedDraft);
      setDraft(trimmedDraft);
      setJustSaved(true);
      onDemoInstructionsChange?.();
      return;
    }
    setSaving(true);
    try {
      const updated = await apiClient.updateDocumentInstructions(document.id, nextVal);
      const persisted = (updated.custom_instructions ?? "").trim();
      setSavedValue(persisted);
      setDraft(persisted);
      setJustSaved(true);
      onUpdated(updated);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to save document instructions."
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleClearOrReset() {
    setError(null);
    setJustSaved(false);
    if (document.is_demo) {
      clearDemoInstructions(document.id);
      setDraft("");
      setSavedValue("");
      onDemoInstructionsChange?.();
      return;
    }
    setSaving(true);
    try {
      const updated = await apiClient.updateDocumentInstructions(document.id, null);
      setDraft("");
      setSavedValue("");
      onUpdated(updated);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to clear document instructions."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="rounded-xl border border-slate-800/90 bg-slate-900/50">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left transition hover:bg-slate-900/80"
      >
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
          <ScrollText className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
          <span className="truncate text-xs font-semibold uppercase tracking-wider text-slate-300">
            Document Instructions
          </span>
          {isActive && (
            <span className="rounded-full bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-cyan-200">
              Active · {savedValue.length}c
            </span>
          )}
          {document.is_demo && isActive && (
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-200">
              Session-only (Demo doc)
            </span>
          )}
        </div>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-200 ${
            expanded ? "" : "-rotate-90"
          }`}
        />
      </button>

      {expanded && (
        <div className="space-y-2.5 border-t border-slate-800/80 p-3 text-xs">
          <p className="leading-relaxed text-slate-400">
            Persistent domain rules and formatting constraints applied to Arena generation &amp;
            Judge grading without altering retrieval queries.
          </p>

          <div className="flex flex-wrap gap-1.5">
            {INSTRUCTION_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                disabled={saving}
                onClick={() => {
                  setDraft(preset.text);
                  setJustSaved(false);
                }}
                className="rounded-lg border border-slate-700/80 bg-slate-950/70 px-2 py-1 text-[11px] font-medium text-slate-300 transition hover:border-cyan-500/50 hover:text-cyan-200 disabled:opacity-50"
              >
                {preset.label}
              </button>
            ))}
          </div>

          <div className="space-y-1">
            <textarea
              rows={4}
              maxLength={MAX_CUSTOM_INSTRUCTIONS_CHARS}
              disabled={saving}
              value={draft}
              onChange={(event) => {
                setDraft(event.target.value);
                setJustSaved(false);
              }}
              placeholder="e.g. Answer with concise executive bullets and preserve exact register addresses."
              aria-label="Document custom instructions"
              className="w-full resize-y rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs leading-relaxed text-slate-100 placeholder:text-slate-500 focus:border-cyan-400/70 focus:outline-none disabled:opacity-50"
            />
            <div className="flex items-center justify-between text-[10px] text-slate-500">
              <span>
                {document.is_demo
                  ? "Stored locally in this browser session (read-only demo doc)."
                  : "Saved on this document in PostgreSQL."}
              </span>
              <span className="font-mono tabular-nums">
                {draft.length}/{MAX_CUSTOM_INSTRUCTIONS_CHARS}
              </span>
            </div>
          </div>

          <div className="flex items-start gap-1.5 rounded-lg border border-amber-500/25 bg-amber-950/20 px-2.5 py-2 text-[11px] leading-snug text-amber-200/90">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
            <span>{GROUNDING_WARNING_HINT}</span>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-200">
              {error}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-0.5">
            <button
              type="button"
              disabled={saving || (!isActive && !draft)}
              onClick={() => void handleClearOrReset()}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950/70 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-rose-500/40 hover:text-rose-200 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {document.is_demo ? (
                <>
                  <RotateCcw className="h-3 w-3" />
                  <span>Reset</span>
                </>
              ) : (
                <>
                  <Trash2 className="h-3 w-3" />
                  <span>Clear</span>
                </>
              )}
            </button>

            <button
              type="button"
              disabled={saving || !isDirty}
              onClick={() => void handleSave()}
              className="inline-flex items-center gap-1 rounded-lg bg-cyan-500 px-3 py-1 text-[11px] font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {saving ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : justSaved && !isDirty ? (
                <Check className="h-3 w-3" />
              ) : null}
              <span>{saving ? "Saving..." : justSaved && !isDirty ? "Saved" : "Save"}</span>
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
