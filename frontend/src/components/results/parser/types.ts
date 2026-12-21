import type {
  ArenaMode,
  EvalRubric,
  FailureBucketName,
  FailureTaxonomySummary,
  RetrievalSnapshot,
  SidePipelineConfig,
} from "../../../api/types";

export interface ParsedSideMetrics {
  model: string;
  ttftMs: number | null;
  totalMs: number;
  inputTokens: number;
  outputTokens: number;
  costUsd: number;
  error: string | null;
}

export interface ParsedSideEval {
  faithfulness: number;
  answerRelevancy: number;
  citationAccuracy: number;
  notes: string;
  totalCitations: number;
  invalidCitations: number;
  invalidIndices: number[];
  abstained: boolean | null;
}

export interface ParsedArenaResultRun {
  id: string;
  traceId: string;
  runId: string;
  startTime: string;
  endTime: string;
  totalSpanMs: number;
  query: string;
  mode: ArenaMode;
  rubric: EvalRubric;
  isAbstentionProbe: boolean;
  suiteKey: string;
  suiteLabel: string;
  retrievalMode: string;
  useReranker: boolean;
  topK: number;
  maxContextTokens: number | null;
  indexAId: string;
  indexBId: string;
  modelA: string;
  modelB: string;
  judgeModel: string;
  evalMs: number | null;
  usedFallback: boolean;
  winner: "a" | "b" | "tie" | null;
  reasoning: string;
  responseA: string;
  responseB: string;
  metricsA: ParsedSideMetrics;
  metricsB: ParsedSideMetrics;
  rerankCostUsdA: number;
  rerankCostUsdB: number;
  evalA: ParsedSideEval | null;
  evalB: ParsedSideEval | null;
  retrievalA: RetrievalSnapshot | null;
  retrievalB: RetrievalSnapshot | null;
  configA: SidePipelineConfig | null;
  configB: SidePipelineConfig | null;
  langfuseTraceUrl: string | null;
  category: string | null;
  expectedPages: number[];
  expectedFacts: string[];
  failureA: FailureBucketName | null;
  failureB: FailureBucketName | null;
}

export interface SuiteSummary {
  suiteKey: string;
  suiteLabel: string;
  retrievalMode: string;
  useReranker: boolean;
  topK: number;
  runsCount: number;
  answerableCount: number;
  abstentionCount: number;
  abstentionPassA: number;
  abstentionPassB: number;
  winsA: number;
  winsB: number;
  ties: number;
  avgFaithA: number | null;
  avgFaithB: number | null;
  avgRelA: number | null;
  avgRelB: number | null;
  avgCitA: number | null;
  avgCitB: number | null;
  avgCompositeA: number | null;
  avgCompositeB: number | null;
  avgTtftA: number | null;
  avgTtftB: number | null;
  avgTotalMsA: number;
  avgTotalMsB: number;
  avgEmbedMsA: number | null;
  avgEmbedMsB: number | null;
  avgDbSearchMsA: number | null;
  avgDbSearchMsB: number | null;
  avgRerankMsA: number | null;
  avgRerankMsB: number | null;
  avgGenTailMsA: number | null;
  avgGenTailMsB: number | null;
  avgInputTokensA: number;
  avgInputTokensB: number;
  totalCostUsdA: number;
  totalCostUsdB: number;
  totalCostUsd: number;
}

export interface ParsedResultsDataset {
  sourceLabel: string;
  runs: ParsedArenaResultRun[];
  suites: SuiteSummary[];
  defaultSideALabel: string;
  defaultSideBLabel: string;
  distinctQueries: string[];
  judgeModels: string[];
  modelsUsed: string[];
  timeRange: { start: string; end: string } | null;
  failureTaxonomy: FailureTaxonomySummary;
  hasRetrievalSnapshots: boolean;
}
