import type { DocumentSummary, SidePipelineConfig } from "../api/types";

export const MAX_CUSTOM_INSTRUCTIONS_CHARS = 2000;

export const GROUNDING_WARNING_HINT =
  "Strict formatting overrides (e.g., raw JSON output or suppressing citations) can reduce inline [n] citation accuracy on lightweight models. Grounding rules always take precedence.";

export interface InstructionPreset {
  id: string;
  label: string;
  text: string;
}

export const INSTRUCTION_PRESETS: readonly InstructionPreset[] = [
  {
    id: "executive_bullets",
    label: "Executive Bullets",
    text: "Respond with a 1-sentence bottom-line summary followed by at most 5 concise bullet points highlighting key metrics, risks, and decisions.",
  },
  {
    id: "code_first",
    label: "Code-First",
    text: "Lead with exact CLI commands, configuration flags, API endpoints, or code snippets from the context before brief explanatory notes.",
  },
  {
    id: "glossary_acronyms",
    label: "Glossary / Acronyms",
    text: "Define domain acronyms and technical terms on first use using only definitions present in the document, and preserve exact identifiers.",
  },
  {
    id: "pinout_spec_table",
    label: "Pinout / Spec Table",
    text: "Extract hardware pins, register addresses, electrical limits, and key parameters into a concise Markdown table with exact values and units.",
  },
];

function demoStorageKey(documentId: string): string {
  return `chunkme_demo_instructions_${documentId}`;
}

export function loadDemoInstructions(documentId: string): string {
  try {
    return window.localStorage.getItem(demoStorageKey(documentId)) ?? "";
  } catch {
    return "";
  }
}

export function saveDemoInstructions(documentId: string, value: string): void {
  try {
    const trimmed = value.trim();
    if (trimmed) {
      window.localStorage.setItem(demoStorageKey(documentId), trimmed);
    } else {
      window.localStorage.removeItem(demoStorageKey(documentId));
    }
  } catch {
    // Ignore storage write failures in sandboxed iframes.
  }
}

export function clearDemoInstructions(documentId: string): void {
  try {
    window.localStorage.removeItem(demoStorageKey(documentId));
  } catch {
    // Ignore storage removal failures in sandboxed iframes.
  }
}

export function getEffectiveDocumentInstructions(doc: DocumentSummary | null): string {
  if (!doc) {
    return "";
  }
  if (doc.is_demo) {
    return loadDemoInstructions(doc.id).trim();
  }
  return (doc.custom_instructions ?? "").trim();
}

export function resolveSideInstructions(
  sideCfg: SidePipelineConfig | null | undefined,
  sharedInstructions: string | null | undefined
): string | null {
  if (!sideCfg || !(sideCfg.use_custom_instructions ?? true)) {
    return null;
  }
  const override = (sideCfg.custom_instructions ?? "").trim();
  if (override) {
    return override;
  }
  const shared = (sharedInstructions ?? "").trim();
  return shared || null;
}

export interface RunInstructionsBadge {
  label: string;
  tooltip: string;
}

function truncatePreview(text: string, maxLen = 160): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 3).trimEnd()}...` : clean;
}

export function describeRunInstructionsBadge(
  configA: SidePipelineConfig | null | undefined,
  configB: SidePipelineConfig | null | undefined
): RunInstructionsBadge | null {
  const a = (configA?.use_custom_instructions ?? true)
    ? (configA?.custom_instructions ?? "").trim()
    : "";
  const b = (configB?.use_custom_instructions ?? true)
    ? (configB?.custom_instructions ?? "").trim()
    : "";
  if (!a && !b) {
    return null;
  }
  if (a && !b) {
    return {
      label: "Doc Rules: A only",
      tooltip: `Side A: ${truncatePreview(a)}\nSide B: Off`,
    };
  }
  if (!a && b) {
    return {
      label: "Doc Rules: B only",
      tooltip: `Side A: Off\nSide B: ${truncatePreview(b)}`,
    };
  }
  if (a !== b) {
    return {
      label: "Prompt A vs B",
      tooltip: `Side A: ${truncatePreview(a)}\nSide B: ${truncatePreview(b)}`,
    };
  }
  return {
    label: "Doc Rules",
    tooltip: `Shared Doc Rules: ${truncatePreview(a)}`,
  };
}

const REDUNDANT_DOC_RULES_PILLS = new Set([
  "Prompt A vs B",
  "Doc Rules ON vs OFF",
  "Doc Rules OFF vs ON",
]);

export function omitRedundantDocRulePills(
  pills: string[],
  hasDocRulesBadge: boolean
): string[] {
  return hasDocRulesBadge ? pills.filter((p) => !REDUNDANT_DOC_RULES_PILLS.has(p)) : pills;
}
