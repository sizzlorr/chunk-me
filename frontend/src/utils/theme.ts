import { useCallback, useEffect, useState } from "react";

export type ThemeMode = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "chunkme_theme";

const THEME_COLOR_DARK = "#131314";
const THEME_COLOR_LIGHT = "#F0F4F9";
const THEME_CHANGE_EVENT = "chunkme-theme-change";

function isValidThemeMode(value: unknown): value is ThemeMode {
  return value === "system" || value === "light" || value === "dark";
}

function getSystemTheme(): ResolvedTheme {
  try {
    if (
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-color-scheme: light)").matches
    ) {
      return "light";
    }
  } catch {
    // Ignore matchMedia errors in restricted iframe environments.
  }
  return "dark";
}

function resolveTheme(mode: ThemeMode): ResolvedTheme {
  if (mode === "system") {
    return getSystemTheme();
  }
  return mode;
}

export function getThemeMode(): ThemeMode {
  try {
    if (typeof window !== "undefined") {
      const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
      if (isValidThemeMode(stored)) {
        return stored;
      }
    }
  } catch {
    // Ignore storage read failures (e.g. sandboxed iframes).
  }
  return "system";
}

function syncMetaThemeColor(resolved: ResolvedTheme): void {
  try {
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta instanceof HTMLMetaElement) {
      meta.content = resolved === "light" ? THEME_COLOR_LIGHT : THEME_COLOR_DARK;
    }
  } catch {
    // Ignore DOM query errors.
  }
}

function applyTheme(mode: ThemeMode): ResolvedTheme {
  const resolved = resolveTheme(mode);
  if (typeof document !== "undefined") {
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
    syncMetaThemeColor(resolved);
  }
  return resolved;
}

export function initTheme(): ResolvedTheme {
  return applyTheme(getThemeMode());
}

export function setThemeMode(mode: ThemeMode): ResolvedTheme {
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(THEME_STORAGE_KEY, mode);
    }
  } catch {
    // Ignore storage write failures (e.g. sandboxed iframes).
  }
  const resolved = applyTheme(mode);
  try {
    window.dispatchEvent(
      new CustomEvent<{ mode: ThemeMode; resolved: ResolvedTheme }>(THEME_CHANGE_EVENT, {
        detail: { mode, resolved },
      })
    );
  } catch {
    // Ignore event dispatch failures.
  }
  return resolved;
}

export function useTheme(): {
  mode: ThemeMode;
  resolved: ResolvedTheme;
  setMode: (next: ThemeMode) => void;
} {
  const [mode, setModeState] = useState<ThemeMode>(() => getThemeMode());
  const [resolved, setResolved] = useState<ResolvedTheme>(() => {
    if (typeof document !== "undefined") {
      const attr = document.documentElement.dataset.theme;
      if (attr === "light" || attr === "dark") {
        return attr;
      }
    }
    return resolveTheme(getThemeMode());
  });

  const setMode = useCallback((next: ThemeMode) => {
    const nextResolved = setThemeMode(next);
    setModeState(next);
    setResolved(nextResolved);
  }, []);

  useEffect(() => {
    const handleThemeEvent = (event: Event) => {
      const custom = event as CustomEvent<{ mode: ThemeMode; resolved: ResolvedTheme }>;
      if (custom.detail && isValidThemeMode(custom.detail.mode)) {
        setModeState(custom.detail.mode);
        setResolved(custom.detail.resolved);
      }
    };
    window.addEventListener(THEME_CHANGE_EVENT, handleThemeEvent);

    const handleStorage = (event: StorageEvent) => {
      if (event.key === THEME_STORAGE_KEY) {
        const nextMode = isValidThemeMode(event.newValue) ? event.newValue : "system";
        const nextResolved = applyTheme(nextMode);
        setModeState(nextMode);
        setResolved(nextResolved);
      }
    };
    window.addEventListener("storage", handleStorage);

    let mediaQuery: MediaQueryList | null = null;
    const handleMediaChange = () => {
      if (getThemeMode() === "system") {
        setResolved(applyTheme("system"));
      }
    };
    try {
      if (typeof window.matchMedia === "function") {
        mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
        if (typeof mediaQuery.addEventListener === "function") {
          mediaQuery.addEventListener("change", handleMediaChange);
        }
      }
    } catch {
      mediaQuery = null;
    }

    return () => {
      window.removeEventListener(THEME_CHANGE_EVENT, handleThemeEvent);
      window.removeEventListener("storage", handleStorage);
      try {
        if (mediaQuery && typeof mediaQuery.removeEventListener === "function") {
          mediaQuery.removeEventListener("change", handleMediaChange);
        }
      } catch {
        // Ignore cleanup failures.
      }
    };
  }, []);

  return { mode, resolved, setMode };
}
