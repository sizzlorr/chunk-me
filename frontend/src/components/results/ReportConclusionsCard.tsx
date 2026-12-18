import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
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

  useEffect(() => {
    setTitle(report.title);
    setConclusions(report.conclusions_md);
    setIsPublic(report.is_public);
    setEditError(null);
  }, [report.id, report.title, report.conclusions_md, report.is_public, editing]);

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

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/55 p-4">
      {editing ? (
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-indigo-300">
              Edit Benchmark Report
            </h2>
          </div>
          {editError && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/35 px-3 py-2 text-xs text-rose-200">
              {editError}
            </div>
          )}
          <div className="space-y-2">
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-slate-300">Report Title</span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={200}
                className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-slate-300">Conclusions (Markdown)</span>
              <textarea
                value={conclusions}
                onChange={(e) => setConclusions(e.target.value)}
                rows={6}
                className="w-full rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 focus:border-cyan-500 focus:outline-none"
              />
            </label>
            {userRole === "admin" && (
              <label className="inline-flex items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={isPublic}
                  onChange={(e) => setIsPublic(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                />
                <span>Publicly visible at /results/{report.slug ?? report.id}</span>
              </label>
            )}
          </div>
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onCancelEdit}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-300 hover:text-white"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving || !title.trim()}
              onClick={() => void handleSave()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/20 px-3 py-1.5 text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30 disabled:opacity-50"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              <span>Save Changes</span>
            </button>
          </div>
        </div>
      ) : (
        <div className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Experiment Conclusions
          </h2>
          <div className="prose prose-invert prose-sm max-w-none text-xs leading-relaxed text-slate-200">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              skipHtml
              urlTransform={safeMarkdownUrlTransform}
              components={{
                img: SafeMarkdownImage,
                a: SafeMarkdownLink,
              }}
            >
              {report.conclusions_md}
            </ReactMarkdown>
          </div>
        </div>
      )}
    </section>
  );
}
