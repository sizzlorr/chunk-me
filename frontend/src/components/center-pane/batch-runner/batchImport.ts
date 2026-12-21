import type { ArenaRunRead } from "../../../api/types";

export const MAX_BATCH_QUERIES = 10;

export type BatchRunnerStatus = "idle" | "running" | "paused" | "completed";
export type BatchItemStatus = "pending" | "running" | "done" | "skipped" | "paused";
export type BatchPacingSeconds = 0 | 3 | 6;

export interface BatchQueueItem {
  id: string;
  query: string;
  expectedFacts: string[];
  expectAbstention?: boolean;
  status: BatchItemStatus;
  run?: ArenaRunRead;
  error?: string;
}

export function makeBatchItem(
  query: string,
  expectedFacts: string[] = [],
  expectAbstention = false
): BatchQueueItem {
  return {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    query: query.trim(),
    expectedFacts,
    expectAbstention,
    status: "pending",
  };
}

function normalizeFacts(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw
    .map((entry) => (typeof entry === "string" ? entry.trim() : ""))
    .filter((entry) => entry.length > 0);
}

interface RawJsonCase {
  query: string;
  filename?: string;
  expectedFacts: string[];
  expectAbstention: boolean;
}

function extractRawCases(parsed: unknown): RawJsonCase[] {
  const entries = Array.isArray(parsed)
    ? parsed
    : parsed && typeof parsed === "object"
      ? [parsed]
      : [];
  const extracted: RawJsonCase[] = [];

  for (const entry of entries) {
    if (typeof entry === "string") {
      const q = entry.trim();
      if (q) {
        extracted.push({ query: q, expectedFacts: [], expectAbstention: false });
      }
      continue;
    }
    if (entry && typeof entry === "object") {
      const record = entry as Record<string, unknown>;
      const rawQuery = typeof record.query === "string" ? record.query.trim() : "";
      if (!rawQuery) {
        continue;
      }
      const rawFilename =
        typeof record.filename === "string" ? record.filename.trim() : undefined;
      extracted.push({
        query: rawQuery,
        filename: rawFilename,
        expectedFacts: normalizeFacts(record.expected_facts),
        expectAbstention:
          record.expect_abstention === true || record.category === "abstention_probe",
      });
    }
  }
  return extracted;
}

export function parseBatchJsonImport(
  rawText: string,
  activeFilename: string
): { items: BatchQueueItem[]; notice: string | null } {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    throw new Error(
      "Invalid JSON file. Expected an array of eval cases or a single exported case."
    );
  }

  const allCases = extractRawCases(parsed);
  if (allCases.length === 0) {
    throw new Error("No valid query items found in the imported JSON.");
  }

  const activeLower = activeFilename.trim().toLowerCase();
  const hasFilenameTags = allCases.some((c) => Boolean(c.filename));
  let filtered = allCases;
  let notice: string | null = null;

  if (hasFilenameTags && activeLower) {
    const matching = allCases.filter((c) => (c.filename ?? "").toLowerCase() === activeLower);
    if (matching.length > 0) {
      filtered = matching;
      const skippedCount = allCases.length - matching.length;
      if (skippedCount > 0) {
        notice = `Loaded ${Math.min(matching.length, MAX_BATCH_QUERIES)} case(s) for ${activeFilename} (skipped ${skippedCount} from other documents).`;
      }
    } else {
      notice = `No cases matched "${activeFilename}" — loaded ${Math.min(allCases.length, MAX_BATCH_QUERIES)} query(ies) anyway.`;
    }
  }

  const truncated = filtered.length > MAX_BATCH_QUERIES;
  const capped = filtered.slice(0, MAX_BATCH_QUERIES);
  if (truncated) {
    notice = `${notice ? `${notice} ` : ""}Capped at ${MAX_BATCH_QUERIES} queries per batch.`;
  }

  return {
    items: capped.map((c) => makeBatchItem(c.query, c.expectedFacts, c.expectAbstention)),
    notice,
  };
}

export function parseBatchLines(
  raw: string,
  existingItems: BatchQueueItem[]
): { nextKey: string; items: BatchQueueItem[] } {
  const parsedLines = raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(0, MAX_BATCH_QUERIES)
    .map((line) => {
      const match = line.match(/^(.*?)\s*\[abstention\]\s*$/i);
      if (match && match[1].trim()) {
        return { query: match[1].trim(), taggedAbstention: true };
      }
      return { query: line, taggedAbstention: false };
    });

  const nextKey = parsedLines.map((entry) => entry.query).join("\n");
  const existingFactsByQuery = new Map<string, string[]>();
  const existingAbstentionByQuery = new Map<string, boolean>();
  for (const prev of existingItems) {
    const key = prev.query.toLowerCase();
    if (prev.expectedFacts.length > 0) {
      existingFactsByQuery.set(key, prev.expectedFacts);
    }
    if (prev.expectAbstention) {
      existingAbstentionByQuery.set(key, true);
    }
  }

  const items = parsedLines.map(({ query, taggedAbstention }) => {
    const key = query.toLowerCase();
    return makeBatchItem(
      query,
      existingFactsByQuery.get(key) ?? [],
      taggedAbstention || (existingAbstentionByQuery.get(key) ?? false)
    );
  });

  return { nextKey, items };
}
