import type { ReactNode } from "react";

interface TooltipProps {
  content: string;
  children: ReactNode;
  align?: "left" | "center" | "right";
  position?: "top" | "bottom";
  focusable?: boolean;
  className?: string;
}

export function Tooltip({
  content,
  children,
  align = "center",
  position = "top",
  focusable = true,
  className = "",
}: TooltipProps) {
  const positionClasses = position === "top" ? "bottom-full mb-2" : "top-full mt-2";
  const alignClasses =
    align === "left"
      ? "left-0"
      : align === "right"
        ? "right-0"
        : "left-1/2 -translate-x-1/2";

  return (
    <span
      tabIndex={focusable ? 0 : undefined}
      className={`group/tooltip relative inline-flex items-center focus:outline-none ${className}`}
    >
      {children}
      <span
        role="tooltip"
        className={`pointer-events-none invisible absolute z-50 w-64 rounded-lg border border-slate-700/90 bg-slate-900/95 px-3 py-2 text-left font-sans text-xs font-normal normal-case tracking-normal leading-snug text-slate-200 opacity-0 shadow-xl backdrop-blur-sm transition-all duration-150 group-hover/tooltip:visible group-hover/tooltip:opacity-100 group-focus-visible/tooltip:visible group-focus-visible/tooltip:opacity-100 group-has-[:focus-visible]/tooltip:visible group-has-[:focus-visible]/tooltip:opacity-100 ${positionClasses} ${alignClasses}`}
      >
        {content}
      </span>
    </span>
  );
}
