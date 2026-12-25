import { ImageIcon, Loader2, Maximize2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { apiClient } from "../../api/client";
import { Tooltip } from "../ui/Tooltip";

interface FigurePreviewProps {
  documentId: string;
  figureId: string;
  caption?: string | null;
  visionDescribed?: boolean;
  compact?: boolean;
}

export function FigurePreview({
  documentId,
  figureId,
  caption,
  visionDescribed = false,
  compact = false,
}: FigurePreviewProps) {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [lightboxOpen, setLightboxOpen] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let createdUrl: string | null = null;
    setLoading(true);
    setFailed(false);
    setBlobUrl(null);
    setLightboxOpen(false);

    void apiClient
      .fetchFigureBlobUrl(documentId, figureId, controller.signal)
      .then((url) => {
        if (controller.signal.aborted) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setBlobUrl(url);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setFailed(true);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [documentId, figureId]);

  useEffect(() => {
    if (!lightboxOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        setLightboxOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown, true);
    return () => window.removeEventListener("keydown", handleKeyDown, true);
  }, [lightboxOpen]);

  return (
    <div className="rounded-lg bg-[var(--bg-surface-elevated)] p-2">
      <div className="mb-1.5 flex items-center justify-between gap-2 text-[11px]">
        <span className="inline-flex items-center gap-1 font-mono font-medium text-[var(--side-b)]">
          <ImageIcon className="h-3 w-3 shrink-0" />
          {figureId}
        </span>
        <Tooltip
          content={
            visionDescribed
              ? "Indexed using cached Vision AI diagram description."
              : "Vision description unavailable; indexed using nearby PDF caption only."
          }
        >
          <span className="cursor-help rounded bg-[var(--bg-surface)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-secondary)]">
            {visionDescribed ? "Vision AI" : "Caption only"}
          </span>
        </Tooltip>
      </div>

      {loading && (
        <div className="flex h-24 items-center justify-center gap-1.5 rounded bg-[var(--bg-surface)] text-xs text-[var(--text-muted)]">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent-primary)]" />
          <span>Loading figure preview...</span>
        </div>
      )}

      {!loading && failed && (
        <div className="rounded bg-[var(--bg-surface)] px-2.5 py-2 text-[11px] text-[var(--text-muted)]">
          Figure preview unavailable.
        </div>
      )}

      {!loading && !failed && blobUrl && (
        <button
          type="button"
          onClick={() => setLightboxOpen(true)}
          aria-label={`Zoom ${figureId}${caption ? `: ${caption}` : ""}`}
          className="group relative block w-full overflow-hidden rounded bg-[var(--bg-canvas)] ring-1 ring-[var(--border-subtle)] transition hover:ring-[var(--accent-primary)]"
        >
          <img
            src={blobUrl}
            alt={caption ?? `Extracted figure ${figureId}`}
            onError={() => {
              setFailed(true);
              setLightboxOpen(false);
            }}
            className={`mx-auto w-full object-contain ${compact ? "max-h-28" : "max-h-44"}`}
          />
          <span className="pointer-events-none absolute bottom-1.5 right-1.5 inline-flex items-center gap-1 rounded bg-[var(--bg-pane)]/90 px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-primary)] shadow-sm opacity-90 transition group-hover:opacity-100">
            <Maximize2 className="h-2.5 w-2.5" />
            Zoom
          </span>
        </button>
      )}

      {lightboxOpen &&
        blobUrl &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`Figure ${figureId} preview`}
            className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--bg-scrim)] p-4 backdrop-blur-sm"
            onClick={() => setLightboxOpen(false)}
          >
            <div
              className="relative max-h-[90vh] max-w-4xl overflow-auto rounded-xl border border-[var(--border-strong)] bg-[var(--bg-pane)] p-4 shadow-[var(--shadow-floating)]"
              onClick={(event) => event.stopPropagation()}
            >
              <div className="mb-3 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="font-mono text-xs font-semibold text-[var(--side-b)]">
                    {figureId}
                  </div>
                  {caption && (
                    <p className="mt-0.5 text-xs text-[var(--text-secondary)]">{caption}</p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setLightboxOpen(false)}
                  aria-label="Close figure preview"
                  className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[var(--text-muted)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <img
                src={blobUrl}
                alt={caption ?? `Extracted figure ${figureId}`}
                onError={() => {
                  setFailed(true);
                  setLightboxOpen(false);
                }}
                className="mx-auto max-h-[75vh] w-auto rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] object-contain"
              />
            </div>
          </div>,
          document.body
        )}
    </div>
  );
}
