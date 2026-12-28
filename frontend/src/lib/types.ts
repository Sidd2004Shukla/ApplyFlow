export interface User {
  id: string;
  email: string;
  full_name: string | null;
  gmail_connected: boolean;
  gmail_email: string | null;
  gmail_needs_reconnect: boolean;
  created_at?: string | null;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface UserSettings {
  id: string;
  email: string;
  full_name: string | null;
  gmail_connected: boolean;
  gmail_email: string | null;
  gmail_needs_reconnect: boolean;
  groq_has_key: boolean;
  groq_key_hint: string | null;
  gemini_has_key: boolean;
  gemini_key_hint: string | null;
  daily_send_cap: number;
  pacing_delay_seconds: number;
  global_pause: boolean;
  dry_run_mode: boolean;
  auto_ack_enabled: boolean;
  auto_ack_categories: string[];
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  phase: number;
  configured: Record<string, boolean>;
}

export type TemplateType = "initial_outreach" | "follow_up" | "reply_ack";

export interface EmailTemplate {
  id: string | null;
  template_type: TemplateType;
  name: string;
  subject: string;
  body: string;
  is_saved: boolean;
  updated_at: string | null;
}

export interface ResumeItem {
  id: string;
  label: string;
  category_tag: string;
  short_skill_summary: string;
  original_filename: string;
  file_size_bytes: number;
  version: number;
  is_default: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ContactItem {
  id: string;
  email: string;
  name: string | null;
  company: string | null;
  role: string | null;
  source: string | null;
  custom_hook: string | null;
  notes: string | null;
  selected_resume_tag: string | null;
  selected_resume_id: string | null;
  status: string;
  opted_out: boolean;
  last_contacted_at: string | null;
  next_follow_up_at: string | null;
  created_at: string | null;
}

export interface ParsedContactPreview {
  email: string;
  name: string | null;
  company: string | null;
  role: string | null;
  source: string | null;
  custom_hook: string | null;
  notes: string | null;
  validation: "valid" | "duplicate" | "invalid";
}

export interface DraftItem {
  id: string;
  contact_id: string;
  draft_type: string;
  recipient_email: string;
  subject: string;
  body_text: string;
  status: string;
  model_used: string | null;
  resume_id: string | null;
  resume_version: number | null;
  approved_at: string | null;
  sent_at: string | null;
  error_message: string | null;
  created_at: string | null;
  scheduled_for?: string | null;
  send_error?: string | null;
  contact_name: string | null;
  contact_company: string | null;
  contact_role: string | null;
  resume_label: string | null;
  resume_tag: string | null;
}

export interface DailyUsage {
  sent_today: number;
  queued_count: number;
  daily_cap: number;
}

export interface DashboardStats {
  contacts: number;
  drafts_pending: number;
  approved: number;
  sent: number;
  replies: number;
  needs_input: number;
  follow_ups_due: number;
  errors: number;
}

export interface AuditEventItem {
  id: number;
  event_type: string;
  entity_type: string | null;
  entity_id: string | null;
  model_used: string | null;
  metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface ThreadItem {
  id: string;
  contact_id: string | null;
  gmail_thread_id: string;
  subject: string | null;
  classification: string;
  summary: string | null;
  suggested_next_step: string | null;
  needs_user_input: boolean;
  last_message_at: string | null;
  contact_name: string | null;
  contact_email: string | null;
  contact_company: string | null;
  latest_message_preview?: string | null;
}

export interface ThreadMessageItem {
  id: string;
  direction: "inbound" | "outbound";
  sender_email: string;
  recipient_email: string;
  subject: string | null;
  body_text: string;
  sent_at: string | null;
}

export interface UserQuestionItem {
  id: string;
  thread_id: string | null;
  category: string;
  question: string;
  answer: string | null;
  status: string;
  created_at: string | null;
  thread_subject: string | null;
  thread_classification?: string | null;
  contact_email: string | null;
  contact_name: string | null;
  contact_company?: string | null;
  latest_message_body?: string | null;
}
