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

export default function App() {
  const [auth, setAuth] = useState<StoredAuth | null>(() => loadStoredAuth());
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);
  const [selectedDocument, setSelectedDocument] = useState<DocumentSummary | null>(null);
  const [arenaRuns, setArenaRuns] = useState<ArenaRunRead[]>([]);
  const [activeRun, setActiveRun] = useState<ArenaRunRead | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [citationPreview, setCitationPreview] = useState<ActiveCitationPreview | null>(null);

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
      <Header role={auth.role} sessionId={auth.sessionId} onLogout={handleLogout} />

      <main className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[350px_minmax(0,1fr)_340px] 2xl:grid-cols-[390px_minmax(0,1fr)_380px]">
        <div className="min-h-0 overflow-hidden">
          <LeftPane
            selectedDocumentId={selectedDocumentId}
            onSelectDocument={setSelectedDocumentId}
            onDocumentChange={setSelectedDocument}
          />
        </div>

        <div className="min-h-0 overflow-hidden">
          <CenterArenaPane
            selectedDocument={selectedDocument}
            selectedRunId={selectedRunId}
            onSelectRun={setSelectedRunId}
            onRunsChange={handleRunsChange}
            onSelectCitation={setCitationPreview}
          />
        </div>

        <div className="min-h-0 overflow-hidden">
          <RightTelemetryPane
            selectedRun={selectedRun}
            runs={arenaRuns}
            evaluating={evaluating}
            highlightedCitation={citationPreview}
          />
        </div>
      </main>
    </div>
  );
}
