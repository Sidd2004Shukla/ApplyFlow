import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  FileText,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";

import { api } from "../lib/api";
import type {
  ContactItem,
  DailyUsage,
  DraftItem,
  ParsedContactPreview,
  ResumeItem,
} from "../lib/types";

function formatScheduledIst(iso?: string | null): string {
  if (!iso) return "Pending slot";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const now = new Date();
  const sameDay =
    d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" }) ===
    now.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" });
  const timeStr = d.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
  if (sameDay) return `Today, ${timeStr} IST`;
  const dateStr = d.toLocaleDateString("en-IN", {
    timeZone: "Asia/Kolkata",
    month: "short",
    day: "numeric",
  });
  return `${dateStr}, ${timeStr} IST`;
}

export function ContactsDraftsView() {
  const [tab, setTab] = useState<"contacts" | "drafts" | "queued">("contacts");
  const [contacts, setContacts] = useState<ContactItem[]>([]);
  const [drafts, setDrafts] = useState<DraftItem[]>([]);
  const [dailyUsage, setDailyUsage] = useState<DailyUsage>({
    sent_today: 0,
    queued_count: 0,
    daily_cap: 20,
  });
  const [resumes, setResumes] = useState<ResumeItem[]>([]);
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [selectedDraftIds, setSelectedDraftIds] = useState<string[]>([]);

  const [pasted, setPasted] = useState("");
  const [preview, setPreview] = useState<ParsedContactPreview[] | null>(null);
  const [selectedPreviewEmails, setSelectedPreviewEmails] = useState<string[]>([]);
  const [previewCounts, setPreviewCounts] = useState<{
    valid: number;
    duplicate: number;
    invalid: number;
  } | null>(null);

  const [editingDraftId, setEditingDraftId] = useState<string | null>(null);
  const [editSubject, setEditSubject] = useState("");
  const [editBody, setEditBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  async function refreshAll(query?: string) {
    try {
      const [cRes, dRes, rRes] = await Promise.all([
        api.getContacts(query),
        api.getDrafts(),
        api.getResumes(),
      ]);
      setContacts(cRes.items);
      setDrafts(dRes.items);
      if (dRes.daily_usage) setDailyUsage(dRes.daily_usage);
      setResumes(rRes.items);
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to load data",
      });
    }
  }

  useEffect(() => {
    refreshAll();
  }, []);

  async function handleParsePaste() {
    if (!pasted.trim()) return;
    setBusy(true);
    setBanner(null);
    try {
      const fd = new FormData();
      fd.append("pasted_text", pasted);
      const res = await api.parseContacts(fd);
      setPreview(res.items);
      setSelectedPreviewEmails(
        res.items.filter((i) => i.validation === "valid").map((i) => i.email)
      );
      setPreviewCounts(res.counts);
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to parse contacts",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleParseFile(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setBanner(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await api.parseContacts(fd);
      setPreview(res.items);
      setSelectedPreviewEmails(
        res.items.filter((i) => i.validation === "valid").map((i) => i.email)
      );
      setPreviewCounts(res.counts);
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to parse file",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleSavePreview() {
    if (!preview) return;
    const chosen = preview.filter(
      (p) => p.validation === "valid" && selectedPreviewEmails.includes(p.email)
    );
    if (chosen.length === 0) return;
    setBusy(true);
    setBanner(null);
    try {
      const res = await api.bulkSaveContacts(chosen);
      setPreview(null);
      setSelectedPreviewEmails([]);
      setPreviewCounts(null);
      setPasted("");
      await refreshAll(search);
      setBanner({
        type: "ok",
        text: `Imported ${res.saved} contact(s) (${res.skipped} duplicate/skipped).`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to save contacts",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleGenerateDrafts(ids: string[]) {
    if (ids.length === 0) return;
    setBusy(true);
    setBanner(null);
    try {
      const res = await api.generateDrafts(ids, "initial_outreach");
      setSelectedIds([]);
      await refreshAll(search);
      setTab("drafts");
      setBanner({
        type: "ok",
        text: `Created ${res.created} draft(s) for approval (${res.skipped} skipped).`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to generate drafts",
      });
    } finally {
      setBusy(false);
    }
  }

  function startEditDraft(d: DraftItem) {
    setEditingDraftId(d.id);
    setEditSubject(d.subject);
    setEditBody(d.body_text);
  }

  async function handleApprove(d: DraftItem) {
    setBusy(true);
    setBanner(null);
    try {
      const isEditing = editingDraftId === d.id;
      if (isEditing) {
        await api.updateDraft(d.id, { subject: editSubject, body_text: editBody });
      }
      const res = await api.decideDraft(d.id, isEditing ? "edited_and_approved" : "approved");
      setEditingDraftId(null);
      await refreshAll(search);
      setTab("queued");
      setBanner({
        type: "ok",
        text: `Scheduled for ${d.recipient_email} → ${formatScheduledIst(res.scheduled_for)}`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Approval failed",
      });
    } finally {
      setBusy(false);
    }
  }

  const handleReject = async (id: string) => {
    setBusy(true);
    try {
      await api.decideDraft(id, "rejected");
      await refreshAll(search);
    } finally {
      setBusy(false);
    }
  };

  async function handleSend(d: DraftItem) {
    setBusy(true);
    setBanner(null);
    try {
      const res = await api.sendDraft(d.id);
      await refreshAll(search);
      setBanner({
        type: "ok",
        text: res.dry_run
          ? `Dry-run simulated send logged for ${d.recipient_email} (no real email sent).`
          : `Sent one-to-one email to ${d.recipient_email} via Gmail!`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Send failed",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelQueued(d: DraftItem) {
    setBusy(true);
    setBanner(null);
    try {
      await api.cancelQueuedDraft(d.id);
      await refreshAll(search);
      setBanner({
        type: "ok",
        text: `Returned draft for ${d.recipient_email} back to Approval Queue.`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to cancel queued email",
      });
    } finally {
      setBusy(false);
    }
  }

  async function handleBulkQueueDrafts(ids: string[]) {
    if (ids.length === 0) return;
    setBusy(true);
    setBanner(null);
    try {
      const res = await api.queueBulkDrafts(ids);
      setSelectedDraftIds([]);
      await refreshAll(search);
      setTab("queued");
      setBanner({
        type: "ok",
        text: `Queued ${res.queued} email(s) between 9:00 AM–5:00 PM IST${
          res.last_scheduled_for
            ? ` (last slot: ${formatScheduledIst(res.last_scheduled_for)})`
            : ""
        }.`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to queue drafts",
      });
    } finally {
      setBusy(false);
    }
  }

  const pendingCount = drafts.filter((d) => d.status === "pending_approval").length;
  const queuedDrafts = drafts.filter((d) => d.status === "queued" || d.status === "error");
  const visibleDrafts =
    tab === "queued"
      ? queuedDrafts
      : drafts.filter((d) => d.status !== "queued");
  const resumeTags = Array.from(new Set(resumes.map((r) => r.category_tag)));

  return (
    <div className="space-y-5 max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Contacts &amp; Drip-Send Queue
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            One-to-one outreach only—approved emails are automatically spaced out and queued.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-800">
            Sent today: {dailyUsage.sent_today} / {dailyUsage.daily_cap}
          </span>

          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1">
            <button
              type="button"
              onClick={() => setTab("contacts")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                tab === "contacts"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Contacts ({contacts.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("drafts")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                tab === "drafts"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Approval Queue ({pendingCount})
            </button>
            <button
              type="button"
              onClick={() => setTab("queued")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                tab === "queued"
                  ? "bg-indigo-600 text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Scheduled ({queuedDrafts.length})
            </button>
          </div>
        </div>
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

      {tab === "contacts" ? (
        <div className="space-y-5">
          {/* Import Box */}
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-semibold text-slate-900">
                Import Contacts (CSV, XLSX, or Paste)
              </div>
              <label className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 px-3 py-1.5 text-xs font-medium text-indigo-700 cursor-pointer">
                <Upload className="h-3.5 w-3.5" />
                Upload CSV / XLSX
                <input
                  type="file"
                  accept=".csv,.xlsx"
                  className="hidden"
                  onChange={(e) => handleParseFile(e.target.files?.[0])}
                />
              </label>
            </div>

            <textarea
              rows={3}
              value={pasted}
              onChange={(e) => setPasted(e.target.value)}
              placeholder={"name@company.com"}
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono focus:border-indigo-500 focus:outline-none"
            />
            <div className="flex justify-end">
              <button
                type="button"
                disabled={busy || !pasted.trim()}
                onClick={handleParsePaste}
                className="rounded-xl bg-slate-900 hover:bg-slate-800 disabled:opacity-50 px-4 py-1.5 text-xs font-medium text-white"
              >
                Validate &amp; Preview
              </button>
            </div>

            {preview && previewCounts && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="text-emerald-700 font-medium">
                      {previewCounts.valid} valid
                    </span>
                    <span className="text-amber-700 font-medium">
                      {previewCounts.duplicate} duplicate
                    </span>
                    <span className="text-red-700 font-medium">
                      {previewCounts.invalid} invalid
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        setPreview(null);
                        setSelectedPreviewEmails([]);
                        setPreviewCounts(null);
                      }}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-600"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={busy || selectedPreviewEmails.length === 0}
                      onClick={handleSavePreview}
                      className="rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 px-3 py-1 text-xs font-medium text-white"
                    >
                      Save {selectedPreviewEmails.length} Selected
                    </button>
                  </div>
                </div>
                <div className="max-h-40 overflow-y-auto bg-white rounded-lg border border-slate-200">
                  <table className="w-full text-left text-[11px]">
                    <thead className="bg-slate-100 sticky top-0">
                      <tr>
                        <th className="px-2.5 py-1.5 w-8">
                          <input
                            type="checkbox"
                            aria-label="Select all valid contacts"
                            checked={
                              previewCounts.valid > 0 &&
                              selectedPreviewEmails.length === previewCounts.valid
                            }
                            onChange={(e) =>
                              setSelectedPreviewEmails(
                                e.target.checked
                                  ? preview
                                      .filter((i) => i.validation === "valid")
                                      .map((i) => i.email)
                                  : []
                              )
                            }
                            className="accent-indigo-600"
                          />
                        </th>
                        <th className="px-2.5 py-1.5">Email</th>
                        <th className="px-2.5 py-1.5">Name</th>
                        <th className="px-2.5 py-1.5">Company</th>
                        <th className="px-2.5 py-1.5">Role</th>
                        <th className="px-2.5 py-1.5">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {preview.map((p, i) => (
                        <tr key={i}>
                          <td className="px-2.5 py-1">
                            <input
                              type="checkbox"
                              disabled={p.validation !== "valid"}
                              checked={selectedPreviewEmails.includes(p.email)}
                              onChange={(e) =>
                                setSelectedPreviewEmails((prev) =>
                                  e.target.checked
                                    ? [...prev, p.email]
                                    : prev.filter((em) => em !== p.email)
                                )
                              }
                              className="accent-indigo-600"
                            />
                          </td>
                          <td className="px-2.5 py-1 font-mono">{p.email || "—"}</td>
                          <td className="px-2.5 py-1">{p.name || "—"}</td>
                          <td className="px-2.5 py-1">{p.company || "—"}</td>
                          <td className="px-2.5 py-1">{p.role || "—"}</td>
                          <td className="px-2.5 py-1 capitalize font-medium">
                            <span
                              className={
                                p.validation === "valid"
                                  ? "text-emerald-700"
                                  : p.validation === "duplicate"
                                  ? "text-amber-700"
                                  : "text-red-700"
                              }
                            >
                              {p.validation}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          {/* Contacts Table */}
          <div className="rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-100 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 flex-1 min-w-[200px]">
                <Search className="h-4 w-4 text-slate-400" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    refreshAll(e.target.value);
                  }}
                  placeholder="Search email, name, company, role..."
                  className="flex-1 text-xs focus:outline-none"
                />
              </div>
              {selectedIds.length > 0 && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleGenerateDrafts(selectedIds)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 px-3 py-1.5 text-xs font-medium text-white"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Generate Drafts ({selectedIds.length})
                </button>
              )}
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                  <tr>
                    <th className="px-3 py-2.5 w-8">
                      {(() => {
                        const selectable = contacts.filter((c) => !c.opted_out);
                        const allSelected =
                          selectable.length > 0 &&
                          selectable.every((c) => selectedIds.includes(c.id));
                        return (
                          <input
                            type="checkbox"
                            aria-label="Select all contacts"
                            disabled={selectable.length === 0}
                            checked={allSelected}
                            onChange={(e) =>
                              setSelectedIds(
                                e.target.checked ? selectable.map((c) => c.id) : []
                              )
                            }
                            className="accent-indigo-600"
                          />
                        );
                      })()}
                    </th>
                    <th className="px-3 py-2.5">Contact</th>
                    <th className="px-3 py-2.5">Company / Role</th>
                    <th className="px-3 py-2.5">Resume Tag</th>
                    <th className="px-3 py-2.5">Status</th>
                    <th className="px-3 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {contacts.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                        No contacts yet. Import a CSV, XLSX, or pasted list above.
                      </td>
                    </tr>
                  ) : (
                    contacts.map((c) => (
                      <tr key={c.id} className="hover:bg-slate-50/70">
                        <td className="px-3 py-2">
                          <input
                            type="checkbox"
                            disabled={c.opted_out}
                            checked={selectedIds.includes(c.id)}
                            onChange={(e) =>
                              setSelectedIds((prev) =>
                                e.target.checked
                                  ? [...prev, c.id]
                                  : prev.filter((id) => id !== c.id)
                              )
                            }
                            className="accent-indigo-600"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <div className="font-medium text-slate-900">
                            {c.name || <span className="text-slate-400 italic">No name</span>}
                          </div>
                          <div className="font-mono text-[11px] text-slate-500">{c.email}</div>
                        </td>
                        <td className="px-3 py-2">
                          <div className="text-slate-800">{c.company || "—"}</div>
                          <div className="text-[11px] text-slate-500">{c.role || "—"}</div>
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={c.selected_resume_tag || ""}
                            onChange={async (e) => {
                              await api.updateContact(c.id, {
                                selected_resume_tag: e.target.value,
                              });
                              refreshAll(search);
                            }}
                            className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-mono"
                          >
                            <option value="">Auto (AI)</option>
                            {resumeTags.map((tag) => (
                              <option key={tag} value={tag}>
                                {tag}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="px-3 py-2">
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium capitalize text-slate-700">
                            {c.status.replace("_", " ")}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right space-x-1.5 whitespace-nowrap">
                          {!c.opted_out && (
                            <button
                              type="button"
                              onClick={() => handleGenerateDrafts([c.id])}
                              className="rounded-lg border border-indigo-200 bg-indigo-50 hover:bg-indigo-100 px-2.5 py-1 text-[11px] font-medium text-indigo-700"
                            >
                              Draft
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={async () => {
                              await api.deleteContact(c.id);
                              refreshAll(search);
                            }}
                            className="rounded-lg border border-red-200 p-1 text-red-600 hover:bg-red-50 align-middle"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        /* Approval Queue & Scheduled Drip Queue */
        <div className="space-y-4">
          {tab === "drafts" && (() => {
            const pendingDrafts = visibleDrafts.filter((d) => d.status === "pending_approval");
            if (pendingDrafts.length === 0) return null;
            const allPendingSelected = pendingDrafts.every((d) =>
              selectedDraftIds.includes(d.id)
            );
            return (
              <div className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={allPendingSelected}
                    onChange={(e) =>
                      setSelectedDraftIds(
                        e.target.checked ? pendingDrafts.map((d) => d.id) : []
                      )
                    }
                    className="accent-indigo-600"
                  />
                  Select all ({pendingDrafts.length})
                </label>

                <button
                  type="button"
                  disabled={busy || selectedDraftIds.length === 0}
                  onClick={() => handleBulkQueueDrafts(selectedDraftIds)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 px-3.5 py-1.5 text-xs font-medium text-white"
                >
                  <Check className="h-3.5 w-3.5" />
                  Send Selected to Queue ({selectedDraftIds.length})
                </button>
              </div>
            );
          })()}

          {visibleDrafts.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-500">
              {tab === "queued"
                ? "No scheduled emails. Select drafts to queue between 9:00 AM–5:00 PM IST."
                : "No drafts yet. Select contacts and click Generate Drafts."}
            </div>
          ) : (
            visibleDrafts.map((d) => {
              const isEditing = editingDraftId === d.id;
              return (
                <div
                  key={d.id}
                  className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-start gap-2.5">
                      {d.status === "pending_approval" && (
                        <input
                          type="checkbox"
                          checked={selectedDraftIds.includes(d.id)}
                          onChange={(e) =>
                            setSelectedDraftIds((prev) =>
                              e.target.checked
                                ? [...prev, d.id]
                                : prev.filter((id) => id !== d.id)
                            )
                          }
                          className="accent-indigo-600 mt-1"
                        />
                      )}
                      <div>
                      <div className="text-sm font-semibold text-slate-900">
                        To: {d.contact_name ? `${d.contact_name} ` : ""}
                        <span className="font-mono text-xs text-slate-500">
                          &lt;{d.recipient_email}&gt;
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5 mt-1">
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold uppercase text-slate-600">
                          {d.status.replace("_", " ")}
                        </span>
                        {d.status === "queued" && d.scheduled_for && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-[10px] font-semibold text-amber-800">
                            <Clock className="h-3 w-3" />
                            Scheduled: {formatScheduledIst(d.scheduled_for)}
                          </span>
                        )}
                        {d.resume_label && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 border border-indigo-200 px-2 py-0.5 text-[10px] font-medium text-indigo-700">
                            <FileText className="h-3 w-3" />
                            {d.resume_label} ({d.resume_tag} v{d.resume_version})
                          </span>
                        )}
                        {d.model_used && (
                          <span className="text-[10px] text-slate-400 font-mono">
                            via {d.model_used}
                          </span>
                        )}
                      </div>
                      </div>
                    </div>

                    {d.status === "pending_approval" && (
                      <div className="flex items-center gap-2">
                        {!isEditing && (
                          <button
                            type="button"
                            onClick={() => startEditDraft(d)}
                            className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            Edit
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleReject(d.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50"
                        >
                          <X className="h-3.5 w-3.5" />
                          Reject
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleApprove(d)}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white"
                        >
                          <Check className="h-3.5 w-3.5" />
                          {isEditing ? "Save & Schedule" : "Approve & Schedule"}
                        </button>
                      </div>
                    )}

                    {(d.status === "queued" || d.status === "error") && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleCancelQueued(d)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Cancel / Return to Draft
                      </button>
                    )}

                    {d.status === "approved" && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleSend(d)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-3.5 py-1.5 text-xs font-medium text-white"
                      >
                        Send (1-to-1)
                      </button>
                    )}
                  </div>

                  {(d.send_error || d.error_message) && (
                    <div className="rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
                      Send error: {d.send_error || d.error_message}
                    </div>
                  )}

                  {isEditing ? (
                    <div className="space-y-2">
                      <input
                        type="text"
                        value={editSubject}
                        onChange={(e) => setEditSubject(e.target.value)}
                        className="w-full rounded-xl border border-slate-300 px-3 py-1.5 text-sm font-medium"
                      />
                      <textarea
                        rows={7}
                        value={editBody}
                        onChange={(e) => setEditBody(e.target.value)}
                        className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-mono leading-relaxed"
                      />
                    </div>
                  ) : (
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-2 text-xs">
                      <div className="border-b border-slate-200 pb-1.5 font-medium text-slate-800">
                        Subject: {d.subject}
                      </div>
                      <pre className="whitespace-pre-wrap font-sans text-slate-700 leading-relaxed">
                        {d.body_text}
                      </pre>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
