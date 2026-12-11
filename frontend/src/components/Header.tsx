import {
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  ShieldCheck,
} from "lucide-react";
import type { SessionRole } from "../api/types";
import { Tooltip } from "./ui/Tooltip";

interface HeaderProps {
  role: SessionRole;
  sessionId: string;
  leftOpen: boolean;
  rightOpen: boolean;
  onToggleLeft: () => void;
  onToggleRight: () => void;
  onLogout: () => void;
}

export function Header({
  role,
  sessionId,
  leftOpen,
  rightOpen,
  onToggleLeft,
  onToggleRight,
  onLogout,
}: HeaderProps) {
  return (
    <header className="relative z-40 flex h-14 shrink-0 items-center justify-between border-b border-slate-800/90 bg-slate-950/90 px-4 backdrop-blur">
      <div className="flex items-center gap-3">
        <Tooltip
          align="left"
          position="bottom"
          focusable={false}
          content={leftOpen ? "Hide Documents panel" : "Show Documents panel"}
        >
          <button
            type="button"
            onClick={onToggleLeft}
            aria-label={leftOpen ? "Hide Documents panel" : "Show Documents panel"}
            aria-expanded={leftOpen}
            className={`inline-flex items-center justify-center rounded-lg border p-1.5 transition ${
              leftOpen
                ? "border-cyan-500/35 bg-cyan-500/10 text-cyan-200 hover:border-cyan-400/60"
                : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200"
            }`}
          >
            {leftOpen ? (
              <PanelLeftClose className="h-4 w-4" />
            ) : (
              <PanelLeftOpen className="h-4 w-4" />
            )}
          </button>
        </Tooltip>
        <a
          href="#top"
          onClick={(event) => event.preventDefault()}
          className="chunkme-logo group relative inline-flex items-center gap-2.5 rounded-lg px-1.5 py-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          aria-label="ChunkMe Adaptive RAG Workbench"
        >
          <svg
            viewBox="0 0 36 32"
            className="h-7 w-8 overflow-visible"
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

          <span className="flex items-baseline text-lg font-bold tracking-tight">
            <span className="chunk-piece chunk-piece-a inline-block text-slate-100">Chu</span>
            <span className="chunk-piece chunk-piece-b inline-block text-cyan-300">nk</span>
            <span className="chunk-piece chunk-piece-c inline-block text-indigo-300">Me</span>
          </span>
        </a>

        <span className="hidden rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-0.5 text-[13px] font-medium text-slate-400 md:inline-block">
          Adaptive RAG &amp; Model Arena
        </span>
      </div>

      <div className="flex items-center gap-3">
        <Tooltip
          align="right"
          position="bottom"
          content={`Isolated ${role} workspace session (${sessionId}). Uploaded documents, indexes, and Arena runs are scoped to this session.`}
        >
          <div className="hidden cursor-help items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/80 px-2.5 py-1 text-[13px] text-slate-300 transition-colors hover:border-slate-700 sm:flex">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
            <span className="capitalize">{role}</span>
            <span className="font-mono text-xs text-slate-500">{sessionId.slice(0, 8)}</span>
          </div>
        </Tooltip>

        <button
          type="button"
          onClick={onLogout}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-[13px] font-medium text-slate-300 transition hover:border-slate-700 hover:bg-slate-800 hover:text-white"
        >
          <LogOut className="h-3.5 w-3.5" />
          <span>Sign out</span>
        </button>

        <Tooltip
          align="right"
          position="bottom"
          focusable={false}
          content={rightOpen ? "Hide Telemetry & Evals panel" : "Show Telemetry & Evals panel"}
        >
          <button
            type="button"
            onClick={onToggleRight}
            aria-label={rightOpen ? "Hide Telemetry & Evals panel" : "Show Telemetry & Evals panel"}
            aria-expanded={rightOpen}
            className={`inline-flex items-center justify-center rounded-lg border p-1.5 transition ${
              rightOpen
                ? "border-indigo-500/35 bg-indigo-500/10 text-indigo-200 hover:border-indigo-400/60"
                : "border-slate-800 bg-slate-900 text-slate-400 hover:border-slate-700 hover:text-slate-200"
            }`}
          >
            {rightOpen ? (
              <PanelRightClose className="h-4 w-4" />
            ) : (
              <PanelRightOpen className="h-4 w-4" />
            )}
          </button>
        </Tooltip>
      </div>
    </header>
  );
}
