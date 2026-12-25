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
        classes: "border-[var(--border-subtle)] bg-[var(--side-a-soft)] text-[var(--side-a)]",
      };
    case "multi_chunk_synthesis":
      return {
        label: "Synthesis",
        classes: "border-[var(--border-subtle)] bg-[var(--side-b-soft)] text-[var(--side-b)]",
      };
    case "tail_retrieval":
      return {
        label: "Tail",
        classes:
          "border-[var(--border-subtle)] bg-[var(--status-success-soft)] text-[var(--status-success)]",
      };
    case "comparison":
      return {
        label: "Compare",
        classes:
          "border-[var(--border-subtle)] bg-[var(--accent-soft)] text-[var(--accent-primary)]",
      };
    case "abstention_probe":
      return {
        label: "Abstention",
        classes:
          "border-[var(--border-subtle)] bg-[var(--status-warning-soft)] text-[var(--status-warning)]",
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
