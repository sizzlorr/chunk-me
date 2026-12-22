import { useEffect, useMemo, useState } from "react";
import { apiClient } from "../../api/client";
import type {
  ArenaMode,
  ArenaRunRead,
  ArenaStreamRequest,
  DocumentSummary,
  ModelCatalogItem,
  SidePipelineConfig,
} from "../../api/types";
import { getIndexDisplayName } from "../../utils/format";
import { createSideConfig } from "../../utils/pipelineConfig";
import { resolveModelDisplay } from "./ModelSelect";

export function useArenaConfig(
  selectedDocument: DocumentSummary | null,
  sharedDocInstructions = ""
) {
  const [models, setModels] = useState<ModelCatalogItem[]>([]);
  const [mode, setMode] = useState<ArenaMode>("model_comparison");
  const [indexAId, setIndexAId] = useState("");
  const [indexBId, setIndexBId] = useState("");
  const [modelA, setModelA] = useState("");
  const [modelB, setModelB] = useState("");
  const [judgeModel, setJudgeModel] = useState("gemini-3.5-flash-lite");
  const [runEval, setRunEval] = useState(true);
  const [configA, setConfigA] = useState<SidePipelineConfig>(() => createSideConfig());
  const [configB, setConfigB] = useState<SidePipelineConfig>(() => createSideConfig());

  const readyIndexes = useMemo(
    () => (selectedDocument?.indexes ?? []).filter((idx) => idx.status === "ready"),
    [selectedDocument]
  );

  // Clear per-side custom instruction overrides when switching documents so prompts never leak.
  const selectedDocumentId = selectedDocument?.id ?? null;
  useEffect(() => {
    setConfigA((prev) =>
      prev.custom_instructions ? { ...prev, custom_instructions: null } : prev
    );
    setConfigB((prev) =>
      prev.custom_instructions ? { ...prev, custom_instructions: null } : prev
    );
  }, [selectedDocumentId]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const catalog = await apiClient.listModels();
        if (cancelled) {
          return;
        }
        setModels(catalog);
        const available = catalog.filter((m) => m.available);
        const first = available[0] ?? catalog[0];
        const second = available[1] ?? available[0] ?? catalog[1] ?? catalog[0];
        if (first) {
          setModelA((prev) => prev || first.id);
        }
        if (second) {
          setModelB((prev) => prev || second.id);
        }
        const preferredJudge = available.find((m) => m.id === "gemini-3.5-flash-lite") ?? first;
        if (preferredJudge) {
          setJudgeModel((prev) =>
            catalog.some((m) => m.id === prev && m.available) ? prev : preferredJudge.id
          );
        }
      } catch {
        // non-fatal; surfaced when user tries to run
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (readyIndexes.length === 0) {
      if (indexAId !== "") setIndexAId("");
      if (indexBId !== "") setIndexBId("");
      return;
    }

    const nextA = readyIndexes.some((idx) => idx.id === indexAId) ? indexAId : readyIndexes[0].id;

    if (mode === "strategy_comparison") {
      if (readyIndexes.length < 2) {
        setMode("model_comparison");
        if (nextA !== indexAId) setIndexAId(nextA);
        if (nextA !== indexBId) setIndexBId(nextA);
        return;
      }
      const nextB =
        readyIndexes.some((idx) => idx.id === indexBId) && indexBId !== nextA
          ? indexBId
          : (readyIndexes.find((idx) => idx.id !== nextA)?.id ?? nextA);
      if (nextA !== indexAId) setIndexAId(nextA);
      if (nextB !== indexBId) setIndexBId(nextB);
      return;
    }

    if (nextA !== indexAId) setIndexAId(nextA);
    if (nextA !== indexBId) setIndexBId(nextA);
  }, [indexAId, indexBId, mode, readyIndexes]);

  function handleModeChange(nextMode: ArenaMode) {
    const availableModels = models.filter((m) => m.available);

    switch (nextMode) {
      case "model_comparison": {
        setMode("model_comparison");
        setIndexBId(indexAId);
        setConfigB({ ...configA });
        if (modelA && modelB === modelA) {
          const alt = availableModels.find((m) => m.id !== modelA);
          if (alt) setModelB(alt.id);
        }
        break;
      }
      case "strategy_comparison": {
        if (readyIndexes.length < 2) return;
        setMode("strategy_comparison");
        setModelB(modelA);
        setConfigB({ ...configA });
        if (!indexBId || indexBId === indexAId) {
          const altIndex = readyIndexes.find((idx) => idx.id !== indexAId)?.id ?? indexAId;
          setIndexBId(altIndex);
        }
        break;
      }
      case "ablation": {
        setMode("ablation");
        setIndexBId(indexAId);
        setModelB(modelA);
        break;
      }
    }
  }

  const isConfigValid =
    Boolean(indexAId && modelA) &&
    (mode === "model_comparison"
      ? Boolean(modelB)
      : mode === "strategy_comparison"
        ? Boolean(indexBId) && indexAId !== indexBId
        : true);

  function buildArenaRequest(trimmedQuery: string): ArenaStreamRequest | null {
    if (!selectedDocument || !isConfigValid) {
      return null;
    }
    const effectiveIndexBId =
      mode === "model_comparison" ? null : mode === "ablation" ? indexAId : indexBId;
    const effectiveModelB = mode === "model_comparison" ? modelB : modelA;
    const effectiveConfigB = mode === "ablation" ? configB : configA;
    const trimmedShared = sharedDocInstructions.trim();
    return {
      document_id: selectedDocument.id,
      mode,
      query: trimmedQuery,
      index_a_id: indexAId,
      index_b_id: effectiveIndexBId,
      model_a: modelA,
      model_b: effectiveModelB,
      top_k: configA.top_k,
      use_reranker: configA.use_reranker,
      rrf_k: configA.rrf_k,
      temperature: configA.temperature,
      run_eval: runEval,
      custom_instructions: trimmedShared || null,
      config_a: configA,
      config_b: effectiveConfigB,
      judge_model: judgeModel || null,
    };
  }

  const sideALabel =
    mode === "strategy_comparison"
      ? getIndexDisplayName(
          readyIndexes.find((idx) => idx.id === indexAId),
          "Side A"
        )
      : resolveModelDisplay(modelA, models).label;
  const sideBLabel =
    mode === "strategy_comparison"
      ? getIndexDisplayName(
          readyIndexes.find((idx) => idx.id === indexBId),
          "Side B"
        )
      : mode === "ablation"
        ? `${resolveModelDisplay(modelA, models).label} (B)`
        : resolveModelDisplay(modelB, models).label;

  function applyRunConfig(run: ArenaRunRead) {
    const availableModels = models.filter((m) => m.available);
    const fallbackModel = availableModels[0]?.id ?? models[0]?.id ?? "";
    const isModelUsable = (modelId: string) =>
      models.length === 0 || availableModels.some((m) => m.id === modelId);

    const resolvedIndexA = readyIndexes.some((idx) => idx.id === run.index_a_id)
      ? run.index_a_id
      : (readyIndexes[0]?.id ?? "");

    let nextMode: ArenaMode = run.mode;
    let resolvedIndexB = resolvedIndexA;
    if (run.mode === "strategy_comparison") {
      if (readyIndexes.length >= 2) {
        resolvedIndexB =
          run.index_b_id &&
          run.index_b_id !== resolvedIndexA &&
          readyIndexes.some((idx) => idx.id === run.index_b_id)
            ? run.index_b_id
            : (readyIndexes.find((idx) => idx.id !== resolvedIndexA)?.id ?? resolvedIndexA);
      } else {
        nextMode = "model_comparison";
        resolvedIndexB = resolvedIndexA;
      }
    }

    const resolvedModelA = isModelUsable(run.model_a) ? run.model_a : fallbackModel;
    const resolvedModelB =
      nextMode === "model_comparison"
        ? isModelUsable(run.model_b)
          ? run.model_b
          : fallbackModel
        : resolvedModelA;

    const rawConfigA = createSideConfig(run.config_a ?? undefined);
    const rawConfigB =
      nextMode === "ablation"
        ? createSideConfig((run.config_b ?? run.config_a) ?? undefined)
        : { ...rawConfigA };
    const sharedTrimmed = sharedDocInstructions.trim();
    const resolveRestoredSide = (side: SidePipelineConfig): SidePipelineConfig => {
      if (nextMode !== "ablation") {
        return { ...side, custom_instructions: null };
      }
      const prompt = (side.custom_instructions ?? "").trim();
      const shouldClear = !(side.use_custom_instructions ?? true) || prompt === sharedTrimmed;
      return shouldClear ? { ...side, custom_instructions: null } : side;
    };
    const nextConfigA = resolveRestoredSide(rawConfigA);
    const nextConfigB = resolveRestoredSide(rawConfigB);

    setMode(nextMode);
    setIndexAId(resolvedIndexA);
    setIndexBId(resolvedIndexB);
    if (resolvedModelA) {
      setModelA(resolvedModelA);
    }
    if (resolvedModelB) {
      setModelB(resolvedModelB);
    }
    setConfigA(nextConfigA);
    setConfigB(nextConfigB);

    const runJudgeModel = run.eval_result?.judge_model;
    if (runJudgeModel && isModelUsable(runJudgeModel)) {
      setJudgeModel(runJudgeModel);
    }
  }

  return {
    models,
    mode,
    indexAId,
    setIndexAId,
    indexBId,
    setIndexBId,
    modelA,
    setModelA,
    modelB,
    setModelB,
    judgeModel,
    setJudgeModel,
    runEval,
    setRunEval,
    configA,
    setConfigA,
    configB,
    setConfigB,
    readyIndexes,
    handleModeChange,
    applyRunConfig,
    isConfigValid,
    buildArenaRequest,
    sideALabel,
    sideBLabel,
  };
}
