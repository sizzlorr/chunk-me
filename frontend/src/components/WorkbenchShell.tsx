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
  isVisible?: boolean;
  onLogout: () => void;
  onOpenResults: () => void;
  onOpenResultReport?: (idOrSlug: string) => void;
}

export function WorkbenchShell({
  auth,
  isVisible = true,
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
  const [documentsLoading, setDocumentsLoading] = useState(true);
  const [arenaRuns, setArenaRuns] = useState<ArenaRunRead[]>([]);
  const [activeRun, setActiveRun] = useState<ArenaRunRead | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [citationPreview, setCitationPreview] = useState<ActiveCitationPreview | null>(null);
  const [arenaDrawer, setArenaDrawer] = useState<ArenaOpenDrawer>("none");
  const [presets, setPresets] = useState<ConfigPreset[]>([]);
  const [demoInstructionsVersion, setDemoInstructionsVersion] = useState(0);

  useEffect(() => {
    if (!isVisible) {
      setArenaDrawer("none");
    }
  }, [isVisible]);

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
    <div className="flex h-screen flex-col overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Header
        role={auth.role}
        sessionId={auth.sessionId}
        onLogout={onLogout}
        onOpenResults={onOpenResults}
      />

      <main className="relative flex min-h-0 flex-1 overflow-hidden lg:px-2 lg:pb-2">
        {(leftOpen || rightOpen) && (
          <div
            aria-hidden="true"
            onClick={() => {
              setLeftOpen(false);
              setRightOpen(false);
            }}
            className="absolute inset-0 z-20 bg-[var(--bg-scrim)] backdrop-blur-[1px] lg:hidden"
          />
        )}

        <div
          aria-hidden={!leftOpen}
          inert={!leftOpen}
          className={`absolute inset-y-0 left-0 z-30 h-full w-[276px] max-w-[85vw] transition-[transform,width,margin] duration-300 ease-out motion-reduce:transition-none lg:static lg:z-auto lg:max-w-none lg:shrink-0 lg:overflow-hidden ${
            leftOpen
              ? "translate-x-0 [box-shadow:var(--shadow-floating)] lg:mr-2 lg:w-[276px] lg:[box-shadow:none] xl:w-[300px] 2xl:w-[336px]"
              : "pointer-events-none -translate-x-full lg:mr-0 lg:w-0 lg:translate-x-0"
          }`}
        >
          <div
            className={`relative h-full w-[276px] max-w-[85vw] transition-transform duration-300 ease-out motion-reduce:transition-none lg:w-[276px] lg:max-w-none lg:overflow-hidden lg:rounded-[20px] lg:border lg:border-[var(--border-subtle)] lg:bg-[var(--bg-pane)] lg:[box-shadow:var(--shadow-pane)] xl:w-[300px] 2xl:w-[336px] ${
              leftOpen ? "translate-x-0" : "lg:-translate-x-full"
            }`}
          >
            <LeftPane
              isVisible={isVisible}
              selectedDocumentId={selectedDocumentId}
              onSelectDocument={setSelectedDocumentId}
              onDocumentChange={setSelectedDocument}
              onLoadingChange={setDocumentsLoading}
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
                className="absolute inset-0 z-40 bg-[var(--bg-scrim)] backdrop-blur-[2px] lg:rounded-[20px]"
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
                  className="flex cursor-pointer items-center justify-center rounded-r-xl border border-l-0 border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-0.5 py-4 text-[var(--text-muted)] transition-all duration-200 hover:bg-[var(--bg-hover)] hover:px-1 hover:text-[var(--text-primary)] [box-shadow:var(--shadow-pane)]"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </Tooltip>
            </div>
          )}

          <CenterArenaPane
            isVisible={isVisible}
            documentsLoading={documentsLoading}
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
                  className="flex cursor-pointer items-center justify-center rounded-l-xl border border-r-0 border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-0.5 py-4 text-[var(--text-muted)] transition-all duration-200 hover:bg-[var(--bg-hover)] hover:px-1 hover:text-[var(--text-primary)] [box-shadow:var(--shadow-pane)]"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
              </Tooltip>
            </div>
          )}
        </div>

        <div
          aria-hidden={!rightOpen}
          inert={!rightOpen}
          className={`absolute inset-y-0 right-0 z-30 h-full w-[288px] max-w-[85vw] transition-[transform,width,margin] duration-300 ease-out motion-reduce:transition-none lg:static lg:z-auto lg:max-w-none lg:shrink-0 lg:overflow-hidden ${
            rightOpen
              ? "translate-x-0 [box-shadow:var(--shadow-floating)] lg:ml-2 lg:w-[288px] lg:[box-shadow:none] xl:w-[312px] 2xl:w-[340px]"
              : "pointer-events-none translate-x-full lg:ml-0 lg:w-0 lg:translate-x-0"
          }`}
        >
          <div
            className={`relative h-full w-[288px] max-w-[85vw] transition-transform duration-300 ease-out motion-reduce:transition-none lg:w-[288px] lg:max-w-none lg:overflow-hidden lg:rounded-[20px] lg:border lg:border-[var(--border-subtle)] lg:bg-[var(--bg-pane)] lg:[box-shadow:var(--shadow-pane)] xl:w-[312px] 2xl:w-[340px] ${
              rightOpen ? "translate-x-0" : "lg:translate-x-full"
            }`}
          >
            <RightTelemetryPane
              isVisible={isVisible}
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
                className="absolute inset-0 z-40 bg-[var(--bg-scrim)] backdrop-blur-[2px] lg:rounded-[20px]"
              />
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
