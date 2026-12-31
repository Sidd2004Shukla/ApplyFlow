import type {
  AuditEventItem,
  AuthResponse,
  ContactItem,
  DailyUsage,
  DashboardStats,
  DraftItem,
  EmailTemplate,
  HealthResponse,
  ParsedContactPreview,
  ResumeItem,
  TemplateType,
  ThreadItem,
  ThreadMessageItem,
  User,
  UserQuestionItem,
  UserSettings,
} from "./types";

const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || "/api").replace(
  /\/$/,
  ""
);

const TOKEN_KEY = "outreach_agent_jwt";

export function getToken(): string | null {
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) {
    window.localStorage.setItem(TOKEN_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_KEY);
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") {
        msg = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        msg = data.detail[0].msg;
      }
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health() {
    return request<HealthResponse>("/health");
  },
  register(email: string, password: string, full_name?: string) {
    return request<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, full_name: full_name || null }),
    });
  },
  login(email: string, password: string) {
    return request<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },
  me() {
    return request<User>("/auth/me");
  },
  getSettings() {
    return request<UserSettings>("/settings");
  },
  updateSettings(patch: Partial<UserSettings>) {
    return request<UserSettings>("/settings", {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },
  saveByokKey(provider: "openrouter" | "groq" | "gemini", api_key: string) {
    return request<UserSettings>("/settings/keys", {
      method: "PUT",
      body: JSON.stringify({ provider, api_key }),
    });
  },
  deleteByokKey(provider: "openrouter" | "groq" | "gemini") {
    return request<UserSettings>(`/settings/keys/${provider}`, {
      method: "DELETE",
    });
  },
  getGmailConnectUrl() {
    return request<{ auth_url: string }>("/auth/gmail/connect");
  },
  disconnectGmail() {
    return request<{ connected: boolean }>("/auth/gmail/disconnect", {
      method: "POST",
    });
  },
  getTemplates() {
    return request<{ items: EmailTemplate[] }>("/templates");
  },
  saveTemplate(
    templateType: TemplateType,
    payload: { name: string; subject: string; body: string }
  ) {
    return request<EmailTemplate>(`/templates/${templateType}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  getResumes() {
    return request<{ items: ResumeItem[] }>("/resumes");
  },
  async uploadResume(formData: FormData): Promise<ResumeItem> {
    const token = getToken();
    const res = await fetch(`${API_BASE}/resumes`, {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      body: formData,
    });
    if (!res.ok) {
      let msg = `Upload failed (${res.status})`;
      try {
        const data = await res.json();
        if (typeof data?.detail === "string") {
        msg = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        msg = data.detail[0].msg;
      }
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return res.json() as Promise<ResumeItem>;
  },
  updateResume(
    resumeId: string,
    patch: {
      label?: string;
      category_tag?: string;
      short_skill_summary?: string;
      is_default?: boolean;
    }
  ) {
    return request<ResumeItem>(`/resumes/${resumeId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },
  deleteResume(resumeId: string) {
    return request<{ deleted: boolean }>(`/resumes/${resumeId}`, {
      method: "DELETE",
    });
  },
  async downloadResume(resumeId: string, filename: string): Promise<void> {
    const token = getToken();
    const res = await fetch(`${API_BASE}/resumes/${resumeId}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    });
    if (!res.ok) throw new Error(`Download failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  },
  getContacts(search?: string) {
    const q = search ? `?search=${encodeURIComponent(search)}` : "";
    return request<{ items: ContactItem[] }>(`/contacts${q}`);
  },
  async parseContacts(formData: FormData): Promise<{
    items: ParsedContactPreview[];
    counts: { valid: number; duplicate: number; invalid: number };
  }> {
    const token = getToken();
    const res = await fetch(`${API_BASE}/contacts/parse`, {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      body: formData,
    });
    if (!res.ok) {
      let msg = `Parse failed (${res.status})`;
      try {
        const data = await res.json();
        if (typeof data?.detail === "string") {
        msg = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        msg = data.detail[0].msg;
      }
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return res.json();
  },
  bulkSaveContacts(contacts: Partial<ParsedContactPreview>[]) {
    return request<{ saved: number; skipped: number }>("/contacts/bulk", {
      method: "POST",
      body: JSON.stringify({ contacts }),
    });
  },
  updateContact(
    contactId: string,
    patch: { selected_resume_tag?: string; opted_out?: boolean; custom_hook?: string; notes?: string }
  ) {
    return request<{ updated: boolean }>(`/contacts/${contactId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },
  deleteContact(contactId: string) {
    return request<{ deleted: boolean }>(`/contacts/${contactId}`, {
      method: "DELETE",
    });
  },
  getDrafts(status?: string) {
    const q = status ? `?status=${encodeURIComponent(status)}` : "";
    return request<{ items: DraftItem[]; daily_usage?: DailyUsage }>(`/drafts${q}`);
  },
  generateDrafts(contact_ids: string[], draft_type: "initial_outreach" | "follow_up") {
    return request<{ created: number; skipped: number }>("/drafts/generate", {
      method: "POST",
      body: JSON.stringify({ contact_ids, draft_type }),
    });
  },
  updateDraft(draftId: string, patch: { subject?: string; body_text?: string; resume_id?: string }) {
    return request<{ updated: boolean }>(`/drafts/${draftId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },
  decideDraft(
    draftId: string,
    decision: "approved" | "edited_and_approved" | "rejected",
    reviewer_note?: string
  ) {
    return request<{ status: string; scheduled_for?: string }>(`/drafts/${draftId}/decision`, {
      method: "POST",
      body: JSON.stringify({ decision, reviewer_note }),
    });
  },
  approveAndQueueDraft(draftId: string) {
    return request<{ status: string; scheduled_for: string }>(`/outreach/${draftId}/approve`, {
      method: "POST",
    });
  },
  queueBulkDrafts(draft_ids: string[]) {
    return request<{ queued: number; skipped: number; last_scheduled_for?: string | null }>(
      "/outreach/queue-bulk",
      {
        method: "POST",
        body: JSON.stringify({ draft_ids }),
      }
    );
  },
  cancelQueuedDraft(draftId: string) {
    return request<{ status: string }>(`/outreach/${draftId}/cancel`, {
      method: "POST",
    });
  },
  sendDraft(draftId: string) {
    return request<{ status: string; dry_run: boolean; gmail_message_id?: string }>(
      `/drafts/${draftId}/send`,
      { method: "POST" }
    );
  },
  syncMyInbox() {
    return request<{ status: string; processed: number; detail?: string }>("/inbox/sync/me", {
      method: "POST",
    });
  },
  getThreads() {
    return request<{ items: ThreadItem[] }>("/inbox/threads");
  },
  getThreadMessages(threadId: string) {
    return request<{ items: ThreadMessageItem[] }>(`/inbox/threads/${threadId}/messages`);
  },
  getQuestions() {
    return request<{ items: UserQuestionItem[] }>("/inbox/questions");
  },
  answerQuestion(questionId: string, answer: string) {
    return request<{ answered: boolean; draft_created: boolean }>(
      `/inbox/questions/${questionId}/answer`,
      { method: "POST", body: JSON.stringify({ answer }) }
    );
  },
  getDashboardStats() {
    return request<DashboardStats>("/dashboard/stats");
  },
  getAuditEvents() {
    return request<{ items: AuditEventItem[] }>("/dashboard/audit");
  },
  exportData() {
    return request<Record<string, unknown>>("/dashboard/export");
  },
};
