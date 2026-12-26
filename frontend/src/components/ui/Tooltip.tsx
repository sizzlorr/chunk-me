import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FocusEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

interface TooltipProps {
  content: string;
  children: ReactNode;
  align?: "left" | "center" | "right";
  position?: "top" | "bottom";
  focusable?: boolean;
  className?: string;
}

interface TooltipCoords {
  left: number;
  top?: number;
  bottom?: number;
}

const TOOLTIP_DELAY_MS = 500;
const TOOLTIP_WIDTH_PX = 256;
const VIEWPORT_MARGIN_PX = 8;
const TOOLTIP_GAP_PX = 8;
const EDGE_FLIP_THRESHOLD_PX = 96;

export function Tooltip({
  content,
  children,
  align = "center",
  position = "top",
  focusable = true,
  className = "",
}: TooltipProps) {
  const triggerRef = useRef<HTMLSpanElement | null>(null);
  const timerRef = useRef<number | null>(null);
  const [coords, setCoords] = useState<TooltipCoords | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const hide = useCallback(() => {
    clearTimer();
    setCoords(null);
  }, [clearTimer]);

  const computeCoords = useCallback((): TooltipCoords | null => {
    const el = triggerRef.current;
    if (!el || typeof window === "undefined") {
      return null;
    }
    const rect = el.getBoundingClientRect();
    const effectiveWidth = Math.min(TOOLTIP_WIDTH_PX, window.innerWidth - VIEWPORT_MARGIN_PX * 2);

    let rawLeft: number;
    if (align === "left") {
      rawLeft = rect.left;
    } else if (align === "right") {
      rawLeft = rect.right - effectiveWidth;
    } else {
      rawLeft = rect.left + rect.width / 2 - effectiveWidth / 2;
    }

    const maxLeft = Math.max(
      VIEWPORT_MARGIN_PX,
      window.innerWidth - effectiveWidth - VIEWPORT_MARGIN_PX
    );
    const left = Math.min(Math.max(VIEWPORT_MARGIN_PX, rawLeft), maxLeft);

    const placeTop =
      position === "top"
        ? rect.top >= EDGE_FLIP_THRESHOLD_PX
        : window.innerHeight - rect.bottom < EDGE_FLIP_THRESHOLD_PX &&
          rect.top >= EDGE_FLIP_THRESHOLD_PX;

    if (placeTop) {
      return {
        left,
        bottom: Math.max(VIEWPORT_MARGIN_PX, window.innerHeight - rect.top + TOOLTIP_GAP_PX),
      };
    }

    return {
      left,
      top: Math.max(VIEWPORT_MARGIN_PX, rect.bottom + TOOLTIP_GAP_PX),
    };
  }, [align, position]);

  const scheduleShow = useCallback(() => {
    clearTimer();
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      const next = computeCoords();
      if (next) {
        setCoords(next);
      }
    }, TOOLTIP_DELAY_MS);
  }, [clearTimer, computeCoords]);

  useEffect(() => clearTimer, [clearTimer]);

  useEffect(() => {
    if (!coords) {
      return;
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        hide();
      }
    }
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [coords, hide]);

  function handleFocus(event: FocusEvent<HTMLSpanElement>) {
    let keyboardFocused = false;
    try {
      keyboardFocused =
        event.currentTarget.matches(":focus-visible") ||
        (event.target instanceof Element && event.target.matches(":focus-visible"));
    } catch {
      keyboardFocused = false;
    }
    if (keyboardFocused) {
      scheduleShow();
    }
  }

  return (
    <span
      ref={triggerRef}
      tabIndex={focusable ? 0 : undefined}
      onMouseEnter={scheduleShow}
      onMouseLeave={hide}
      onMouseDown={hide}
      onFocus={handleFocus}
      onBlur={hide}
      className={`inline-flex items-center focus:outline-none ${className}`}
    >
      {children}
      {coords &&
        typeof document !== "undefined" &&
        createPortal(
          <span
            role="tooltip"
            style={{
              left: `${coords.left}px`,
              top: coords.top !== undefined ? `${coords.top}px` : undefined,
              bottom: coords.bottom !== undefined ? `${coords.bottom}px` : undefined,
            }}
            className="chunkme-tooltip pointer-events-none fixed z-[9999] w-64 max-w-[calc(100vw-16px)] whitespace-pre-line rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)] px-3 py-2 text-left font-sans text-xs font-normal normal-case tracking-normal leading-snug text-[var(--text-primary)] [box-shadow:var(--shadow-floating)]"
          >
            {content}
          </span>,
          document.body
        )}
    </span>
  );
}
