import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Eye,
  Loader2,
  Pencil,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiClient } from "../../api/client";
import type { BenchmarkReportDetail, SessionRole } from "../../api/types";
import {
  SafeMarkdownImage,
  SafeMarkdownLink,
  safeMarkdownUrlTransform,
} from "../../utils/safeMarkdown";

interface ReportConclusionsCardProps {
  report: BenchmarkReportDetail;
  editing: boolean;
  userRole: SessionRole | null;
  onCancelEdit: () => void;
  onUpdated: (updated: BenchmarkReportDetail) => void;
}

interface ConclusionsSection {
  id: string;
  title: string;
  normalizedKey: string;
}

function stripInlineMarkdown(raw: string): string {
  return raw
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/(\*\*|__)(.*?)\1/g, "$2")
    .replace(/(\*|_)(.*?)\1/g, "$2")
    .replace(/\s+/g, " ")
    .trim();
}

function extractNodeText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") {
    return String(node);
  }
  if (Array.isArray(node)) {
    return node.map(extractNodeText).join("");
  }
  if (typeof node === "object" && node !== null && "props" in node) {
    const props = (node as { props?: { children?: ReactNode } }).props;
    if (props && "children" in props) {
      return extractNodeText(props.children);
    }
  }
  return "";
}

function slugifyHeading(text: string): string {
  const slug = text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "section";
}

function parseConclusionsSections(markdown: string): ConclusionsSection[] {
  const lines = markdown.split(/\r?\n/);
  const sections: ConclusionsSection[] = [];
  let inFence = false;

  for (const line of lines) {
    const trimmed = line.trimStart();
    if (trimmed.startsWith("```") || trimmed.startsWith("~~~")) {
      inFence = !inFence;
      continue;
    }
    if (inFence || !trimmed.startsWith("## ")) {
      continue;
    }
    const rawHeading = trimmed.slice(3).trim();
    const title = stripInlineMarkdown(rawHeading);
    if (!title) {
      continue;
    }
    sections.push({
      id: `conclusions-sec-${sections.length}-${slugifyHeading(title)}`,
      title,
      normalizedKey: title.toLowerCase(),
    });
  }
  return sections;
}

function normalizeTableLineBreaks(markdown: string): string {
  const lines = markdown.split(/\r?\n/);
  let inFence = false;
  return lines
    .map((line) => {
      const trimmed = line.trimStart();
      if (trimmed.startsWith("```") || trimmed.startsWith("~~~")) {
        inFence = !inFence;
        return line;
      }
      if (!inFence && trimmed.startsWith("|")) {
        return line.replace(/<br\s*\/?>/gi, " · ");
      }
      return line;
    })
    .join("\n");
}

function estimateReadMinutes(markdown: string): number {
  const words = markdown.trim().split(/\s+/).filter(Boolean).length;
  return Math.max(1, Math.ceil(words / 220));
}

function isLongConclusions(markdown: string): boolean {
  return markdown.length > 900 || markdown.split(/\r?\n/).length > 14;
}

interface ConclusionsMarkdownProps {
  markdown: string;
  headingIdByKey?: ReadonlyMap<string, string>;
}

function ConclusionsMarkdown({ markdown, headingIdByKey }: ConclusionsMarkdownProps) {
  const prepared = useMemo(() => normalizeTableLineBreaks(markdown), [markdown]);

  const components = useMemo<Components>(
    () => ({
      h1({ children }) {
        return (
          <h1 className="mb-4 border-b border-[var(--border-subtle)] pb-2.5 text-lg font-semibold tracking-tight text-[var(--text-primary)] first:mt-0">
            {children}
          </h1>
        );
      },
      h2({ children }) {
        const headingId = headingIdByKey?.get(extractNodeText(children).trim().toLowerCase());
        return (
          <h2
            id={headingId}
            className="mt-7 mb-3 flex scroll-mt-24 items-center gap-2.5 border-b border-[var(--border-subtle)] pb-2 text-sm font-semibold tracking-tight text-[var(--text-primary)] first:mt-0"
          >
            <span
              aria-hidden="true"
              className="h-4 w-1 shrink-0 rounded-full bg-[var(--accent-primary)]"
            />
            <span>{children}</span>
          </h2>
        );
      },
      h3({ children }) {
        return (
          <h3 className="mt-5 mb-2 text-[13px] font-semibold text-[var(--side-b)] first:mt-0">
            {children}
          </h3>
        );
      },
      h4({ children }) {
        return (
          <h4 className="mt-4 mb-1.5 text-xs font-semibold text-[var(--text-secondary)]">
            {children}
          </h4>
        );
      },
      p({ children }) {
        return (
          <p className="my-2.5 text-[13.5px] leading-relaxed text-[var(--text-primary)] first:mt-0 last:mb-0">
            {children}
          </p>
        );
      },
      strong({ children }) {
        return <strong className="font-semibold text-[var(--text-primary)]">{children}</strong>;
      },
      em({ children }) {
        return <em className="italic text-[var(--text-secondary)]">{children}</em>;
      },
      ul({ children }) {
        return (
          <ul className="my-2.5 list-disc space-y-1.5 pl-5 text-[13.5px] leading-relaxed text-[var(--text-primary)] marker:text-[var(--accent-primary)] [&_ol]:my-1.5 [&_ul]:my-1.5">
            {children}
          </ul>
        );
      },
      ol({ children }) {
        return (
          <ol className="my-2.5 list-decimal space-y-1.5 pl-5 text-[13.5px] leading-relaxed text-[var(--text-primary)] marker:font-mono marker:text-xs marker:text-[var(--text-muted)] [&_ol]:my-1.5 [&_ul]:my-1.5">
            {children}
          </ol>
        );
      },
      li({ children }) {
        return <li className="pl-0.5 [&>p]:my-1">{children}</li>;
      },
      blockquote({ children }) {
        return (
          <blockquote className="my-4 rounded-xl border border-[var(--border-subtle)] border-l-4 border-l-[var(--accent-primary)] bg-[var(--accent-soft)] px-4 py-3 text-[13px] leading-relaxed text-[var(--text-primary)] [&>p]:my-1">
            {children}
          </blockquote>
        );
      },
      hr() {
        return <hr className="my-6 border-0 border-t border-[var(--border-subtle)]" />;
      },
      table({ children }) {
        return (
          <div className="my-4 overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <table className="my-0 block w-full min-w-[480px] border-collapse text-left text-xs tabular-nums">
              {children}
            </table>
          </div>
        );
      },
      thead({ children }) {
        return (
          <thead className="border-b border-[var(--border-subtle)] bg-[var(--bg-surface-elevated)]">
            {children}
          </thead>
        );
      },
      tbody({ children }) {
        return <tbody className="divide-y divide-[var(--border-subtle)]">{children}</tbody>;
      },
      tr({ children }) {
        return (
          <tr className="transition-colors hover:bg-[var(--bg-hover)]">{children}</tr>
        );
      },
      th({ children, style }) {
        return (
          <th
            style={style?.textAlign ? { textAlign: style.textAlign } : undefined}
            className="px-3 py-2.5 text-[11px] font-medium text-[var(--text-secondary)]"
          >
            {children}
          </th>
        );
      },
      td({ children, style }) {
        return (
          <td
            style={style?.textAlign ? { textAlign: style.textAlign } : undefined}
            className="px-3 py-2 align-top text-xs leading-snug text-[var(--text-primary)]"
          >
            {children}
          </td>
        );
      },
      pre({ children }) {
        return (
          <pre className="my-3.5 overflow-x-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--code-bg)] p-3.5 font-mono text-xs leading-relaxed text-[var(--text-primary)] [&_code]:border-0 [&_code]:bg-transparent [&_code]:p-0 [&_code]:text-inherit">
            {children}
          </pre>
        );
      },
      code({ children }) {
        return (
          <code className="rounded-md bg-[var(--bg-surface-elevated)] px-1.5 py-0.5 font-mono text-[11.5px] text-[var(--text-primary)]">
            {children}
          </code>
        );
      },
      a: SafeMarkdownLink,
      img: SafeMarkdownImage,
    }),
    [headingIdByKey]
  );

  return (
    <div className="chunkme-prose max-w-none break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        urlTransform={safeMarkdownUrlTransform}
        components={components}
      >
        {prepared}
      </ReactMarkdown>
    </div>
  );
}

export function ReportConclusionsCard({
  report,
  editing,
  userRole,
  onCancelEdit,
  onUpdated,
}: ReportConclusionsCardProps) {
  const [title, setTitle] = useState(report.title);
  const [conclusions, setConclusions] = useState(report.conclusions_md);
  const [isPublic, setIsPublic] = useState(report.is_public);
  const [saving, setSaving] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const [editTab, setEditTab] = useState<"write" | "preview">("write");
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setTitle(report.title);
    setConclusions(report.conclusions_md);
    setIsPublic(report.is_public);
    setEditError(null);
    setEditTab("write");
  }, [report.id, report.title, report.conclusions_md, report.is_public, editing]);

  useEffect(() => {
    setExpanded(false);
  }, [report.id]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const sections = useMemo(
    () => parseConclusionsSections(report.conclusions_md),
    [report.conclusions_md]
  );

  const headingIdByKey = useMemo(() => {
    const map = new Map<string, string>();
    for (const section of sections) {
      if (!map.has(section.normalizedKey)) {
        map.set(section.normalizedKey, section.id);
      }
    }
    return map;
  }, [sections]);

  const readMinutes = useMemo(
    () => estimateReadMinutes(report.conclusions_md),
    [report.conclusions_md]
  );

  const collapsible = useMemo(
    () => isLongConclusions(report.conclusions_md),
    [report.conclusions_md]
  );

  if (!editing && report.conclusions_md.trim().length === 0) {
    return null;
  }

  async function handleSave() {
    setSaving(true);
    setEditError(null);
    try {
      const updated = await apiClient.updateResult(report.slug ?? report.id, {
        title: title.trim(),
        conclusions_md: conclusions,
        ...(userRole === "admin" ? { is_public: isPublic } : {}),
      });
      onUpdated(updated);
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "Failed to save report updates.");
    } finally {
      setSaving(false);
    }
  }

  async function handleCopyMarkdown() {
    try {
      await navigator.clipboard?.writeText(report.conclusions_md);
      setCopied(true);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => {
        setCopied(false);
        copyTimerRef.current = null;
      }, 1800);
    } catch {
      // Clipboard API may be blocked in sandboxed iframes or non-secure origins.
    }
  }

  function handleJumpToSection(sectionId: string) {
    if (collapsible && !expanded) {
      setExpanded(true);
    }
    window.requestAnimationFrame(() => {
      document.getElementById(sectionId)?.scrollIntoView({
        behavior: "smooth",
        block: "start",
      });
    });
  }

  return (
    <section className="overflow-hidden rounded-[20px] border border-[var(--border-subtle)] bg-[var(--bg-pane)] [box-shadow:var(--shadow-pane)]">
      {editing ? (
        <div className="space-y-4 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-[13px] font-medium text-[var(--text-secondary)]">
              Edit benchmark report
            </h2>
          </div>
          {editError && (
            <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--status-danger-soft)] px-3 py-2 text-xs text-[var(--status-danger)]">
              {editError}
            </div>
          )}
          <div className="space-y-3">
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--text-secondary)]">Report title</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={200}
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2 text-xs text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
              />
            </label>
            <div className="space-y-1.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-[var(--text-secondary)]">
                  Conclusions (Markdown)
                </span>
                <div className="inline-flex rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-0.5">
                  <button
                    type="button"
                    onClick={() => setEditTab("write")}
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                      editTab === "write"
                        ? "bg-[var(--bg-surface-elevated)] text-[var(--text-primary)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Pencil className="h-3 w-3" />
                    <span>Write</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditTab("preview")}
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                      editTab === "preview"
                        ? "bg-[var(--accent-soft)] text-[var(--accent-primary)]"
                        : "text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                    }`}
                  >
                    <Eye className="h-3 w-3" />
                    <span>Preview</span>
                  </button>
                </div>
              </div>
              {editTab === "write" ? (
                <textarea
                  value={conclusions}
                  onChange={(e) => setConclusions(e.target.value)}
                  rows={14}
                  className="w-full resize-y rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2.5 font-mono text-xs leading-relaxed text-[var(--text-primary)] focus:border-[var(--accent-primary)] focus:outline-none"
                />
              ) : (
                <div className="min-h-[280px] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4">
                  {conclusions.trim() ? (
                    <ConclusionsMarkdown markdown={conclusions} />
                  ) : (
                    <p className="text-xs italic text-[var(--text-muted)]">
                      Nothing to preview yet.
                    </p>
                  )}
                </div>
              )}
            </div>
            {userRole === "admin" && (
              <label className="inline-flex items-center gap-2 text-xs text-[var(--text-secondary)]">
                <input
                  type="checkbox"
                  checked={isPublic}
                  onChange={(e) => setIsPublic(e.target.checked)}
                  className="rounded border-[var(--border-strong)] accent-[var(--accent-primary)]"
                />
                <span>Publicly visible at /results/{report.slug ?? report.id}</span>
              </label>
            )}
          </div>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onCancelEdit}
              className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving || !title.trim()}
              onClick={() => void handleSave()}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-full bg-[var(--accent-primary)] px-4 py-1.5 text-xs font-semibold text-[var(--accent-on-primary)] hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              <span>Save Changes</span>
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] px-5 py-3">
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="rounded-xl bg-[var(--accent-soft)] p-1.5 text-[var(--accent-primary)]">
                <BookOpen className="h-3.5 w-3.5" />
              </div>
              <h2 className="text-[13px] font-medium text-[var(--text-primary)]">
                Experiment conclusions
              </h2>
              <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-medium text-[var(--text-muted)]">
                <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5">
                  ~{readMinutes} min read
                </span>
                {sections.length > 0 && (
                  <span className="rounded-full bg-[var(--bg-surface-elevated)] px-2 py-0.5">
                    {sections.length} {sections.length === 1 ? "section" : "sections"}
                  </span>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleCopyMarkdown()}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                {copied ? (
                  <>
                    <Check className="h-3 w-3 text-[var(--status-success)]" />
                    <span className="text-[var(--status-success)]">Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" />
                    <span>Copy MD</span>
                  </>
                )}
              </button>
              {collapsible && (
                <button
                  type="button"
                  aria-expanded={expanded}
                  onClick={() => setExpanded((prev) => !prev)}
                  className="inline-flex cursor-pointer items-center gap-1 rounded-full bg-[var(--accent-soft)] px-2.5 py-1 text-[11px] font-medium text-[var(--accent-primary)] transition hover:opacity-85"
                >
                  {expanded ? (
                    <>
                      <span>Collapse</span>
                      <ChevronUp className="h-3.5 w-3.5" />
                    </>
                  ) : (
                    <>
                      <span>Expand</span>
                      <ChevronDown className="h-3.5 w-3.5" />
                    </>
                  )}
                </button>
              )}
            </div>
          </div>

          {sections.length >= 2 && (
            <nav
              aria-label="Conclusions sections"
              className="flex flex-wrap items-center gap-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/60 px-5 py-2"
            >
              {sections.map((section) => (
                <button
                  key={section.id}
                  type="button"
                  onClick={() => handleJumpToSection(section.id)}
                  className="cursor-pointer rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                >
                  {section.title}
                </button>
              ))}
            </nav>
          )}

          {collapsible && !expanded ? (
            <div className="relative max-h-[420px] overflow-hidden px-5 py-4 sm:px-6 sm:py-5">
              <ConclusionsMarkdown
                markdown={report.conclusions_md}
                headingIdByKey={headingIdByKey}
              />
              <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-end justify-center bg-gradient-to-t from-[var(--bg-pane)] via-[var(--bg-pane)]/95 to-transparent pt-20 pb-4">
                <button
                  type="button"
                  onClick={() => setExpanded(true)}
                  className="pointer-events-auto inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface-elevated)] px-4 py-1.5 text-xs font-medium text-[var(--accent-primary)] [box-shadow:var(--shadow-floating)] transition hover:bg-[var(--bg-hover)]"
                >
                  <span>Read full conclusions</span>
                  <ChevronDown className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="px-5 py-4 sm:px-6 sm:py-5">
                <ConclusionsMarkdown
                  markdown={report.conclusions_md}
                  headingIdByKey={headingIdByKey}
                />
              </div>
              {collapsible && expanded && (
                <div className="flex justify-center border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] py-2.5">
                  <button
                    type="button"
                    onClick={() => setExpanded(false)}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-pane)] px-3.5 py-1 text-xs font-medium text-[var(--text-secondary)] transition hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                  >
                    <ChevronUp className="h-3.5 w-3.5" />
                    <span>Collapse conclusions</span>
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
