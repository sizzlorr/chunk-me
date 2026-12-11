import { LogOut, ShieldCheck } from "lucide-react";
import type { SessionRole } from "../api/types";
import { Tooltip } from "./ui/Tooltip";

interface HeaderProps {
  role: SessionRole;
  sessionId: string;
  onLogout: () => void;
}

export function Header({ role, sessionId, onLogout }: HeaderProps) {
  return (
    <header className="relative z-40 flex h-14 shrink-0 items-center justify-between border-b border-slate-800/90 bg-slate-950/90 px-4 backdrop-blur">
      <div className="flex items-center gap-4">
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

        <span className="hidden rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-0.5 text-xs font-medium text-slate-400 md:inline-block">
          Adaptive RAG &amp; Model Arena
        </span>
      </div>

      <div className="flex items-center gap-3">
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
