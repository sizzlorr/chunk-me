import { Activity, BarChart3, LogOut, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../api/client";
import type { AdminUsageResponse, SessionRole } from "../api/types";
import { ThemeToggle } from "./ui/ThemeToggle";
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
  const statusDotCls = !budget
    ? "bg-[var(--text-muted)]"
    : !budget.allowed
      ? "bg-[var(--status-danger)]"
      : spendRatio >= 0.8
        ? "bg-[var(--status-warning)]"
        : "bg-[var(--status-success)]";

  return (
    <header className="relative z-40 flex h-12 shrink-0 items-center justify-between bg-[var(--bg-canvas)] px-3 lg:px-4">
      <div className="flex items-center gap-3">
        <a
          href="#top"
          onClick={(event) => event.preventDefault()}
          className="chunkme-logo group relative inline-flex items-center gap-2 rounded-lg px-1 py-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent-primary)]"
          aria-label="ChunkMe Adaptive RAG Workbench"
        >
          <svg
            viewBox="0 0 36 32"
            className="h-6 w-7 overflow-visible"
            aria-hidden="true"
          >
            <polygon
              points="2,6 16,2 14,16 3,18"
              className="chunk-piece chunk-piece-a fill-[var(--side-a)] stroke-[var(--bg-canvas)]"
              strokeWidth="1.2"
            />
            <polygon
              points="16,2 33,5 28,17 14,16"
              className="chunk-piece chunk-piece-b fill-[var(--side-b)] stroke-[var(--bg-canvas)]"
              strokeWidth="1.2"
            />
            <polygon
              points="4,19 15,17 31,19 26,30 8,29"
              className="chunk-piece chunk-piece-c fill-[var(--status-warning)] stroke-[var(--bg-canvas)]"
              strokeWidth="1.2"
            />
          </svg>

          <span className="flex items-baseline text-base font-semibold tracking-tight">
            <span className="chunk-piece chunk-piece-a inline-block text-[var(--text-primary)]">
              Chu
            </span>
            <span className="chunk-piece chunk-piece-b inline-block text-[var(--side-a)]">
              nk
            </span>
            <span className="chunk-piece chunk-piece-c inline-block text-[var(--side-b)]">
              Me
            </span>
          </span>
        </a>
      </div>

      <div className="flex items-center gap-1.5 sm:gap-2">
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
              className="hidden cursor-pointer items-center gap-1.5 rounded-full px-2.5 py-1 text-xs text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-60 md:inline-flex"
            >
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 shrink-0 rounded-full ${statusDotCls} ${refreshingUsage ? "animate-pulse" : ""}`}
              />
              <Activity className="h-3.5 w-3.5 text-[var(--text-muted)]" />
              <span className="font-mono tabular-nums">
                ${budget.spent_usd.toFixed(2)} / ${budget.cap_usd.toFixed(2)}
              </span>
              <span className="text-[var(--text-muted)]">·</span>
              <span>
                <span className="font-mono tabular-nums">
                  {adminUsage.active_session_documents}
                </span>{" "}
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
          <div className="hidden cursor-help items-center gap-1.5 rounded-full px-2.5 py-1 text-xs text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] sm:flex">
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--status-success)]" />
            <span className="capitalize">{role}</span>
            <span className="font-mono tabular-nums text-[var(--text-muted)]">
              {sessionId.slice(0, 8)}
            </span>
          </div>
        </Tooltip>

        <ThemeToggle />

        {onOpenResults && (
          <a
            href="/results"
            onClick={(event) => {
              event.preventDefault();
              onOpenResults();
            }}
            className="inline-flex h-8 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <BarChart3 className="h-3.5 w-3.5 text-[var(--text-muted)]" />
            <span>Results</span>
          </a>
        )}

        <button
          type="button"
          onClick={onLogout}
          className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-full px-2.5 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
        >
          <LogOut className="h-3.5 w-3.5 text-[var(--text-muted)]" />
          <span className="hidden sm:inline">Sign out</span>
        </button>
      </div>
    </header>
  );
}
