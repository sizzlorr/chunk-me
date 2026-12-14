import { Activity, BarChart3, LogOut, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { AdminUsageResponse, SessionRole } from "../api/types";
import { Tooltip } from "./ui/Tooltip";

interface HeaderProps {
  role: SessionRole;
  sessionId: string;
  onLogout: () => void;
  onOpenResults?: () => void;
}

export function Header({ role, sessionId, onLogout, onOpenResults }: HeaderProps) {
  const [adminUsage, setAdminUsage] = useState<AdminUsageResponse | null>(null);
  const [refreshingUsage, setRefreshingUsage] = useState(false);

  const loadAdminUsage = useCallback(async (signal?: { cancelled: boolean }) => {
    setRefreshingUsage(true);
    try {
      const res = await apiClient.getAdminUsage();
      if (!signal?.cancelled) {
        setAdminUsage(res);
      }
    } catch {
      // Non-fatal; admin pill remains hidden or shows last snapshot.
    } finally {
      if (!signal?.cancelled) {
        setRefreshingUsage(false);
      }
    }
  }, []);

  useEffect(() => {
    if (role !== "admin") {
      setAdminUsage(null);
      return;
    }
    const signal = { cancelled: false };
    void loadAdminUsage(signal);
    return () => {
      signal.cancelled = true;
    };
  }, [loadAdminUsage, role]);

  const budget = adminUsage?.budget;
  const spendRatio =
    budget && budget.cap_usd > 0 ? budget.spent_usd / budget.cap_usd : 0;
  const badgeToneCls = !budget
    ? "border-slate-800 bg-slate-900/80 text-slate-300"
    : !budget.allowed
      ? "border-rose-500/40 bg-rose-950/50 text-rose-200 hover:border-rose-400/60"
      : spendRatio >= 0.8
        ? "border-amber-500/40 bg-amber-950/40 text-amber-200 hover:border-amber-400/60"
        : "border-emerald-500/35 bg-emerald-950/30 text-emerald-200 hover:border-emerald-400/55";
  return (
    <header className="relative z-40 flex h-12 shrink-0 items-center justify-between border-b border-slate-800/90 bg-slate-950/90 px-4 backdrop-blur">
      <div className="flex items-center gap-3.5">
        <a
          href="#top"
          onClick={(event) => event.preventDefault()}
          className="chunkme-logo group relative inline-flex items-center gap-2 rounded-lg px-1.5 py-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          aria-label="ChunkMe Adaptive RAG Workbench"
        >
          <svg
            viewBox="0 0 36 32"
            className="h-6 w-7 overflow-visible"
            aria-hidden="true"
          >
            <polygon
              points="2,6 16,2 14,16 3,18"
              className="chunk-piece chunk-piece-a fill-cyan-400/90 stroke-slate-950"
              strokeWidth="1.2"
            />
            <polygon
              points="16,2 33,5 28,17 14,16"
              className="chunk-piece chunk-piece-b fill-indigo-400/90 stroke-slate-950"
              strokeWidth="1.2"
            />
            <polygon
              points="4,19 15,17 31,19 26,30 8,29"
              className="chunk-piece chunk-piece-c fill-amber-400/90 stroke-slate-950"
              strokeWidth="1.2"
            />
          </svg>

          <span className="flex items-baseline text-base font-bold tracking-tight">
            <span className="chunk-piece chunk-piece-a inline-block text-slate-100">Chu</span>
            <span className="chunk-piece chunk-piece-b inline-block text-cyan-300">nk</span>
            <span className="chunk-piece chunk-piece-c inline-block text-indigo-300">Me</span>
          </span>
        </a>

        <span className="hidden rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-0.5 text-xs font-medium text-slate-400 md:inline-block">
          Adaptive RAG &amp; Model Arena
        </span>
      </div>

      <div className="flex items-center gap-3">
        {role === "admin" && adminUsage && budget && (
          <Tooltip
            align="right"
            position="bottom"
            focusable={false}
            content={`UTC ${budget.date_utc}: $${budget.spent_usd.toFixed(4)} / $${budget.cap_usd.toFixed(2)} ($${budget.remaining_usd.toFixed(4)} left) · ${adminUsage.active_sessions} active sessions · ${adminUsage.active_session_documents} session docs · ${adminUsage.demo_documents} demo docs · ${adminUsage.total_arena_runs} Arena runs. Click to refresh.`}
          >
            <button
              type="button"
              disabled={refreshingUsage}
              onClick={() => void loadAdminUsage()}
              aria-label="Refresh admin usage telemetry"
              className={`hidden cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-xs transition disabled:opacity-60 md:inline-flex ${badgeToneCls}`}
            >
              <Activity className={`h-3.5 w-3.5 ${refreshingUsage ? "animate-pulse" : ""}`} />
              <span>
                ${budget.spent_usd.toFixed(2)} / ${budget.cap_usd.toFixed(2)}
              </span>
              <span className="text-slate-400">·</span>
              <span>
                {adminUsage.active_session_documents}{" "}
                {adminUsage.active_session_documents === 1 ? "doc" : "docs"}
              </span>
            </button>
          </Tooltip>
        )}

        <Tooltip
          align="right"
          position="bottom"
          content={`Private ${role} session. Your uploads and comparisons stay separate from other users. (ID: ${sessionId})`}
        >
          <div className="hidden cursor-help items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/80 px-2.5 py-1 text-sm text-slate-300 transition-colors hover:border-slate-700 sm:flex">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            <span className="capitalize">{role}</span>
            <span className="font-mono text-xs text-slate-400">{sessionId.slice(0, 8)}</span>
          </div>
        </Tooltip>

        {onOpenResults && (
          <a
            href="/results"
            onClick={(event) => {
              event.preventDefault();
              onOpenResults();
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-indigo-500/45 hover:bg-slate-800 hover:text-indigo-200"
          >
            <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
            <span>Results</span>
          </a>
        )}

        <button
          type="button"
          onClick={onLogout}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:border-slate-700 hover:bg-slate-800 hover:text-white"
        >
          <LogOut className="h-3.5 w-3.5" />
          <span>Sign out</span>
        </button>
      </div>
    </header>
  );
}
