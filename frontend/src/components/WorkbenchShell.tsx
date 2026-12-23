import { ChevronLeft, ChevronRight } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiClient, type StoredAuth } from "../api/client";
import type {
  ActiveCitationPreview,
  ArenaRunRead,
  ConfigPreset,
  DocumentSummary,
} from "../api/types";
import { getIndexDisplayName } from "../utils/format";
import { Header } from "./Header";
import { CenterArenaPane, type ArenaOpenDrawer } from "./center-pane/CenterArenaPane";
import { LeftPane } from "./left-pane/LeftPane";
import { RightTelemetryPane } from "./right-pane/RightTelemetryPane";
import { Tooltip } from "./ui/Tooltip";

const LEFT_PANEL_STORAGE_KEY = "chunkme_left_panel_open";
const RIGHT_PANEL_STORAGE_KEY = "chunkme_right_panel_open";
const SELECTED_DOC_STORAGE_KEY = "chunkme_selected_document_id";

function loadSelectedDocumentId(): string | null {
  try {
    return window.localStorage.getItem(SELECTED_DOC_STORAGE_KEY) || null;
  } catch {
    return null;
  }
}

function loadPanelOpen(key: string, defaultMinWidth: number): boolean {
  try {
    const saved = window.localStorage.getItem(key);
    if (saved === "true") {
      return true;
    }
    if (saved === "false") {
      return false;
    }
  } catch {
    // Ignore storage read failures (e.g. sandboxed iframe privacy settings).
  }
  return typeof window !== "undefined" ? window.innerWidth >= defaultMinWidth : true;
}

interface WorkbenchShellProps {
  auth: StoredAuth;
  onLogout: () => void;
  onOpenResults: () => void;
  onOpenResultReport?: (idOrSlug: string) => void;
}

export function WorkbenchShell({
  auth,
  onLogout,
  onOpenResults,
  onOpenResultReport,
}: WorkbenchShellProps) {
  const [leftOpen, setLeftOpen] = useState<boolean>(() =>
    loadPanelOpen(LEFT_PANEL_STORAGE_KEY, 1024)
  );
  const [rightOpen, setRightOpen] = useState<boolean>(() =>
    loadPanelOpen(RIGHT_PANEL_STORAGE_KEY, 1280)
  );
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(() =>
    loadSelectedDocumentId()
  );
  const [selectedDocument, setSelectedDocument] = useState<DocumentSummary | null>(null);
  const [arenaRuns, setArenaRuns] = useState<ArenaRunRead[]>([]);
  const [activeRun, setActiveRun] = useState<ArenaRunRead | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [citationPreview, setCitationPreview] = useState<ActiveCitationPreview | null>(null);
  const [arenaDrawer, setArenaDrawer] = useState<ArenaOpenDrawer>("none");
  const [presets, setPresets] = useState<ConfigPreset[]>([]);
  const [demoInstructionsVersion, setDemoInstructionsVersion] = useState(0);

  const refreshPresets = useCallback(async () => {
    try {
      const list = await apiClient.listPresets();
      setPresets(list);
    } catch {
      // Keep existing presets visible on transient errors.
    }
  }, []);

  useEffect(() => {
    void refreshPresets();
  }, [refreshPresets]);

  const chunkingPresets = useMemo(
    () => presets.filter((preset) => preset.kind === "chunking"),
    [presets]
  );
  const pipelinePresets = useMemo(
    () => presets.filter((preset) => preset.kind === "pipeline"),
    [presets]
  );
  const indexNameById = useMemo(() => {
    const map = new Map<string, string>();
    if (selectedDocument) {
      for (const idx of selectedDocument.indexes) {
        map.set(idx.id, getIndexDisplayName(idx));
      }
    }
    return map;
  }, [selectedDocument]);

  useEffect(() => {
    try {
      window.localStorage.setItem(LEFT_PANEL_STORAGE_KEY, String(leftOpen));
    } catch {
      // Ignore storage write failures.
    }
  }, [leftOpen]);

  useEffect(() => {
    try {
      window.localStorage.setItem(RIGHT_PANEL_STORAGE_KEY, String(rightOpen));
    } catch {
      // Ignore storage write failures.
    }
  }, [rightOpen]);

  useEffect(() => {
    try {
      if (selectedDocumentId) {
        window.localStorage.setItem(SELECTED_DOC_STORAGE_KEY, selectedDocumentId);
      } else {
        window.localStorage.removeItem(SELECTED_DOC_STORAGE_KEY);
      }
    } catch {
      // Ignore storage write failures.
    }
  }, [selectedDocumentId]);

  const handleSelectCitation = useCallback((preview: ActiveCitationPreview | null) => {
    setCitationPreview(preview);
    if (preview) {
      setRightOpen(true);
    }
  }, []);

  const handleRunsChange = useCallback(
    (runs: ArenaRunRead[], currentActive: ArenaRunRead | null, isEvaluating: boolean) => {
      setArenaRuns(runs);
      setActiveRun(currentActive);
      setEvaluating(isEvaluating);
    },
    []
  );

  useEffect(() => {
    setCitationPreview(null);
    setSelectedRunId(null);
  }, [selectedDocumentId]);

  const allVisibleRuns = activeRun ? [...arenaRuns, activeRun] : arenaRuns;
  const selectedRun =
    allVisibleRuns.find((run) => run.id === selectedRunId) ??
    allVisibleRuns[allVisibleRuns.length - 1] ??
    null;

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-950 text-slate-100">
      <Header
        role={auth.role}
        sessionId={auth.sessionId}
        onLogout={onLogout}
        onOpenResults={onOpenResults}
      />

      <main className="relative flex min-h-0 flex-1 overflow-hidden">
        {(leftOpen || rightOpen) && (
          <div
            aria-hidden="true"
            onClick={() => {
              setLeftOpen(false);
              setRightOpen(false);
            }}
            className="absolute inset-0 z-20 bg-slate-950/60 backdrop-blur-[1px] lg:hidden"
          />
        )}

        <div
          aria-hidden={!leftOpen}
          className={`absolute inset-y-0 left-0 z-30 h-full w-[300px] max-w-[85vw] transition-[transform,width] duration-300 ease-out motion-reduce:transition-none lg:static lg:z-auto lg:max-w-none lg:shrink-0 lg:overflow-hidden ${
            leftOpen
              ? "translate-x-0 shadow-2xl lg:w-[300px] lg:shadow-none xl:w-[312px] 2xl:w-[360px]"
              : "pointer-events-none -translate-x-full lg:w-0 lg:translate-x-0"
          }`}
        >
          <div
            className={`relative h-full w-[300px] max-w-[85vw] transition-transform duration-300 ease-out motion-reduce:transition-none lg:w-[300px] lg:max-w-none xl:w-[312px] 2xl:w-[360px] ${
              leftOpen ? "translate-x-0" : "lg:-translate-x-full"
            }`}
          >
            <LeftPane
              selectedDocumentId={selectedDocumentId}
              onSelectDocument={setSelectedDocumentId}
              onDocumentChange={setSelectedDocument}
              onDemoInstructionsChange={() => setDemoInstructionsVersion((v) => v + 1)}
              onCollapse={() => setLeftOpen(false)}
              chunkingPresets={chunkingPresets}
              authRole={auth.role}
              onPresetsChanged={() => void refreshPresets()}
            />
            {arenaDrawer !== "none" && (
              <div
                aria-hidden="true"
                onClick={() => setArenaDrawer("none")}
                className="absolute inset-0 z-40 bg-slate-950/60 backdrop-blur-[2px]"
              />
            )}
          </div>
        </div>

        <div className="relative z-10 min-h-0 min-w-0 flex-1 overflow-hidden lg:z-auto">
          {!leftOpen && arenaDrawer === "none" && (
            <div className="absolute left-0 top-1/2 z-30 -translate-y-1/2">
              <Tooltip
                align="left"
                position="top"
                focusable={false}
                content="Show Documents panel"
              >
                <button
                  type="button"
                  onClick={() => setLeftOpen(true)}
                  aria-label="Show Documents panel"
                  aria-expanded={false}
                  className="flex items-center justify-center rounded-r-lg border border-l-0 border-slate-700/75 bg-slate-900/90 px-0.5 py-4 text-slate-400 shadow-md backdrop-blur-sm transition-all duration-200 hover:border-cyan-500/60 hover:bg-slate-800 hover:px-1 hover:text-cyan-200"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </Tooltip>
            </div>
          )}

          <CenterArenaPane
            selectedDocument={selectedDocument}
            selectedRunId={selectedRunId}
            demoInstructionsVersion={demoInstructionsVersion}
            authRole={auth.role}
            pipelinePresets={pipelinePresets}
            onPresetsChanged={() => void refreshPresets()}
            indexNameById={indexNameById}
            openDrawer={arenaDrawer}
            onOpenDrawerChange={setArenaDrawer}
            onSelectRun={setSelectedRunId}
            onOpenTelemetry={() => setRightOpen(true)}
            onRunsChange={handleRunsChange}
            onSelectCitation={handleSelectCitation}
            onOpenResultReport={onOpenResultReport}
          />

          {!rightOpen && arenaDrawer === "none" && (
            <div className="absolute right-0 top-1/2 z-30 -translate-y-1/2">
              <Tooltip
                align="right"
                position="top"
                focusable={false}
                content="Show Telemetry & Evals panel"
              >
                <button
                  type="button"
                  onClick={() => setRightOpen(true)}
                  aria-label="Show Telemetry & Evals panel"
                  aria-expanded={false}
                  className="flex items-center justify-center rounded-l-lg border border-r-0 border-slate-700/75 bg-slate-900/90 px-0.5 py-4 text-slate-400 shadow-md backdrop-blur-sm transition-all duration-200 hover:border-indigo-500/60 hover:bg-slate-800 hover:px-1 hover:text-indigo-200"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
              </Tooltip>
            </div>
          )}
        </div>

        <div
          aria-hidden={!rightOpen}
          className={`absolute inset-y-0 right-0 z-30 h-full w-[308px] max-w-[85vw] transition-[transform,width] duration-300 ease-out motion-reduce:transition-none lg:static lg:z-auto lg:max-w-none lg:shrink-0 lg:overflow-hidden ${
            rightOpen
              ? "translate-x-0 shadow-2xl lg:w-[308px] lg:shadow-none xl:w-[320px] 2xl:w-[360px]"
              : "pointer-events-none translate-x-full lg:w-0 lg:translate-x-0"
          }`}
        >
          <div
            className={`relative h-full w-[308px] max-w-[85vw] transition-transform duration-300 ease-out motion-reduce:transition-none lg:w-[308px] lg:max-w-none xl:w-[320px] 2xl:w-[360px] ${
              rightOpen ? "translate-x-0" : "lg:translate-x-full"
            }`}
          >
            <RightTelemetryPane
              documentId={selectedDocumentId}
              selectedRun={selectedRun}
              runs={arenaRuns}
              indexes={selectedDocument?.indexes ?? []}
              evaluating={evaluating}
              highlightedCitation={citationPreview}
              indexNameById={indexNameById}
              onCollapse={() => setRightOpen(false)}
            />
            {arenaDrawer !== "none" && (
              <div
                aria-hidden="true"
                onClick={() => setArenaDrawer("none")}
                className="absolute inset-0 z-40 bg-slate-950/60 backdrop-blur-[2px]"
              />
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
