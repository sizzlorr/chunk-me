import { Activity, Columns2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  clearStoredAuth,
  loadStoredAuth,
  setUnauthorizedHandler,
  type StoredAuth,
} from "./api/client";
import { Header } from "./components/Header";
import { LoginGate } from "./components/LoginGate";
import { LeftPane } from "./components/left-pane/LeftPane";

export default function App() {
  const [auth, setAuth] = useState<StoredAuth | null>(() => loadStoredAuth());
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);

  const handleLogout = useCallback(() => {
    clearStoredAuth();
    setSelectedDocumentId(null);
    setAuth(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  if (!auth) {
    return <LoginGate onAuthenticated={setAuth} />;
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-950 text-slate-100">
      <Header role={auth.role} sessionId={auth.sessionId} onLogout={handleLogout} />

      <main className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[360px_minmax(0,1fr)_340px]">
        <div className="min-h-0 overflow-hidden">
          <LeftPane
            selectedDocumentId={selectedDocumentId}
            onSelectDocument={setSelectedDocumentId}
          />
        </div>

        <section className="flex min-h-0 flex-col items-center justify-center border-b border-slate-800/80 bg-slate-950 p-6 text-center lg:border-r lg:border-b-0">
          <div className="max-w-md space-y-3 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-6">
            <Columns2 className="mx-auto h-7 w-7 text-cyan-400/80" />
            <h2 className="text-sm font-semibold text-slate-200">
              Center Arena Pane (Milestone 5)
            </h2>
            <p className="text-xs leading-relaxed text-slate-400">
              Dual-mode Model A vs Model B and Strategy A vs Strategy B side-by-side streaming
              workbench will mount here next.
            </p>
            {selectedDocumentId && (
              <div className="inline-block rounded-full border border-slate-800 bg-slate-900 px-3 py-1 font-mono text-[11px] text-cyan-300">
                Active doc: {selectedDocumentId.slice(0, 8)}...
              </div>
            )}
          </div>
        </section>

        <section className="flex min-h-0 flex-col items-center justify-center bg-slate-950/70 p-6 text-center">
          <div className="max-w-xs space-y-3 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-6">
            <Activity className="mx-auto h-7 w-7 text-indigo-400/80" />
            <h2 className="text-sm font-semibold text-slate-200">
              Right Telemetry Pane (Milestone 6)
            </h2>
            <p className="text-xs leading-relaxed text-slate-400">
              Retrieval latency waterfalls, raw vs. FlashRank chunk inspector, and live LLM Judge
              evals will appear here.
            </p>
          </div>
        </section>
      </main>
    </div>
  );
}
