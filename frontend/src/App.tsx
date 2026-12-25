import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import {
  clearStoredAuth,
  loadStoredAuth,
  setUnauthorizedHandler,
  type StoredAuth,
} from "./api/client";
import { LoginGate } from "./components/LoginGate";

const SELECTED_DOC_STORAGE_KEY = "chunkme_selected_document_id";

const ResultsReportPage = lazy(() =>
  import("./components/results/ResultsReportPage").then((m) => ({
    default: m.ResultsReportPage,
  }))
);

const WorkbenchShell = lazy(() =>
  import("./components/WorkbenchShell").then((m) => ({
    default: m.WorkbenchShell,
  }))
);

function RouteLoadingFallback() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bg-canvas)] text-sm text-[var(--text-muted)]">
      Loading ChunkMe…
    </div>
  );
}

export default function App() {
  const [auth, setAuth] = useState<StoredAuth | null>(() => loadStoredAuth());
  const [pathname, setPathname] = useState<string>(() =>
    typeof window !== "undefined" ? window.location.pathname : "/"
  );

  useEffect(() => {
    function handlePopState() {
      setPathname(window.location.pathname);
    }
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const navigate = useCallback((to: string) => {
    if (window.location.pathname !== to) {
      window.history.pushState({}, "", to);
    }
    setPathname(to);
  }, []);

  useEffect(() => {
    const cleanPath = pathname.replace(/\/+$/, "") || "/";
    const isResultsIndex = cleanPath === "/results";
    const isResultsDetail = cleanPath.startsWith("/results/");
    document.title = isResultsDetail
      ? "Benchmark Report — ChunkMe"
      : isResultsIndex
        ? "RAG Chunking Strategy Benchmark Results — ChunkMe"
        : "ChunkMe — Adaptive RAG & Model Arena Workbench";
    const metaDesc = document.querySelector('meta[name="description"]');
    if (metaDesc instanceof HTMLMetaElement) {
      metaDesc.content = isResultsDetail
        ? "Persisted ChunkMe RAG benchmark report with stage latency, cost Pareto, failure taxonomy, and retrieved chunk / near-miss drill-down."
        : isResultsIndex
          ? "Interactive head-to-head RAG chunking benchmark across 6 strategies and 30 queries comparing faithfulness, answer relevancy, latency, and cost."
          : "Side-by-side RAG experimentation workbench comparing chunking strategies, pgvector + BM25 hybrid retrieval, FlashRank reranking, and LLM-as-a-Judge evaluation.";
    }
  }, [pathname]);

  const handleLogout = useCallback(() => {
    clearStoredAuth();
    try {
      window.localStorage.removeItem(SELECTED_DOC_STORAGE_KEY);
    } catch {
      // Ignore storage write failures.
    }
    setAuth(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  const cleanPath = pathname.replace(/\/+$/, "") || "/";
  const isResultsIndex = cleanPath === "/results";
  const reportIdOrSlug = cleanPath.startsWith("/results/")
    ? decodeURIComponent(cleanPath.slice("/results/".length))
    : null;

  if (isResultsIndex || reportIdOrSlug !== null) {
    return (
      <Suspense fallback={<RouteLoadingFallback />}>
        <ResultsReportPage
          reportIdOrSlug={reportIdOrSlug}
          auth={auth}
          onNavigate={navigate}
          onOpenWorkbench={() => navigate("/")}
        />
      </Suspense>
    );
  }

  if (!auth) {
    return <LoginGate onAuthenticated={setAuth} onOpenResults={() => navigate("/results")} />;
  }

  return (
    <Suspense fallback={<RouteLoadingFallback />}>
      <WorkbenchShell
        auth={auth}
        onLogout={handleLogout}
        onOpenResults={() => navigate("/results")}
        onOpenResultReport={(idOrSlug) => navigate(`/results/${encodeURIComponent(idOrSlug)}`)}
      />
    </Suspense>
  );
}
