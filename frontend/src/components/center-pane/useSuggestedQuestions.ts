import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiClient } from "../../api/client";
import type { QuestionCategory, SuggestQuestionsResponse } from "../../api/types";

export function formatQuestionCategory(category: QuestionCategory): {
  label: string;
  classes: string;
} {
  switch (category) {
    case "fact_lookup":
      return {
        label: "Fact",
        classes: "border-cyan-500/35 bg-cyan-500/15 text-cyan-200",
      };
    case "multi_chunk_synthesis":
      return {
        label: "Synthesis",
        classes: "border-indigo-500/35 bg-indigo-500/15 text-indigo-200",
      };
    case "tail_retrieval":
      return {
        label: "Tail",
        classes: "border-emerald-500/35 bg-emerald-500/15 text-emerald-200",
      };
    case "comparison":
      return {
        label: "Compare",
        classes: "border-violet-500/35 bg-violet-500/15 text-violet-200",
      };
    case "abstention_probe":
      return {
        label: "Abstention",
        classes: "border-amber-500/40 bg-amber-500/15 text-amber-200",
      };
  }
}

export function useSuggestedQuestions(selectedDocumentId: string | null) {
  const [suggestionsByDoc, setSuggestionsByDoc] = useState<
    Record<string, SuggestQuestionsResponse>
  >({});
  const [suggestionsOpen, setSuggestionsOpen] = useState(false);
  const [suggestLoading, setSuggestLoading] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);
  const activeDocIdRef = useRef<string | null>(selectedDocumentId);
  activeDocIdRef.current = selectedDocumentId;

  useEffect(() => {
    setSuggestionsOpen(false);
    setSuggestError(null);
  }, [selectedDocumentId]);

  const fetchSuggestions = useCallback(
    async (forceRefresh = false): Promise<SuggestQuestionsResponse | null> => {
      if (!selectedDocumentId) {
        return null;
      }
      const existing = suggestionsByDoc[selectedDocumentId];
      if (existing && !forceRefresh) {
        setSuggestionsOpen(true);
        setSuggestError(null);
        return existing;
      }
      setSuggestLoading(true);
      setSuggestError(null);
      try {
        const res = await apiClient.suggestQuestions(selectedDocumentId, { forceRefresh });
        if (activeDocIdRef.current !== selectedDocumentId) {
          return null;
        }
        setSuggestionsByDoc((prev) => ({ ...prev, [selectedDocumentId]: res }));
        setSuggestionsOpen(true);
        return res;
      } catch (err) {
        if (activeDocIdRef.current === selectedDocumentId) {
          setSuggestError(
            err instanceof ApiError ? err.detail : "Failed to generate suggested questions."
          );
        }
        return null;
      } finally {
        if (activeDocIdRef.current === selectedDocumentId) {
          setSuggestLoading(false);
        }
      }
    },
    [selectedDocumentId, suggestionsByDoc]
  );

  const activeSuggestions = selectedDocumentId
    ? (suggestionsByDoc[selectedDocumentId] ?? null)
    : null;

  return {
    activeSuggestions,
    suggestionsOpen,
    setSuggestionsOpen,
    suggestLoading,
    suggestError,
    setSuggestError,
    fetchSuggestions,
  };
}
