import { Check, Copy, Download, FileJson2, Plus, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { ArenaRunRead, ArenaSide, RetrievedChunk } from "../../api/types";
import { copyText } from "../ui/CopyButton";

interface ExportEvalModalProps {
  run: ArenaRunRead;
  documentFilename: string;
  onClose: () => void;
}

const STOPWORDS = new Set([
  "the",
  "and",
  "for",
  "with",
  "that",
  "this",
  "from",
  "what",
  "when",
  "where",
  "which",
  "how",
  "why",
  "are",
  "was",
  "were",
  "does",
  "did",
  "into",
  "about",
  "your",
]);

function buildEvalIdSlug(filename: string, query: string): string {
  const stem = filename
    .replace(/\.[^/.]+$/, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .split("_")
    .filter(Boolean)
    .slice(0, 2)
    .join("_");

  const queryTokens = query
    .toLowerCase()
    .replace(/[^a-z0-9\s]+/g, " ")
    .split(/\s+/)
    .filter((tok) => tok.length >= 2 && !STOPWORDS.has(tok))
    .slice(0, 4);

  const combined = [stem || "doc", ...queryTokens].join("_");
  return combined.slice(0, 64).replace(/_+$/g, "") || "eval_case";
}

function stripInlineCitations(text: string): string {
  return text
    .replace(/\s*\[\d{1,3}(?:\s*[,;]\s*\d{1,3})*\]/g, "")
    .replace(/[ \t]+([.,;:!?])/g, "$1")
    .trim();
}

function extractFactSuggestions(
  chunks: RetrievedChunk[],
  validIndices: number[]
): string[] {
  const orderedChunks =
    validIndices.length > 0
      ? validIndices
          .map((idx) => chunks[idx - 1])
          .filter((chunk): chunk is RetrievedChunk => Boolean(chunk))
      : chunks.slice(0, 3);

  const suggestions: string[] = [];
  const seen = new Set<string>();

  const pushUnique = (raw: string) => {
    const clean = raw.replace(/\s+/g, " ").trim();
    if (clean.length < 4 || clean.length > 90) {
      return;
    }
    const key = clean.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      suggestions.push(clean);
    }
  };

  for (const chunk of orderedChunks) {
    if (chunk.section_path) {
      const leaf = chunk.section_path.split(">").pop()?.trim() ?? "";
      if (leaf) {
        pushUnique(leaf);
      }
    }
    const baseText = (chunk.matched_excerpt ?? chunk.content).trim();
    const firstSentence = baseText.split(/(?<=[.!?])\s+|\n+/)[0] ?? "";
    if (firstSentence) {
      pushUnique(
        firstSentence.length > 85 ? `${firstSentence.slice(0, 82).trimEnd()}...` : firstSentence
      );
    }
    if (suggestions.length >= 6) {
      break;
    }
  }

  return suggestions.slice(0, 6);
}

export function ExportEvalModal({
  run,
  documentFilename,
  onClose,
}: ExportEvalModalProps) {
  const defaultSide: ArenaSide = run.eval_result?.winner === "b" ? "b" : "a";
  const [selectedSide, setSelectedSide] = useState<ArenaSide>(defaultSide);
  const [stripCitations, setStripCitations] = useState(true);
  const [evalId, setEvalId] = useState(() => buildEvalIdSlug(documentFilename, run.query));
  const [filename, setFilename] = useState(documentFilename);
  const [expectedOutput, setExpectedOutput] = useState(() => {
    const raw = defaultSide === "b" ? run.response_b : run.response_a;
    return stripInlineCitations(raw);
  });
  const [expectedFacts, setExpectedFacts] = useState<string[]>([]);
  const [factDraft, setFactDraft] = useState("");
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, [onClose]);

  const activeSnapshot =
    selectedSide === "b" && run.retrieval_b ? run.retrieval_b : run.retrieval_a;
  const activeCitedIndices =
    selectedSide === "b"
      ? (run.eval_result?.side_b.citation_check.valid_indices ?? [])
      : (run.eval_result?.side_a.citation_check.valid_indices ?? []);

  const factSuggestions = useMemo(
    () => extractFactSuggestions(activeSnapshot.chunks, activeCitedIndices),
    [activeCitedIndices, activeSnapshot.chunks]
  );

  function handleSideChange(side: ArenaSide, nextStrip = stripCitations) {
    setSelectedSide(side);
    const raw = side === "b" ? run.response_b : run.response_a;
    setExpectedOutput(nextStrip ? stripInlineCitations(raw) : raw.trim());
  }

  function handleStripToggle(checked: boolean) {
    setStripCitations(checked);
    const raw = selectedSide === "b" ? run.response_b : run.response_a;
    setExpectedOutput(checked ? stripInlineCitations(raw) : raw.trim());
  }

  function addFact(value: string) {
    const clean = value.trim();
    if (!clean) {
      return;
    }
    setExpectedFacts((prev) =>
      prev.some((item) => item.toLowerCase() === clean.toLowerCase()) ? prev : [...prev, clean]
    );
  }

  const evalPayload = useMemo(() => {
    const instA = (run.config_a?.use_custom_instructions ?? true)
      ? (run.config_a?.custom_instructions ?? "").trim()
      : "";
    const instB = (run.config_b?.use_custom_instructions ?? true)
      ? (run.config_b?.custom_instructions ?? "").trim()
      : "";
    const instructionsFields =
      instA && instB && instA === instB
        ? { custom_instructions: instA }
        : instA || instB
          ? {
              ...(instA ? { custom_instructions_a: instA } : {}),
              ...(instB ? { custom_instructions_b: instB } : {}),
            }
          : {};
    return {
      id: evalId.trim() || "eval_case",
      filename: filename.trim() || documentFilename,
      query: run.query,
      expected_output: expectedOutput.trim(),
      expected_facts: expectedFacts,
      ...instructionsFields,
    };
  }, [
    documentFilename,
    evalId,
    expectedFacts,
    expectedOutput,
    filename,
    run.config_a?.custom_instructions,
    run.config_a?.use_custom_instructions,
    run.config_b?.custom_instructions,
    run.config_b?.use_custom_instructions,
    run.query,
  ]);

  const formattedJson = useMemo(() => JSON.stringify(evalPayload, null, 2), [evalPayload]);

  async function handleCopyJson() {
    const ok = await copyText(formattedJson);
    if (!ok) {
      return;
    }
    setCopied(true);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopied(false);
      copyTimerRef.current = null;
    }, 1500);
  }

  function handleDownloadJson() {
    const safeSlug = (evalId.trim() || "eval_case").replace(/[^a-zA-Z0-9_-]+/g, "_");
    const blob = new Blob([`${formattedJson}\n`], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${safeSlug}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  if (typeof document === "undefined") {
    return null;
  }

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Export Golden Evaluation Case"
      onClick={(event) => {
        event.stopPropagation();
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-[2px]"
    >
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-pane)] shadow-[var(--shadow-floating)]">
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] px-5 py-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <FileJson2 className="h-4 w-4 text-[var(--accent-primary)]" />
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Export Golden Evaluation Case
            </h2>
            <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5 font-mono text-[11px] text-[var(--text-muted)]">
              tests/evals/golden_dataset.json
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close export modal"
            className="cursor-pointer rounded-lg p-1 text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-[var(--text-secondary)]">
              <span className="font-medium text-[var(--text-primary)]">Case ID</span>
              <input
                type="text"
                value={evalId}
                onChange={(event) => setEvalId(event.target.value)}
                className="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 font-mono text-xs text-[var(--text-primary)] focus:border-[var(--border-strong)] focus:outline-none"
              />
            </label>
            <label className="space-y-1 text-[var(--text-secondary)]">
              <span className="font-medium text-[var(--text-primary)]">Document Filename</span>
              <input
                type="text"
                value={filename}
                onChange={(event) => setFilename(event.target.value)}
                className="h-8 w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 font-mono text-xs text-[var(--text-primary)] focus:border-[var(--border-strong)] focus:outline-none"
              />
            </label>
          </div>

          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-[var(--text-primary)]">
                Expected Output (seed from Arena side)
              </span>
              <div className="flex flex-wrap items-center gap-3">
                <label className="inline-flex w-fit cursor-pointer select-none items-center gap-1.5 text-[var(--text-secondary)]">
                  <input
                    type="checkbox"
                    checked={stripCitations}
                    onChange={(event) => handleStripToggle(event.target.checked)}
                    className="rounded border-[var(--border-strong)] bg-[var(--bg-surface)] accent-[var(--accent-primary)]"
                  />
                  <span>Strip [n] citations</span>
                </label>

                <div className="inline-flex rounded-lg bg-[var(--bg-surface-elevated)] p-0.5">
                  <button
                    type="button"
                    onClick={() => handleSideChange("a")}
                    className={`cursor-pointer rounded-md px-2.5 py-0.5 font-medium transition ${
                      selectedSide === "a"
                        ? "bg-[var(--side-a-soft)] text-[var(--side-a)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    Side A{run.eval_result?.winner === "a" ? " (Winner)" : ""}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSideChange("b")}
                    className={`cursor-pointer rounded-md px-2.5 py-0.5 font-medium transition ${
                      selectedSide === "b"
                        ? "bg-[var(--side-b-soft)] text-[var(--side-b)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    Side B{run.eval_result?.winner === "b" ? " (Winner)" : ""}
                  </button>
                </div>
              </div>
            </div>

            <textarea
              rows={4}
              value={expectedOutput}
              onChange={(event) => setExpectedOutput(event.target.value)}
              className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5 text-xs leading-relaxed text-[var(--text-primary)] focus:border-[var(--border-strong)] focus:outline-none"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-medium text-[var(--text-primary)]">
                Expected Facts ({expectedFacts.length})
              </span>
            </div>

            <div className="flex gap-2">
              <input
                type="text"
                value={factDraft}
                onChange={(event) => setFactDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    addFact(factDraft);
                    setFactDraft("");
                  }
                }}
                placeholder="Add an atomic required fact (Enter to add)..."
                className="h-8 flex-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--border-strong)] focus:outline-none"
              />
              <button
                type="button"
                onClick={() => {
                  addFact(factDraft);
                  setFactDraft("");
                }}
                className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg bg-[var(--accent-soft)] px-3 font-medium text-[var(--accent-primary)] transition hover:opacity-85"
              >
                <Plus className="h-3.5 w-3.5" />
                <span>Add</span>
              </button>
            </div>

            {expectedFacts.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {expectedFacts.map((fact) => (
                  <span
                    key={fact}
                    className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-[var(--status-success-soft)] px-2.5 py-1 text-[11px] text-[var(--status-success)]"
                  >
                    <span className="truncate">{fact}</span>
                    <button
                      type="button"
                      aria-label={`Remove fact ${fact}`}
                      onClick={() =>
                        setExpectedFacts((prev) => prev.filter((item) => item !== fact))
                      }
                      className="shrink-0 cursor-pointer opacity-80 hover:opacity-100"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            {factSuggestions.length > 0 && (
              <div className="space-y-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2.5">
                <div className="flex items-center gap-1 text-[11px] font-medium text-[var(--text-secondary)]">
                  <Sparkles className="h-3 w-3 text-[var(--status-warning)]" />
                  <span>Suggested from cited chunks (click to insert):</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {factSuggestions.map((chip) => {
                    const alreadyAdded = expectedFacts.some(
                      (item) => item.toLowerCase() === chip.toLowerCase()
                    );
                    return (
                      <button
                        key={chip}
                        type="button"
                        disabled={alreadyAdded}
                        onClick={() => addFact(chip)}
                        className="max-w-full cursor-pointer truncate rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-0.5 text-left text-[11px] text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:text-[var(--text-primary)] disabled:cursor-default disabled:opacity-40"
                      >
                        + {chip}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          <div className="space-y-1.5">
            <span className="font-medium text-[var(--text-primary)]">JSON Preview</span>
            <pre className="max-h-52 overflow-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--code-bg)] p-3 font-mono text-[11px] leading-relaxed text-[var(--text-primary)]">
              {formattedJson}
            </pre>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-3">
          <button
            type="button"
            onClick={() => void handleCopyJson()}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-[var(--status-success)]" />
                <span className="text-[var(--status-success)]">Copied!</span>
              </>
            ) : (
              <>
                <Copy className="h-3.5 w-3.5" />
                <span>Copy JSON</span>
              </>
            )}
          </button>
          <button
            type="button"
            onClick={handleDownloadJson}
            className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-[var(--accent-primary)] px-3 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Download .json</span>
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}
