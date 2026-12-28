import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Eye, Save } from "lucide-react";

import { api } from "../lib/api";
import type { EmailTemplate, TemplateType } from "../lib/types";

const PLACEHOLDERS = ["{{name}}", "{{company}}", "{{role}}", "{{custom_hook}}"];

const SAMPLE_DATA: Record<string, string> = {
  "{{name}}": "Priya",
  "{{company}}": "Acme AI",
  "{{role}}": "Software Engineer (Backend)",
  "{{custom_hook}}":
    "I really admired your recent engineering post on scaling event pipelines.",
};

function renderPreview(text: string): string {
  return Object.entries(SAMPLE_DATA).reduce(
    (acc, [token, value]) => acc.split(token).join(value),
    text
  );
}

export function TemplatesView() {
  const [templates, setTemplates] = useState<EmailTemplate[]>([]);
  const [activeType, setActiveType] = useState<TemplateType>("initial_outreach");
  const [showPreview, setShowPreview] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  useEffect(() => {
    api
      .getTemplates()
      .then((res) => setTemplates(res.items))
      .catch((err) =>
        setBanner({
          type: "err",
          text: err instanceof Error ? err.message : "Failed to load templates",
        })
      )
      .finally(() => setLoading(false));
  }, []);

  const current = templates.find((t) => t.template_type === activeType);

  function updateCurrent(patch: Partial<EmailTemplate>) {
    setTemplates((prev) =>
      prev.map((t) => (t.template_type === activeType ? { ...t, ...patch } : t))
    );
  }

  function insertPlaceholder(token: string) {
    if (!current) return;
    updateCurrent({ body: `${current.body}${current.body.endsWith(" ") ? "" : " "}${token}` });
  }

  async function handleSave() {
    if (!current) return;
    setSaving(true);
    setBanner(null);
    try {
      const saved = await api.saveTemplate(current.template_type, {
        name: current.name,
        subject: current.subject,
        body: current.body,
      });
      setTemplates((prev) =>
        prev.map((t) => (t.template_type === saved.template_type ? saved : t))
      );
      setBanner({ type: "ok", text: `"${saved.name}" template saved.` });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to save template",
      });
    } finally {
      setSaving(false);
    }
  }

  if (loading || !current) {
    return <div className="text-sm text-slate-500">Loading templates...</div>;
  }

  return (
    <div className="space-y-5 max-w-4xl">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Email Templates</h2>
        <p className="text-xs text-slate-500 mt-0.5">
          Templates work cleanly with <strong>email-only contacts</strong>—no name, company, role, or notes required. Placeholders below are completely optional.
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

      {/* Template Type Tabs */}
      <div className="flex flex-wrap gap-2">
        {templates.map((tpl) => {
          const active = tpl.template_type === activeType;
          return (
            <button
              key={tpl.template_type}
              type="button"
              onClick={() => {
                setActiveType(tpl.template_type);
                setBanner(null);
              }}
              className={`rounded-xl border px-3.5 py-2 text-xs font-medium flex items-center gap-2 transition-colors ${
                active
                  ? "border-indigo-600 bg-indigo-600 text-white"
                  : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
              }`}
            >
              <span>{tpl.name}</span>
              <span
                className={`text-[10px] px-1.5 py-0.5 rounded-full ${
                  active
                    ? "bg-white/20 text-white"
                    : tpl.is_saved
                    ? "bg-emerald-50 text-emerald-700"
                    : "bg-slate-100 text-slate-500"
                }`}
              >
                {tpl.is_saved ? "saved" : "default"}
              </span>
            </button>
          );
        })}
      </div>

      {/* Editor Card */}
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Template Name
            </label>
            <input
              type="text"
              value={current.name}
              onChange={(e) => updateCurrent({ name: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Subject Line
            </label>
            <input
              type="text"
              value={current.subject}
              onChange={(e) => updateCurrent({ subject: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
            <label className="text-xs font-medium text-slate-700">Email Body</label>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-slate-400">Insert:</span>
              {PLACEHOLDERS.map((token) => (
                <button
                  key={token}
                  type="button"
                  onClick={() => insertPlaceholder(token)}
                  className="rounded-md border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 px-2 py-0.5 text-[11px] font-mono text-indigo-700 transition-colors"
                >
                  {token}
                </button>
              ))}
            </div>
          </div>

          {showPreview ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2 text-sm">
              <div className="text-xs text-slate-500 border-b border-slate-200 pb-2">
                <strong>Subject:</strong> {renderPreview(current.subject)}
              </div>
              <pre className="whitespace-pre-wrap font-sans text-slate-800 leading-relaxed">
                {renderPreview(current.body)}
              </pre>
            </div>
          ) : (
            <textarea
              rows={9}
              value={current.body}
              onChange={(e) => updateCurrent({ body: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm font-mono leading-relaxed focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
          )}
        </div>

        <div className="flex items-center justify-between pt-1">
          <button
            type="button"
            onClick={() => setShowPreview((p) => !p)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 px-3.5 py-2 text-xs font-medium text-slate-700"
          >
            <Eye className="h-3.5 w-3.5" />
            {showPreview ? "Back to Editor" : "Preview with Sample Data"}
          </button>

          <button
            type="button"
            disabled={saving}
            onClick={handleSave}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-4 py-2 text-xs font-medium text-white"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Saving..." : "Save Template"}
          </button>
        </div>
      </div>
    </div>
  );
}
