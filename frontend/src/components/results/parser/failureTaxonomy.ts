import type {
  FailureBucketName,
  FailureTaxonomyCounts,
  FailureTaxonomySummary,
  RetrievedChunk,
} from "../../../api/types";
import type { ParsedArenaResultRun } from "./types";

function chunkMatchesGroundTruth(
  chunk: RetrievedChunk,
  expectedPages: number[],
  expectedFacts: string[]
): boolean {
  if (
    expectedPages.length > 0 &&
    chunk.page_number !== null &&
    expectedPages.includes(chunk.page_number)
  ) {
    return true;
  }
  if (expectedFacts.length > 0) {
    const lowered = chunk.content.toLowerCase();
    return expectedFacts.some(
      (fact) => fact.trim() && lowered.includes(fact.trim().toLowerCase())
    );
  }
  return false;
}

export function classifySideFailureClient(
  run: Omit<ParsedArenaResultRun, "failureA" | "failureB">,
  side: "a" | "b"
): FailureBucketName | null {
  const evalSide = side === "a" ? run.evalA : run.evalB;
  const metrics = side === "a" ? run.metricsA : run.metricsB;
  const retrieval = side === "a" ? run.retrievalA : (run.retrievalB ?? run.retrievalA);
  const isAbstention = run.isAbstentionProbe || run.rubric === "abstention";

  if (isAbstention) {
    if (!evalSide) {
      return metrics.error ? "abstention_error" : null;
    }
    const passed =
      evalSide.faithfulness >= 0.8 &&
      (run.rubric === "abstention" ? evalSide.answerRelevancy >= 0.8 : evalSide.abstained === true);
    return passed ? null : "abstention_error";
  }

  if (!evalSide) {
    return null;
  }

  const hasInvalidCit = evalSide.invalidIndices.length > 0;
  const falseAbstained = evalSide.abstained === true;
  const isFailure =
    evalSide.faithfulness < 0.7 ||
    evalSide.answerRelevancy < 0.7 ||
    hasInvalidCit ||
    falseAbstained;

  if (!isFailure) {
    return null;
  }

  const chunks = retrieval?.chunks ?? [];
  const nearMisses = retrieval?.near_miss_chunks ?? [];
  const rerankerEnabled = Boolean(retrieval?.telemetry.reranker_enabled);
  const topK = Math.max(chunks.length, 1);

  if (run.expectedPages.length > 0 || run.expectedFacts.length > 0) {
    const inChunks = chunks.some((c) =>
      chunkMatchesGroundTruth(c, run.expectedPages, run.expectedFacts)
    );
    const matchingNear = nearMisses.filter((c) =>
      chunkMatchesGroundTruth(c, run.expectedPages, run.expectedFacts)
    );
    if (!inChunks && matchingNear.length > 0) {
      if (rerankerEnabled && matchingNear.some((c) => c.raw_rank <= topK)) {
        return "reranker_demotion";
      }
      return "cutoff_miss";
    }
    if (!inChunks) {
      return "retrieval_or_chunking_miss";
    }
    if (falseAbstained) {
      return "abstention_error";
    }
    return "synthesis_or_citation_error";
  }

  if (falseAbstained) {
    if (rerankerEnabled && nearMisses.some((c) => c.raw_rank <= topK)) {
      return "reranker_demotion";
    }
    if (chunks.length === 0) {
      return "retrieval_or_chunking_miss";
    }
    return "abstention_error";
  }

  if (hasInvalidCit || (evalSide.faithfulness < 0.7 && evalSide.answerRelevancy >= 0.7)) {
    return "synthesis_or_citation_error";
  }

  if (evalSide.answerRelevancy < 0.7) {
    if (rerankerEnabled && nearMisses.some((c) => c.raw_rank <= topK)) {
      return "reranker_demotion";
    }
    if (nearMisses.some((c) => c.final_rank <= topK + 5)) {
      return "cutoff_miss";
    }
    if (evalSide.faithfulness >= 0.8 || chunks.length === 0) {
      return "retrieval_or_chunking_miss";
    }
  }

  return "synthesis_or_citation_error";
}

function emptyCounts(): FailureTaxonomyCounts {
  return {
    reranker_demotion: 0,
    cutoff_miss: 0,
    retrieval_or_chunking_miss: 0,
    synthesis_or_citation_error: 0,
    abstention_error: 0,
    total_failures: 0,
  };
}

export function computeFailureTaxonomyClient(runs: ParsedArenaResultRun[]): FailureTaxonomySummary {
  const sideA = emptyCounts();
  const sideB = emptyCounts();
  const combined = emptyCounts();

  for (const run of runs) {
    if (run.failureA) {
      sideA[run.failureA] += 1;
      sideA.total_failures += 1;
      combined[run.failureA] += 1;
      combined.total_failures += 1;
    }
    if (run.failureB) {
      sideB[run.failureB] += 1;
      sideB.total_failures += 1;
      combined[run.failureB] += 1;
      combined.total_failures += 1;
    }
  }

  return { side_a: sideA, side_b: sideB, combined };
}
