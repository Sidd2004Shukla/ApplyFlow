import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  HelpCircle,
  Inbox,
  MailCheck,
  Send,
  Users,
} from "lucide-react";

import { api } from "../lib/api";
import type { AuditEventItem, DashboardStats } from "../lib/types";

export function DashboardView() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [audit, setAudit] = useState<AuditEventItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([api.getDashboardStats(), api.getAuditEvents()])
      .then(([s, a]) => {
        setStats(s);
        setAudit(a.items);
      })
      .finally(() => setLoading(false));
  }, []);

  async function handleExport() {
    const data = await api.exportData();
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "outreach-export.json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  if (loading || !stats) {
    return <div className="text-sm text-slate-500">Loading dashboard...</div>;
  }

  const cards = [
    { label: "Contacts", value: stats.contacts, icon: Users, color: "bg-indigo-50 text-indigo-600" },
    { label: "Drafts Pending", value: stats.drafts_pending, icon: Clock, color: "bg-amber-50 text-amber-600" },
    { label: "Approved", value: stats.approved, icon: CheckCircle2, color: "bg-sky-50 text-sky-600" },
    { label: "Sent / Dry-Run", value: stats.sent, icon: Send, color: "bg-emerald-50 text-emerald-600" },
    { label: "Replies", value: stats.replies, icon: Inbox, color: "bg-violet-50 text-violet-600" },
    { label: "Needs Input", value: stats.needs_input, icon: HelpCircle, color: "bg-orange-50 text-orange-600" },
    { label: "Follow-Ups Due", value: stats.follow_ups_due, icon: MailCheck, color: "bg-teal-50 text-teal-600" },
    { label: "Errors", value: stats.errors, icon: AlertCircle, color: "bg-red-50 text-red-600" },
  ];

  return (
    <div className="space-y-6 max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Dashboard Overview</h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Real-time pipeline metrics and immutable audit trail scoped to your account.
          </p>
        </div>
        <button
          type="button"
          onClick={handleExport}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 px-3.5 py-2 text-xs font-medium text-slate-700"
        >
          <Download className="h-3.5 w-3.5" />
          Export My Data (JSON)
        </button>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3.5">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <div
              key={c.label}
              className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-medium text-slate-500">{c.label}</span>
                <span className={`h-7 w-7 rounded-lg flex items-center justify-center ${c.color}`}>
                  <Icon className="h-3.5 w-3.5" />
                </span>
              </div>
              <div className="text-2xl font-semibold text-slate-900 tabular-nums">
                {c.value}
              </div>
            </div>
          );
        })}
      </div>

      {/* Audit Log */}
      <div className="rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100 text-sm font-semibold text-slate-900">
          Recent Audit Events
        </div>
        <div className="overflow-x-auto max-h-96">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 sticky top-0">
              <tr>
                <th className="px-4 py-2.5">Event</th>
                <th className="px-4 py-2.5">Model</th>
                <th className="px-4 py-2.5">Details</th>
                <th className="px-4 py-2.5 text-right">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {audit.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-8 text-center text-slate-400">
                    No audit events yet.
                  </td>
                </tr>
              ) : (
                audit.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2 font-mono text-[11px] font-medium text-slate-800">
                      {ev.event_type}
                    </td>
                    <td className="px-4 py-2 font-mono text-[11px] text-slate-500">
                      {ev.model_used || "—"}
                    </td>
                    <td className="px-4 py-2 text-[11px] text-slate-600 truncate max-w-xs">
                      {Object.keys(ev.metadata || {}).length > 0
                        ? JSON.stringify(ev.metadata)
                        : "—"}
                    </td>
                    <td className="px-4 py-2 text-[11px] text-slate-400 text-right whitespace-nowrap">
                      {ev.created_at ? new Date(ev.created_at).toLocaleString() : "—"}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
