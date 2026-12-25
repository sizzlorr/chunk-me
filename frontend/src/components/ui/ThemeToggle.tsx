import { Monitor, Moon, Sun } from "lucide-react";
import { useTheme, type ThemeMode } from "../../utils/theme";
import { Tooltip } from "./Tooltip";

const MODE_OPTIONS: Array<{ id: ThemeMode; label: string; icon: typeof Monitor }> = [
  { id: "light", label: "Paper Light", icon: Sun },
  { id: "dark", label: "Charcoal Dark", icon: Moon },
  { id: "system", label: "System theme", icon: Monitor },
];

export function ThemeToggle({ className = "" }: { className?: string }) {
  const { mode, resolved, setMode } = useTheme();

  return (
    <div
      role="group"
      aria-label="Theme switcher"
      className={`inline-flex h-8 items-center gap-0.5 rounded-full bg-[var(--bg-surface-elevated)] p-0.5 ${className}`}
    >
      {MODE_OPTIONS.map(({ id, label, icon: Icon }) => {
        const active = mode === id;
        const tip = id === "system" ? `System (${resolved === "light" ? "Light" : "Dark"})` : label;
        return (
          <Tooltip key={id} align="right" position="bottom" focusable={false} content={tip}>
            <button
              type="button"
              aria-label={`Use ${tip}`}
              aria-pressed={active}
              onClick={() => setMode(id)}
              className={`inline-flex h-7 w-7 cursor-pointer items-center justify-center rounded-full transition ${
                active
                  ? "bg-[var(--bg-pane)] text-[var(--text-primary)] shadow-xs"
                  : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
            </button>
          </Tooltip>
        );
      })}
    </div>
  );
}
