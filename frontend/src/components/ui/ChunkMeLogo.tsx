export function ChunkMeMark({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 40" className={`shrink-0 overflow-visible ${className}`} aria-hidden="true">
      {/* Core vector skeleton — subtly reveals along isometric axes on hover */}
      <g className="chunk-iso-core" fill="none" stroke="var(--accent-primary)" strokeLinecap="round" strokeLinejoin="round">
        <polygon points="20,15.2 24.16,17.6 24.16,22.4 20,24.8 15.84,22.4 15.84,17.6" strokeWidth="1.25" />
        {/* Up axis */}
        <line x1="20" y1="5.2" x2="20" y2="2" strokeWidth="1.25" />
        <polyline points="18.3,3.7 20,2 21.7,3.7" strokeWidth="1.25" />
        {/* Down-left axis */}
        <line x1="7.2" y1="27.4" x2="4.4" y2="29" strokeWidth="1.25" />
        <polyline points="4.9,26.8 4.4,29 6.6,29.6" strokeWidth="1.25" />
        {/* Down-right axis */}
        <line x1="32.8" y1="27.4" x2="35.6" y2="29" strokeWidth="1.25" />
        <polyline points="35.1,26.8 35.6,29 33.4,29.6" strokeWidth="1.25" />
      </g>

      {/* Top isometric face — solid primary */}
      <polygon
        points="20,7.2 30.4,13.2 20,19.2 9.6,13.2"
        className="chunk-iso-piece chunk-iso-top"
        fill="var(--text-primary)"
      />

      {/* Left isometric face — hollow outlined plane */}
      <polygon
        points="8.8,14.8 19.2,20.8 19.2,32.8 8.8,26.8"
        className="chunk-iso-piece chunk-iso-left"
        fill="none"
        stroke="var(--text-primary)"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />

      {/* Right isometric face — solid shaded plane */}
      <polygon
        points="31.2,14.8 20.8,20.8 20.8,32.8 31.2,26.8"
        className="chunk-iso-piece chunk-iso-right"
        fill="var(--text-primary)"
        fillOpacity="0.72"
      />
    </svg>
  );
}

interface ChunkMeLogoProps {
  size?: "sm" | "lg";
  subtitle?: string;
}

export function ChunkMeLogo({ size = "sm", subtitle }: ChunkMeLogoProps) {
  const isLarge = size === "lg";
  return (
    <span className={`inline-flex items-center ${isLarge ? "gap-3" : "gap-2"}`}>
      <ChunkMeMark className={isLarge ? "h-10 w-10" : "h-7 w-7"} />
      <span className="flex flex-col">
        <span
          className={`leading-none tracking-tight ${isLarge ? "text-xl" : "text-[15px]"}`}
        >
          <span className="font-semibold text-[var(--text-primary)]">Chunk</span>
          <span className="font-normal text-[var(--text-secondary)] transition-colors duration-300 group-hover:text-[var(--text-primary)]">
            Me
          </span>
        </span>
        {subtitle && (
          <span className="mt-1 text-xs text-[var(--text-muted)]">{subtitle}</span>
        )}
      </span>
    </span>
  );
}
