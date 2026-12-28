import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  HelpCircle,
  Inbox,
  Mail,
  RefreshCw,
  Send,
} from "lucide-react";

import { api } from "../lib/api";
import type { ThreadItem, ThreadMessageItem, UserQuestionItem } from "../lib/types";

export function InboxQuestionsView() {
  const [tab, setTab] = useState<"threads" | "questions">("threads");
  const [threads, setThreads] = useState<ThreadItem[]>([]);
  const [questions, setQuestions] = useState<UserQuestionItem[]>([]);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [expandedThreadId, setExpandedThreadId] = useState<string | null>(null);
  const [threadMessages, setThreadMessages] = useState<Record<string, ThreadMessageItem[]>>({});
  const [syncing, setSyncing] = useState(false);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  async function toggleThreadMessages(threadId: string) {
    if (expandedThreadId === threadId) {
      setExpandedThreadId(null);
      return;
    }
    setExpandedThreadId(threadId);
    if (!threadMessages[threadId]) {
      try {
        const res = await api.getThreadMessages(threadId);
        setThreadMessages((prev) => ({ ...prev, [threadId]: res.items }));
      } catch (err) {
        setBanner({
          type: "err",
          text: err instanceof Error ? err.message : "Failed to load messages",
        });
      }
    }
  }

  async function load() {
    try {
      const [tRes, qRes] = await Promise.all([api.getThreads(), api.getQuestions()]);
      setThreads(tRes.items);
      setQuestions(qRes.items);
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to load inbox",
      });
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleSyncNow() {
    setSyncing(true);
    setBanner(null);
    try {
      const res = await api.syncMyInbox();
      await load();
      setBanner({
        type: res.status === "ok" ? "ok" : "err",
        text:
          res.status === "ok"
            ? `Sync complete — processed ${res.processed} new reply(ies).`
            : res.detail || `Sync status: ${res.status}`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Sync failed",
      });
    } finally {
      setSyncing(false);
    }
  }

  async function handleAnswer(qId: string) {
    const val = (answers[qId] || "").trim();
    if (!val) return;
    setBanner(null);
    try {
      const res = await api.answerQuestion(qId, val);
      setAnswers((prev) => ({ ...prev, [qId]: "" }));
      await load();
      setBanner({
        type: "ok",
        text: res.draft_created
          ? "Answer saved and a reply draft was queued for your approval."
          : "Answer saved.",
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to submit answer",
      });
    }
  }

  const pendingQuestions = questions.filter((q) => q.status === "pending").length;

  return (
    <div className="space-y-5 max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">
            Inbox &amp; Human-in-the-Loop Questions
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            All incoming email content is treated as untrusted plain text. Missing personal facts are queued for your answer—never invented.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={syncing}
            onClick={handleSyncNow}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-3.5 py-2 text-xs font-medium text-white"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncing ? "animate-spin" : ""}`} />
            {syncing ? "Syncing..." : "Sync Gmail Now"}
          </button>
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

      <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1">
        <button
          type="button"
          onClick={() => setTab("threads")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium ${
            tab === "threads" ? "bg-indigo-600 text-white" : "text-slate-600"
          }`}
        >
          <Inbox className="h-3.5 w-3.5" />
          Replies ({threads.length})
        </button>
        <button
          type="button"
          onClick={() => setTab("questions")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-medium ${
            tab === "questions" ? "bg-indigo-600 text-white" : "text-slate-600"
          }`}
        >
          <HelpCircle className="h-3.5 w-3.5" />
          Needs Input ({pendingQuestions})
        </button>
      </div>

      {tab === "threads" ? (
        threads.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-500">
            No synced recruiter replies yet. Connect Gmail and click <strong>Sync Gmail Now</strong> (or schedule <code className="font-mono">POST /api/inbox/sync</code> with <code className="font-mono">X-CRON-SECRET</code>).
          </div>
        ) : (
          <div className="space-y-3">
            {threads.map((t) => (
              <div
                key={t.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm space-y-2"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-sm font-semibold text-slate-900">
                      {t.subject || "(No subject)"}
                    </div>
                    <div className="text-xs text-slate-500">
                      {t.contact_name ? `${t.contact_name} • ` : ""}
                      <span className="font-mono">{t.contact_email || "Unknown sender"}</span>
                      {t.contact_company ? ` (${t.contact_company})` : ""}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="rounded-full bg-indigo-50 border border-indigo-200 px-2.5 py-0.5 text-[10px] font-mono font-semibold text-indigo-700">
                      {t.classification}
                    </span>
                    {t.needs_user_input && (
                      <span className="rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                        Needs Input
                      </span>
                    )}
                  </div>
                </div>
                {t.summary && <p className="text-xs text-slate-700">{t.summary}</p>}
                {t.latest_message_preview && expandedThreadId !== t.id && (
                  <div className="text-xs text-slate-800 bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-3 max-h-72 overflow-y-auto whitespace-pre-wrap leading-relaxed">
                    {t.latest_message_preview}
                  </div>
                )}
                {t.suggested_next_step && (
                  <p className="text-[11px] text-slate-500 bg-indigo-50/50 border border-indigo-100 rounded-lg px-3 py-1.5">
                    <strong>Suggested next step:</strong> {t.suggested_next_step}
                  </p>
                )}

                <button
                  type="button"
                  onClick={() => toggleThreadMessages(t.id)}
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-700 pt-1"
                >
                  {expandedThreadId === t.id ? (
                    <ChevronDown className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronRight className="h-3.5 w-3.5" />
                  )}
                  <Mail className="h-3.5 w-3.5" />
                  {expandedThreadId === t.id ? "Hide Full Message" : "View Full Reply Message"}
                </button>

                {expandedThreadId === t.id && (
                  <div className="space-y-2.5 pt-2 border-t border-slate-100">
                    {(threadMessages[t.id] || []).length === 0 ? (
                      <div className="text-xs text-slate-400">Loading messages...</div>
                    ) : (
                      (threadMessages[t.id] || []).map((m) => (
                        <div
                          key={m.id}
                          className={`rounded-xl border p-3.5 text-xs space-y-1.5 ${
                            m.direction === "inbound"
                              ? "bg-slate-50 border-slate-200"
                              : "bg-indigo-50/50 border-indigo-200"
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 border-b border-slate-200/70 pb-1.5">
                            <span>
                              <strong className="uppercase text-[10px] mr-1.5">
                                {m.direction}
                              </strong>
                              <span className="font-mono">{m.sender_email}</span>
                            </span>
                            <span>
                              {m.sent_at ? new Date(m.sent_at).toLocaleString() : ""}
                            </span>
                          </div>
                          <pre className="whitespace-pre-wrap font-sans text-slate-800 leading-relaxed">
                            {m.body_text || "(Empty message body)"}
                          </pre>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )
      ) : questions.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center text-xs text-slate-500">
          No pending personal-fact questions right now.
        </div>
      ) : (
        <div className="space-y-4">
          {questions.map((q) => (
            <div
              key={q.id}
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-3"
            >
              {/* Clear sender / subject header so user knows exactly who they are replying to */}
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-3">
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Replying To:
                    </span>
                    <span className="text-sm font-semibold text-slate-900">
                      {q.contact_name ? `${q.contact_name} ` : ""}
                      <span className="font-mono text-xs text-indigo-700 bg-indigo-50 border border-indigo-200 px-2 py-0.5 rounded-md">
                        {q.contact_email || "Unknown sender"}
                      </span>
                    </span>
                    {q.contact_company && (
                      <span className="text-xs text-slate-500">({q.contact_company})</span>
                    )}
                  </div>
                  <div className="text-xs text-slate-600">
                    <strong className="text-slate-500">Subject:</strong>{" "}
                    {q.thread_subject || "(No subject)"}
                  </div>
                </div>

                <div className="flex items-center gap-1.5">
                  <span className="rounded-md bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] font-mono font-semibold text-amber-800">
                    {q.category}
                  </span>
                  {q.thread_classification && (
                    <span className="rounded-md bg-slate-100 border border-slate-200 px-2 py-0.5 text-[10px] font-mono text-slate-600">
                      {q.thread_classification}
                    </span>
                  )}
                  <span className="text-[10px] uppercase font-semibold text-slate-400 ml-1">
                    {q.status}
                  </span>
                </div>
              </div>

              {/* Full incoming reply body right inside the question card */}
              {q.latest_message_body && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 space-y-1.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                    What They Wrote
                  </div>
                  <pre className="max-h-60 overflow-y-auto whitespace-pre-wrap font-sans text-xs text-slate-800 leading-relaxed">
                    {q.latest_message_body}
                  </pre>
                </div>
              )}

              <p className="text-sm font-medium text-slate-900">{q.question}</p>

              {q.status === "pending" ? (
                <div className="space-y-2">
                  <textarea
                    rows={3}
                    value={answers[q.id] || ""}
                    onChange={(e) =>
                      setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                    }
                    placeholder="Write your reply here... Clicking 'Answer & Draft' will queue a reply draft to this sender for your final approval."
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-xs leading-relaxed focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
                  />
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={!(answers[q.id] || "").trim()}
                      onClick={() => handleAnswer(q.id)}
                      className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 px-4 py-2 text-xs font-medium text-white"
                    >
                      <Send className="h-3.5 w-3.5" />
                      Answer &amp; Draft Reply
                    </button>
                  </div>
                </div>
              ) : (
                <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-xs text-emerald-800">
                  <strong>Answered:</strong> {q.answer}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
