import { Check, Copy, Download, FileJson2, Plus, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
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
    run.config_b?.custom_instructions,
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

  return (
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-sm"
    >
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <FileJson2 className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-semibold text-slate-100">
              Export Golden Evaluation Case
            </h2>
            <span className="rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-slate-400">
              tests/evals/golden_dataset.json
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close export modal"
            className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-5 text-xs">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-slate-400">
              <span className="font-medium text-slate-300">Case ID</span>
              <input
                type="text"
                value={evalId}
                onChange={(event) => setEvalId(event.target.value)}
                className="h-8 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </label>
            <label className="space-y-1 text-slate-400">
              <span className="font-medium text-slate-300">Document Filename</span>
              <input
                type="text"
                value={filename}
                onChange={(event) => setFilename(event.target.value)}
                className="h-8 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </label>
          </div>

          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-slate-300">
                Expected Output (seed from Arena side)
              </span>
              <div className="flex flex-wrap items-center gap-3">
                <label className="inline-flex w-fit cursor-pointer select-none items-center gap-1.5 text-slate-300">
                  <input
                    type="checkbox"
                    checked={stripCitations}
                    onChange={(event) => handleStripToggle(event.target.checked)}
                    className="rounded border-slate-700 bg-slate-950 text-cyan-500 focus:ring-cyan-500"
                  />
                  <span>Strip [n] citations</span>
                </label>

                <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5">
                  <button
                    type="button"
                    onClick={() => handleSideChange("a")}
                    className={`rounded-md px-2.5 py-0.5 font-medium transition ${
                      selectedSide === "a"
                        ? "bg-cyan-500/20 text-cyan-200"
                        : "text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    Side A{run.eval_result?.winner === "a" ? " (Winner)" : ""}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSideChange("b")}
                    className={`rounded-md px-2.5 py-0.5 font-medium transition ${
                      selectedSide === "b"
                        ? "bg-indigo-500/20 text-indigo-200"
                        : "text-slate-400 hover:text-slate-200"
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
              className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2.5 text-xs leading-relaxed text-slate-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-medium text-slate-300">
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
                className="h-8 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={() => {
                  addFact(factDraft);
                  setFactDraft("");
                }}
                className="inline-flex h-8 items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 font-medium text-cyan-200 transition hover:bg-cyan-500/25"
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
                    className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-950/35 px-2.5 py-1 text-[11px] text-emerald-200"
                  >
                    <span className="truncate">{fact}</span>
                    <button
                      type="button"
                      aria-label={`Remove fact ${fact}`}
                      onClick={() =>
                        setExpectedFacts((prev) => prev.filter((item) => item !== fact))
                      }
                      className="shrink-0 text-emerald-300/80 hover:text-white"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            {factSuggestions.length > 0 && (
              <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/60 p-2.5">
                <div className="flex items-center gap-1 text-[11px] font-medium text-slate-400">
                  <Sparkles className="h-3 w-3 text-amber-400" />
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
                        className="max-w-full truncate rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 text-left text-[11px] text-slate-300 transition hover:border-cyan-500/45 hover:text-cyan-200 disabled:cursor-default disabled:opacity-40"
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
            <span className="font-medium text-slate-300">JSON Preview</span>
            <pre className="max-h-52 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-cyan-100">
              {formattedJson}
            </pre>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-800 bg-slate-950/60 px-5 py-3">
          <button
            type="button"
            onClick={() => void handleCopyJson()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-cyan-500/45 hover:text-cyan-200"
          >
            {copied ? (
              <>
                <Check className="h-3.5 w-3.5 text-emerald-400" />
                <span className="text-emerald-300">Copied!</span>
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
            className="inline-flex items-center gap-1.5 rounded-lg border border-transparent bg-cyan-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-cyan-400"
          >
            <Download className="h-3.5 w-3.5" />
            <span>Download .json</span>
          </button>
        </div>
      </div>
    </div>
  );
}
