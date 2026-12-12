import { Check, ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ModelCatalogItem } from "../../api/types";

interface ProviderIconProps {
  provider: "gemini" | "openrouter";
}

export function ProviderIcon({ provider }: ProviderIconProps) {
  if (provider === "openrouter") {
    return (
      <span className="inline-flex shrink-0 items-center text-violet-300" title="OpenRouter">
        <svg
          viewBox="0 0 24 24"
          className="h-3.5 w-3.5"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M3 12h4.5c2 0 3-1.5 4.5-3.5S14.5 5 17 5h4" />
          <path d="M3 12h4.5c2 0 3 1.5 4.5 3.5S14.5 19 17 19h4" />
          <path d="M18 2.5 21 5l-3 2.5" />
          <path d="M18 16.5 21 19l-3 2.5" />
        </svg>
      </span>
    );
  }

  return (
    <span className="inline-flex shrink-0 items-center text-cyan-300" title="Google Gemini">
      <svg viewBox="0 0 24 24" className="h-3.5 w-3.5" fill="currentColor" aria-hidden="true">
        <path d="M12 2L14.6 9.4L22 12L14.6 14.6L12 22L9.4 14.6L2 12L9.4 9.4L12 2Z" />
      </svg>
    </span>
  );
}

export function cleanModelLabel(label: string): string {
  return label.replace(/\s*\(OpenRouter\)\s*$/i, "");
}

export function resolveModelDisplay(
  modelId: string,
  models: ModelCatalogItem[]
): { label: string; provider: "gemini" | "openrouter" } {
  const match = models.find((m) => m.id === modelId);
  if (match) {
    return {
      label: cleanModelLabel(match.label),
      provider: match.provider,
    };
  }
  return {
    label: modelId,
    provider: modelId.includes("/") ? "openrouter" : "gemini",
  };
}

interface ModelSelectProps {
  models: ModelCatalogItem[];
  value: string;
  disabled?: boolean;
  accent?: "cyan" | "indigo" | "slate";
  size?: "sm" | "md";
  dropdownPosition?: "bottom" | "top";
  ariaLabel: string;
  onChange: (modelId: string) => void;
}

export function ModelSelect({
  models,
  value,
  disabled = false,
  accent = "slate",
  size = "md",
  dropdownPosition = "bottom",
  ariaLabel,
  onChange,
}: ModelSelectProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const selectedModel = models.find((m) => m.id === value) ?? models[0] ?? null;

  useEffect(() => {
    if (!open) {
      return;
    }

    function handleMouseDown(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
      }
    }

    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  const borderClasses =
    accent === "cyan"
      ? "border-cyan-500/30 focus:border-cyan-400"
      : accent === "indigo"
        ? "border-indigo-500/30 focus:border-indigo-400"
        : "border-slate-800 focus:border-cyan-500";
  const triggerSizeClasses = size === "sm" ? "h-8 px-2.5 text-xs" : "px-2.5 py-2 text-sm";
  const optionSizeClasses = size === "sm" ? "px-2.5 py-1.5 text-xs" : "px-2.5 py-1.5 text-sm";
  const selectedRowClasses =
    accent === "indigo" ? "bg-indigo-500/15 text-indigo-100" : "bg-cyan-500/15 text-cyan-100";
  const selectedCheckClasses = accent === "indigo" ? "text-indigo-400" : "text-cyan-400";

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        disabled={disabled || models.length === 0}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className={`flex w-full items-center justify-between gap-2 rounded-lg border bg-slate-900 text-left text-slate-100 transition focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 ${triggerSizeClasses} ${borderClasses}`}
      >
        <span className="flex min-w-0 items-center gap-2">
          {selectedModel && <ProviderIcon provider={selectedModel.provider} />}
          <span className="truncate">
            {selectedModel ? cleanModelLabel(selectedModel.label) : "Select model..."}
          </span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      {open && (
        <ul
          role="listbox"
          aria-label={ariaLabel}
          className={`absolute left-0 right-0 z-50 max-h-64 overflow-y-auto rounded-xl border border-slate-700/90 bg-slate-900 p-1 shadow-2xl ${
            dropdownPosition === "top" ? "bottom-full mb-1" : "top-full mt-1"
          }`}
        >
          {models.map((model) => {
            const isSelected = model.id === value;
            return (
              <li key={model.id} role="option" aria-selected={isSelected}>
                <button
                  type="button"
                  disabled={!model.available}
                  onClick={() => {
                    onChange(model.id);
                    setOpen(false);
                  }}
                  className={`flex w-full items-center justify-between gap-2 rounded-lg text-left transition ${optionSizeClasses} ${
                    isSelected
                      ? selectedRowClasses
                      : model.available
                        ? "text-slate-200 hover:bg-slate-800"
                        : "cursor-not-allowed text-slate-500"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <ProviderIcon provider={model.provider} />
                    <span className="truncate">{cleanModelLabel(model.label)}</span>
                    {!model.available && (
                      <span className="shrink-0 text-[11px] text-slate-500">(No key)</span>
                    )}
                  </span>
                  {isSelected && <Check className={`h-3.5 w-3.5 shrink-0 ${selectedCheckClasses}`} />}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
