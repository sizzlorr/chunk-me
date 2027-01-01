import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import {
  clearStoredAuth,
  loadStoredAuth,
  setUnauthorizedHandler,
  type StoredAuth,
} from "./api/client";
import { LoginGate } from "./components/LoginGate";

const SELECTED_DOC_STORAGE_KEY = "chunkme_selected_document_id";

function isResultsPath(pathname: string): boolean {
  const cleanPath = pathname.replace(/\/+$/, "") || "/";
  return cleanPath === "/results" || cleanPath.startsWith("/results/");
}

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

function safeDecodePathSegment(raw: string): string {
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

export default function App() {
  const [auth, setAuth] = useState<StoredAuth | null>(() => loadStoredAuth());
  const [pathname, setPathname] = useState<string>(() =>
    typeof window !== "undefined" ? window.location.pathname : "/"
  );
  const [hasVisitedWorkbench, setHasVisitedWorkbench] = useState<boolean>(() => {
    if (typeof window === "undefined") {
      return false;
    }
    return Boolean(loadStoredAuth()) && !isResultsPath(window.location.pathname);
  });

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
    setHasVisitedWorkbench(false);
    setAuth(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleLogout);
    return () => setUnauthorizedHandler(null);
  }, [handleLogout]);

  const cleanPath = pathname.replace(/\/+$/, "") || "/";
  const isResultsIndex = cleanPath === "/results";
  const reportIdOrSlug = cleanPath.startsWith("/results/")
    ? safeDecodePathSegment(cleanPath.slice("/results/".length))
    : null;
  const isResultsRoute = isResultsIndex || reportIdOrSlug !== null;
  const showWorkbench = Boolean(auth) && !isResultsRoute;
  const keepWorkbenchMounted = Boolean(auth) && (hasVisitedWorkbench || showWorkbench);

  useEffect(() => {
    if (showWorkbench) {
      setHasVisitedWorkbench(true);
    }
  }, [showWorkbench]);

  return (
    <>
      {isResultsRoute ? (
        <Suspense fallback={<RouteLoadingFallback />}>
          <ResultsReportPage
            reportIdOrSlug={reportIdOrSlug}
            auth={auth}
            onNavigate={navigate}
            onOpenWorkbench={() => navigate("/")}
          />
        </Suspense>
      ) : !auth ? (
        <LoginGate onAuthenticated={setAuth} onOpenResults={() => navigate("/results")} />
      ) : null}

      {keepWorkbenchMounted && auth && (
        <div
          className={showWorkbench ? "contents" : "hidden"}
          aria-hidden={!showWorkbench}
          inert={!showWorkbench}
        >
          <Suspense fallback={showWorkbench ? <RouteLoadingFallback /> : null}>
            <WorkbenchShell
              auth={auth}
              isVisible={showWorkbench}
              onLogout={handleLogout}
              onOpenResults={() => navigate("/results")}
              onOpenResultReport={(idOrSlug) =>
                navigate(`/results/${encodeURIComponent(idOrSlug)}`)
              }
            />
          </Suspense>
        </div>
      )}
    </>
  );
}
