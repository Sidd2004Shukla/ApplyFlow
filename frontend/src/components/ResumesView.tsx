import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  Star,
  Trash2,
  Upload,
} from "lucide-react";

import { api } from "../lib/api";
import type { ResumeItem } from "../lib/types";

const PRESET_TAGS = ["ai", "react", "backend", "general"];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function ResumesView() {
  const [resumes, setResumes] = useState<ResumeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const [label, setLabel] = useState("");
  const [tag, setTag] = useState("backend");
  const [summary, setSummary] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [file, setFile] = useState<File | null>(null);

  async function load() {
    try {
      const data = await api.getResumes();
      setResumes(data.items);
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to load resumes",
      });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleUpload(e: FormEvent) {
    e.preventDefault();
    if (!file) {
      setBanner({ type: "err", text: "Please choose a PDF file to upload." });
      return;
    }
    setUploading(true);
    setBanner(null);
    try {
      const fd = new FormData();
      fd.append("label", label.trim());
      fd.append("category_tag", tag.trim().toLowerCase());
      fd.append("short_skill_summary", summary.trim());
      fd.append("is_default", String(isDefault));
      fd.append("file", file);

      await api.uploadResume(fd);
      setLabel("");
      setSummary("");
      setIsDefault(false);
      setFile(null);
      await load();
      setBanner({ type: "ok", text: "Resume PDF uploaded and encrypted in Neon." });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Upload failed",
      });
    } finally {
      setUploading(false);
    }
  }

  async function handleSetDefault(id: string) {
    setBanner(null);
    try {
      await api.updateResume(id, { is_default: true });
      await load();
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to update default resume",
      });
    }
  }

  async function handleDelete(id: string) {
    setBanner(null);
    try {
      await api.deleteResume(id);
      setResumes((prev) => prev.filter((r) => r.id !== id));
      setBanner({ type: "ok", text: "Resume deleted." });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to delete resume",
      });
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Multi-Resume Library</h2>
        <p className="text-xs text-slate-500 mt-0.5">
          Token-saving design: when choosing a resume for a contact, the AI only reads each resume&apos;s{" "}
          <code className="font-mono">{"{category_tag, short_skill_summary}"}</code>—never the full PDF text.
        </p>
      </div>

      {banner && (
        <div
          className={`rounded-xl border px-4 py-2.5 text-xs flex items-center gap-2 ${
            banner.type === "ok"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : "bg-red-50 border-red-200 text-red-700"
          }`}
        >
          {banner.type === "ok" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{banner.text}</span>
        </div>
      )}

      {/* Upload Form */}
      <form
        onSubmit={handleUpload}
        className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4"
      >
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Upload className="h-4 w-4 text-indigo-600" />
          Upload Resume PDF (Max 5 MB)
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Label
            </label>
            <input
              type="text"
              required
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="e.g. Backend Java & Spring Resume"
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Category Tag
            </label>
            <div className="flex items-center gap-2">
              <input
                type="text"
                required
                value={tag}
                onChange={(e) => setTag(e.target.value)}
                placeholder="ai, react, backend, general"
                className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm font-mono focus:border-indigo-500 focus:outline-none"
              />
              <div className="hidden md:flex gap-1">
                {PRESET_TAGS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setTag(preset)}
                    className={`rounded-lg px-2 py-1 text-[11px] font-mono border ${
                      tag === preset
                        ? "border-indigo-500 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 text-slate-500 hover:bg-slate-50"
                    }`}
                  >
                    {preset}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1">
            Short Skill Summary (3–4 concise bullet points for AI resume selection)
          </label>
          <textarea
            rows={3}
            required
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            placeholder={"- Python, FastAPI, PostgreSQL, REST APIs\n- React, TypeScript, Tailwind CSS\n- AWS, Docker, CI/CD pipelines"}
            className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-4">
            <input
              type="file"
              accept="application/pdf,.pdf"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="text-xs text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-indigo-700 hover:file:bg-indigo-100"
            />
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={isDefault}
                onChange={(e) => setIsDefault(e.target.checked)}
                className="h-3.5 w-3.5 accent-indigo-600"
              />
              Set as default
            </label>
          </div>

          <button
            type="submit"
            disabled={uploading}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-4 py-2 text-xs font-medium text-white"
          >
            <Upload className="h-3.5 w-3.5" />
            {uploading ? "Uploading..." : "Upload PDF"}
          </button>
        </div>
      </form>

      {/* Saved Resumes Grid */}
      {loading ? (
        <div className="text-sm text-slate-500">Loading resumes...</div>
      ) : resumes.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-500">
          No resumes uploaded yet. Upload 1–4 role-specific PDFs above so the AI can pick the best match automatically.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {resumes.map((r) => (
            <div
              key={r.id}
              className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col gap-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-start gap-2.5 min-w-0">
                  <div className="h-9 w-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
                    <FileText className="h-4.5 w-4.5" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-900 truncate">
                      {r.label}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 mt-0.5">
                      <span className="font-mono text-[10px] font-semibold px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200">
                        {r.category_tag}
                      </span>
                      <span className="text-[11px] text-slate-400">
                        v{r.version} • {formatBytes(r.file_size_bytes)}
                      </span>
                      {r.is_default && (
                        <span className="inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                          <Star className="h-2.5 w-2.5 fill-amber-500" />
                          Default
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              </div>

              <pre className="text-[11px] text-slate-600 whitespace-pre-wrap font-sans bg-slate-50 border border-slate-100 rounded-xl p-2.5 flex-1">
                {r.short_skill_summary}
              </pre>

              <div className="flex items-center justify-between pt-1 border-t border-slate-100">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() =>
                      api.downloadResume(r.id, r.original_filename).catch((err) =>
                        setBanner({
                          type: "err",
                          text: err instanceof Error ? err.message : "Download failed",
                        })
                      )
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <Download className="h-3 w-3" />
                    PDF
                  </button>
                  {!r.is_default && (
                    <button
                      type="button"
                      onClick={() => handleSetDefault(r.id)}
                      className="rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                    >
                      Make Default
                    </button>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => handleDelete(r.id)}
                  className="rounded-lg border border-red-200 p-1.5 text-red-600 hover:bg-red-50"
                  title="Delete resume"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
