export const SVG_SANS_FONT =
  "ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
export const SVG_MONO_FONT =
  "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace";

export const CHART_GRID = "var(--chart-grid)";
export const CHART_AXIS = "var(--chart-axis)";
export const CHART_LABEL = "var(--chart-label)";
export const CHART_TEXT_PRIMARY = "var(--text-primary)";
export const CHART_POINT_MUTED = "var(--chart-point-muted)";
export const CHART_HOVER_BG = "var(--bg-hover)";
export const CHART_POINT_STROKE = "var(--bg-pane)";
export const CHART_SERIES_A = "var(--side-a)";
export const CHART_SERIES_B = "var(--side-b)";
export const CHART_SERIES_1 = "var(--chart-series-1)";
export const CHART_SERIES_2 = "var(--chart-series-2)";
export const CHART_SERIES_3 = "var(--chart-series-3)";
export const CHART_SERIES_4 = "var(--chart-series-4)";
export const CHART_SERIES_5 = "var(--chart-series-5)";
export const CHART_SERIES_6 = "var(--chart-series-6)";

export function wrapAxisLabel(
  label: string,
  maxCharsPerLine: number,
  maxLines = 2
): string[] {
  const cleaned = label.trim();
  if (!cleaned) return [""];

  const words = cleaned.split(/\s+/);
  const lines: string[] = [];
  let current = "";

  for (let i = 0; i < words.length; i += 1) {
    const word = words[i];
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length <= maxCharsPerLine) {
      current = candidate;
      continue;
    }

    if (current) {
      lines.push(current);
      if (lines.length >= maxLines) {
        const prev = lines[maxLines - 1];
        lines[maxLines - 1] =
          prev.length >= maxCharsPerLine
            ? `${prev.slice(0, Math.max(1, maxCharsPerLine - 1))}…`
            : `${prev}…`;
        return lines;
      }
      current =
        word.length > maxCharsPerLine
          ? `${word.slice(0, Math.max(1, maxCharsPerLine - 1))}…`
          : word;
    } else {
      current =
        word.length > maxCharsPerLine
          ? `${word.slice(0, Math.max(1, maxCharsPerLine - 1))}…`
          : word;
      if (maxLines === 1) {
        return [current];
      }
    }

    if (word.length > maxCharsPerLine && i < words.length - 1 && lines.length + 1 >= maxLines) {
      lines.push(current);
      return lines;
    }
  }

  if (current) {
    lines.push(current);
  }
  return lines.slice(0, maxLines);
}

export function pct(value: number | null): number {
  return value === null ? 0 : Math.round(value * 1000) / 10;
}
