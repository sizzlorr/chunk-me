import { BarChart3, KeyRound, Loader2, Sparkles } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ApiError, apiClient, saveStoredAuth, type StoredAuth } from "../api/client";

interface LoginGateProps {
  onAuthenticated: (auth: StoredAuth) => void;
  onOpenResults?: () => void;
}

export function LoginGate({ onAuthenticated, onOpenResults }: LoginGateProps) {
  const [passcode, setPasscode] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = passcode.trim();
    if (!trimmed) {
      setError("Enter the demo invite passcode to continue.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const response = await apiClient.login(trimmed);
      const auth: StoredAuth = {
        token: response.access_token,
        sessionId: response.session_id,
        role: response.role,
      };
      saveStoredAuth(auth);
      onAuthenticated(auth);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError("Unable to reach ChunkMe API server.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-950 px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/75 p-7 shadow-2xl shadow-black/50 backdrop-blur">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-slate-100">ChunkMe Workbench</h1>
            <p className="text-xs text-slate-400">Adaptive RAG Chunking &amp; Model Arena</p>
          </div>
        </div>

        <p className="mb-5 text-sm leading-relaxed text-slate-300">
          Enter your workspace passcode to unlock pre-indexed demo documents, LangGraph HITL
          chunking profiling, and isolated session uploads.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="passcode-input"
              className="mb-1.5 block text-xs font-medium uppercase tracking-wider text-slate-400"
            >
              Workspace Passcode
            </label>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                id="passcode-input"
                type="password"
                autoFocus
                value={passcode}
                onChange={(event) => setPasscode(event.target.value)}
                placeholder="chunkme-demo"
                className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2.5 pr-3 pl-9 text-sm text-slate-100 placeholder:text-slate-600 focus:border-cyan-500 focus:outline-none focus:ring-1 focus:ring-cyan-500"
              />
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-lg border border-rose-500/40 bg-rose-950/40 px-3 py-2 text-xs text-rose-200"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Signing in...</span>
              </>
            ) : (
              <span>Enter Workbench</span>
            )}
          </button>
        </form>

        {onOpenResults && (
          <div className="mt-5 border-t border-slate-800/80 pt-4 text-center">
            <a
              href="/results"
              onClick={(event) => {
                event.preventDefault();
                onOpenResults();
              }}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 transition hover:text-cyan-300"
            >
              <BarChart3 className="h-3.5 w-3.5 text-indigo-400" />
              <span>View public benchmark report (/results)</span>
            </a>
          </div>
        )}
      </div>
    </div>
  );
}
