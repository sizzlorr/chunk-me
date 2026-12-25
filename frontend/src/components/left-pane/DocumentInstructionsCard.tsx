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
    <section className="overflow-hidden rounded-2xl bg-[var(--bg-surface)]">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-2.5 text-left transition hover:bg-[var(--bg-hover)]"
      >
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
          <ScrollText className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
          <span className="truncate text-[13px] font-medium text-[var(--text-secondary)]">
            Document instructions
          </span>
          {isActive && (
            <span className="rounded-full bg-[var(--accent-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--accent-primary)]">
              Active · <span className="font-mono tabular-nums">{savedValue.length}c</span>
            </span>
          )}
          {document.is_demo && isActive && (
            <span className="rounded-full bg-[var(--status-warning-soft)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-warning)]">
              Session-only (Demo doc)
            </span>
          )}
        </div>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[var(--text-muted)] transition-transform duration-200 ${
            expanded ? "" : "-rotate-90"
          }`}
        />
      </button>

      {expanded && (
        <div className="space-y-2.5 border-t border-[var(--border-subtle)] p-3 text-xs">
          <p className="leading-relaxed text-[var(--text-muted)]">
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
                className="cursor-pointer rounded-full bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-50"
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
              className="w-full resize-y rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-2 text-xs leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none disabled:opacity-50"
            />
            <div className="flex items-center justify-between text-[10px] text-[var(--text-muted)]">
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

          <div className="flex items-start gap-1.5 rounded-xl bg-[var(--status-warning-soft)] px-2.5 py-2 text-[11px] leading-snug text-[var(--text-secondary)]">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--status-warning)]" />
            <span>{GROUNDING_WARNING_HINT}</span>
          </div>

          {error && (
            <div className="rounded-xl bg-[var(--status-danger-soft)] px-2.5 py-1.5 text-[11px] text-[var(--status-danger)]">
              {error}
            </div>
          )}

          <div className="flex items-center justify-between gap-2 pt-0.5">
            <button
              type="button"
              disabled={saving || (!isActive && !draft)}
              onClick={() => void handleClearOrReset()}
              className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-[var(--bg-surface-elevated)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition hover:bg-[var(--status-danger-soft)] hover:text-[var(--status-danger)] disabled:cursor-not-allowed disabled:opacity-40"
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
              className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-[var(--accent-primary)] px-3 py-1 text-[11px] font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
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
