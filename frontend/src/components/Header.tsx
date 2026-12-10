import { LogOut, ShieldCheck } from "lucide-react";
import type { SessionRole } from "../api/types";

interface HeaderProps {
  role: SessionRole;
  sessionId: string;
  onLogout: () => void;
}

export function Header({ role, sessionId, onLogout }: HeaderProps) {
  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-800/90 bg-slate-950/90 px-4 backdrop-blur">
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

          <span className="chunk-badge pointer-events-none hidden items-center gap-1 rounded border border-cyan-500/40 bg-cyan-950/80 px-1.5 py-0.5 font-mono text-[10px] text-cyan-200 sm:inline-flex">
            <span>768d</span>
            <span className="text-slate-500">·</span>
            <span>RRF</span>
          </span>
        </a>

        <span className="hidden rounded-full border border-slate-800 bg-slate-900/90 px-2.5 py-0.5 text-xs font-medium text-slate-400 md:inline-block">
          Adaptive RAG &amp; Model Arena
        </span>
      </div>

      <div className="flex items-center gap-3">
        <div
          className="hidden items-center gap-1.5 rounded-full border border-slate-800 bg-slate-900/80 px-2.5 py-1 text-xs text-slate-300 sm:flex"
          title={`Session ID: ${sessionId}`}
        >
          <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
          <span className="capitalize">{role}</span>
          <span className="font-mono text-[11px] text-slate-500">{sessionId.slice(0, 8)}</span>
        </div>

        <button
          type="button"
          onClick={onLogout}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-700 hover:bg-slate-800 hover:text-white"
        >
          <LogOut className="h-3.5 w-3.5" />
          <span>Sign out</span>
        </button>
      </div>
    </header>
  );
}
