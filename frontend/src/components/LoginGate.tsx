import { BarChart3, KeyRound, Loader2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ApiError, apiClient, saveStoredAuth, type StoredAuth } from "../api/client";
import { ThemeToggle } from "./ui/ThemeToggle";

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
    <div className="relative flex min-h-screen items-center justify-center bg-[var(--bg-canvas)] px-4 py-10 text-[var(--text-primary)]">
      <div className="absolute top-4 right-4 sm:top-5 sm:right-6">
        <ThemeToggle />
      </div>

      <div className="w-full max-w-md rounded-[24px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] p-7 [box-shadow:var(--shadow-pane)]">
        <div className="chunkme-logo mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[var(--bg-surface-elevated)]">
            <svg viewBox="0 0 36 32" className="h-6 w-7 overflow-visible" aria-hidden="true">
              <polygon
                points="2,6 16,2 14,16 3,18"
                className="chunk-piece chunk-piece-a"
                fill="var(--side-a)"
                stroke="var(--bg-pane)"
                strokeWidth="1.2"
              />
              <polygon
                points="16,2 33,5 28,17 14,16"
                className="chunk-piece chunk-piece-b"
                fill="var(--side-b)"
                stroke="var(--bg-pane)"
                strokeWidth="1.2"
              />
              <polygon
                points="4,19 15,17 31,19 26,30 8,29"
                className="chunk-piece chunk-piece-c"
                fill="var(--status-warning)"
                stroke="var(--bg-pane)"
                strokeWidth="1.2"
              />
            </svg>
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-[var(--text-primary)]">
              ChunkMe Workbench
            </h1>
            <p className="text-xs text-[var(--text-muted)]">
              Adaptive RAG Chunking &amp; Model Arena
            </p>
          </div>
        </div>

        <p className="mb-5 text-sm leading-relaxed text-[var(--text-secondary)]">
          Enter your workspace passcode to unlock pre-indexed demo documents, LangGraph HITL
          chunking profiling, and isolated session uploads.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="passcode-input"
              className="mb-1.5 block text-[13px] font-medium text-[var(--text-secondary)]"
            >
              Workspace passcode
            </label>
            <div className="relative">
              <KeyRound className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-[var(--text-muted)]" />
              <input
                id="passcode-input"
                type="password"
                autoFocus
                value={passcode}
                onChange={(event) => setPasscode(event.target.value)}
                placeholder="chunkme-demo"
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] py-2.5 pr-3 pl-9 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:border-[var(--accent-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--accent-primary)]"
              />
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-[var(--accent-primary)] px-4 py-2.5 text-sm font-semibold text-[var(--accent-on-primary)] transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60"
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
          <div className="mt-5 border-t border-[var(--border-subtle)] pt-4 text-center">
            <a
              href="/results"
              onClick={(event) => {
                event.preventDefault();
                onOpenResults();
              }}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-muted)] transition hover:text-[var(--text-primary)]"
            >
              <BarChart3 className="h-3.5 w-3.5 text-[var(--side-b)]" />
              <span>View public benchmark report (/results)</span>
            </a>
          </div>
        )}
      </div>
    </div>
  );
}
