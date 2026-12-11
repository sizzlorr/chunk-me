import { Activity, BookOpen } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  clearStoredAuth,
  loadStoredAuth,
  setUnauthorizedHandler,
  type StoredAuth,
} from "./api/client";
import type { ActiveCitationPreview, DocumentSummary } from "./api/types";
import { Header } from "./components/Header";
import { LoginGate } from "./components/LoginGate";
import { CenterArenaPane } from "./components/center-pane/CenterArenaPane";
import { LeftPane } from "./components/left-pane/LeftPane";
import { Tooltip } from "./components/ui/Tooltip";

export default function App() {
  const [auth, setAuth] = useState<StoredAuth | null>(() => loadStoredAuth());
  const [selectedDocumentId, setSelectedDocumentId] = useState<string | null>(null);
  const [selectedDocument, setSelectedDocument] = useState<DocumentSummary | null>(null);
  const [citationPreview, setCitationPreview] = useState<ActiveCitationPreview | null>(null);

  const handleLogout = useCallback(() => {
    clearStoredAuth();
    setSelectedDocumentId(null);
    setSelectedDocument(null);
    setCitationPreview(null);
    setAuth(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  useEffect(() => {
    setCitationPreview(null);
  }, [selectedDocumentId]);

  if (!auth) {
    return <LoginGate onAuthenticated={setAuth} />;
  }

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
            onSelectCitation={setCitationPreview}
          />
        </div>

        <section className="flex min-h-0 flex-col bg-slate-950/70 p-4">
          <div className="mb-3 flex items-center gap-2 border-b border-slate-800/80 pb-3">
            <Activity className="h-4 w-4 text-indigo-400" />
            <div>
              <h2 className="text-[13px] font-semibold uppercase tracking-wider text-slate-200">
                Telemetry &amp; Evals
              </h2>
              <p className="text-xs text-slate-500">Full inspector arriving in Milestone 6</p>
            </div>
          </div>

          {citationPreview ? (
            <div className="space-y-2.5 rounded-xl border border-cyan-500/30 bg-slate-900/60 p-3.5 text-sm">
              <div className="flex items-center gap-1.5 text-sm font-semibold text-cyan-200">
                <BookOpen className="h-4 w-4 text-cyan-400" />
                <span>
                  Cited Chunk [{citationPreview.citationIndex}] · Side{" "}
                  {citationPreview.side.toUpperCase()}
                </span>
              </div>
              {citationPreview.chunk ? (
                <>
                  <div className="flex flex-wrap items-center gap-2 font-mono text-xs text-slate-400">
                    <Tooltip
                      align="left"
                      position="bottom"
                      content="Reciprocal Rank Fusion (RRF) score combining dense vector cosine similarity and sparse PostgreSQL BM25 full-text search."
                    >
                      <span className="cursor-help transition-colors hover:text-slate-200">
                        RRF {citationPreview.chunk.rrf_score.toFixed(4)}
                      </span>
                    </Tooltip>
                    {citationPreview.chunk.rerank_score !== null && (
                      <Tooltip
                        align="center"
                        position="bottom"
                        content="FlashRank MiniLM cross-encoder relevance score (higher means stronger query-to-chunk match)."
                      >
                        <span className="cursor-help transition-colors hover:text-slate-200">
                          · Rerank {citationPreview.chunk.rerank_score.toFixed(3)}
                        </span>
                      </Tooltip>
                    )}
                    {citationPreview.chunk.page_number !== null && (
                      <Tooltip
                        align="right"
                        position="bottom"
                        content="Source page number where this chunk starts in the original document."
                      >
                        <span className="cursor-help transition-colors hover:text-slate-200">
                          · Page {citationPreview.chunk.page_number}
                        </span>
                      </Tooltip>
                    )}
                  </div>
                  <p className="max-h-96 overflow-y-auto whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
                    {citationPreview.chunk.content}
                  </p>
                </>
              ) : (
                <p className="text-xs text-rose-300">
                  Citation index [{citationPreview.citationIndex}] was outside retrieved chunks.
                </p>
              )}
            </div>
          ) : (
            <div className="flex flex-1 items-center justify-center p-4 text-center">
              <div className="space-y-2 rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 p-5">
                <Activity className="mx-auto h-6 w-6 text-indigo-400/80" />
                <p className="text-sm leading-relaxed text-slate-400">
                  Click any <span className="font-mono text-cyan-300">[n]</span> citation badge in
                  the Arena to preview its retrieved evidence here. Full latency waterfalls,
                  chunk-rank comparisons, and live LLM Judge verdicts arrive in Milestone 6.
                </p>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
