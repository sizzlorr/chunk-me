import { useCallback, useEffect, useState } from "react";
import {
  clearStoredAuth,
  loadStoredAuth,
  setUnauthorizedHandler,
  type StoredAuth,
} from "./api/client";
import type { ActiveCitationPreview, ArenaRunRead, DocumentSummary } from "./api/types";
import { Header } from "./components/Header";
import { LoginGate } from "./components/LoginGate";
import { CenterArenaPane } from "./components/center-pane/CenterArenaPane";
import { LeftPane } from "./components/left-pane/LeftPane";
import { RightTelemetryPane } from "./components/right-pane/RightTelemetryPane";

const LEFT_PANEL_STORAGE_KEY = "chunkme_left_panel_open";
const RIGHT_PANEL_STORAGE_KEY = "chunkme_right_panel_open";

function loadPanelOpen(key: string): boolean {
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
  return typeof window !== "undefined" ? window.innerWidth >= 1024 : true;
}

export default function App() {
  const [auth, setAuth] = useState<StoredAuth | null>(() => loadStoredAuth());
  const [leftOpen, setLeftOpen] = useState<boolean>(() => loadPanelOpen(LEFT_PANEL_STORAGE_KEY));
  const [rightOpen, setRightOpen] = useState<boolean>(() => loadPanelOpen(RIGHT_PANEL_STORAGE_KEY));
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);
  const [selectedDocument, setSelectedDocument] = useState<DocumentSummary | null>(null);
  const [arenaRuns, setArenaRuns] = useState<ArenaRunRead[]>([]);
  const [activeRun, setActiveRun] = useState<ArenaRunRead | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [citationPreview, setCitationPreview] = useState<ActiveCitationPreview | null>(null);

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

  const handleSelectCitation = useCallback((preview: ActiveCitationPreview | null) => {
    setCitationPreview(preview);
    if (preview) {
      setRightOpen(true);
    }
  }, []);

  const handleLogout = useCallback(() => {
    clearStoredAuth();
    setSelectedDocumentId(null);
    setSelectedDocument(null);
    setArenaRuns([]);
    setActiveRun(null);
    setEvaluating(false);
    setSelectedRunId(null);
    setCitationPreview(null);
    setAuth(null);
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
    setUnauthorizedHandler(handleLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  useEffect(() => {
    setCitationPreview(null);
    setSelectedRunId(null);
  }, [selectedDocumentId]);

  if (!auth) {
    return <LoginGate onAuthenticated={setAuth} />;
  }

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
        leftOpen={leftOpen}
        rightOpen={rightOpen}
        onToggleLeft={() => setLeftOpen((prev) => !prev)}
        onToggleRight={() => setRightOpen((prev) => !prev)}
        onLogout={handleLogout}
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
          className={`absolute inset-y-0 left-0 z-30 h-full w-[340px] max-w-[85vw] transition-[transform,width] duration-300 ease-out motion-reduce:transition-none lg:static lg:z-auto lg:max-w-none lg:shrink-0 lg:overflow-hidden ${
            leftOpen
              ? "translate-x-0 shadow-2xl lg:w-[350px] lg:shadow-none 2xl:w-[390px]"
              : "pointer-events-none -translate-x-full lg:w-0 lg:translate-x-0"
          }`}
        >
          <div
            className={`h-full w-[340px] max-w-[85vw] transition-transform duration-300 ease-out motion-reduce:transition-none lg:w-[350px] lg:max-w-none 2xl:w-[390px] ${
              leftOpen ? "translate-x-0" : "lg:-translate-x-full"
            }`}
          >
            <LeftPane
              selectedDocumentId={selectedDocumentId}
              onSelectDocument={setSelectedDocumentId}
              onDocumentChange={setSelectedDocument}
              onCollapse={() => setLeftOpen(false)}
            />
          </div>
        </div>

        <div className="min-h-0 min-w-0 flex-1 overflow-hidden">
          <CenterArenaPane
            selectedDocument={selectedDocument}
            selectedRunId={selectedRunId}
            onSelectRun={setSelectedRunId}
            onRunsChange={handleRunsChange}
            onSelectCitation={handleSelectCitation}
          />
        </div>

        <div
          aria-hidden={!rightOpen}
          className={`absolute inset-y-0 right-0 z-30 h-full w-[340px] max-w-[85vw] transition-[transform,width] duration-300 ease-out motion-reduce:transition-none lg:static lg:z-auto lg:max-w-none lg:shrink-0 lg:overflow-hidden ${
            rightOpen
              ? "translate-x-0 shadow-2xl lg:w-[340px] lg:shadow-none 2xl:w-[380px]"
              : "pointer-events-none translate-x-full lg:w-0 lg:translate-x-0"
          }`}
        >
          <div
            className={`h-full w-[340px] max-w-[85vw] transition-transform duration-300 ease-out motion-reduce:transition-none lg:w-[340px] lg:max-w-none 2xl:w-[380px] ${
              rightOpen ? "translate-x-0" : "lg:translate-x-full"
            }`}
          >
            <RightTelemetryPane
              selectedRun={selectedRun}
              runs={arenaRuns}
              evaluating={evaluating}
              highlightedCitation={citationPreview}
              onCollapse={() => setRightOpen(false)}
            />
          </div>
        </div>
      </main>
    </div>
  );
}
