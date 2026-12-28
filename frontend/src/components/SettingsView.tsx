import { useEffect, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  KeyRound,
  Mail,
  PauseCircle,
  RefreshCw,
  Save,
  ShieldCheck,
  Trash2,
  Unplug,
} from "lucide-react";

import { api } from "../lib/api";
import type { UserSettings } from "../lib/types";

interface SettingsViewProps {
  onSettingsChanged?: (settings: UserSettings) => void;
}

export function SettingsView({ onSettingsChanged }: SettingsViewProps) {
  const [settings, setSettings] = useState<UserSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [banner, setBanner] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const [groqKey, setGroqKey] = useState("");
  const [geminiKey, setGeminiKey] = useState("");
  const [saving, setSaving] = useState(false);
  const [connectingGmail, setConnectingGmail] = useState(false);

  async function load() {
    setLoading(true);
    try {
      const data = await api.getSettings();
      setSettings(data);
      onSettingsChanged?.(data);
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to load settings",
      });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const params = new URLSearchParams(window.location.search);
    const gmailStatus = params.get("gmail");
    if (gmailStatus === "connected") {
      setBanner({ type: "ok", text: "Gmail connected successfully via OAuth 2.0." });
      window.history.replaceState({}, "", window.location.pathname);
    } else if (gmailStatus === "error") {
      setBanner({
        type: "err",
        text: `Gmail connection failed (${params.get("reason") || "unknown error"}).`,
      });
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, []);

  async function handleConnectGmail() {
    setConnectingGmail(true);
    setBanner(null);
    try {
      const { auth_url } = await api.getGmailConnectUrl();
      window.location.href = auth_url;
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Unable to start Gmail OAuth",
      });
      setConnectingGmail(false);
    }
  }

  async function handleDisconnectGmail() {
    setBanner(null);
    try {
      await api.disconnectGmail();
      await load();
      setBanner({ type: "ok", text: "Gmail disconnected and OAuth tokens removed." });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to disconnect Gmail",
      });
    }
  }

  async function handleSaveKey(provider: "groq" | "gemini", e: FormEvent) {
    e.preventDefault();
    const value = (provider === "groq" ? groqKey : geminiKey).trim();
    if (!value) return;
    setBanner(null);
    try {
      const updated = await api.saveByokKey(provider, value);
      setSettings(updated);
      onSettingsChanged?.(updated);
      if (provider === "groq") setGroqKey("");
      else setGeminiKey("");
      setBanner({
        type: "ok",
        text: `${provider.toUpperCase()} API key encrypted and saved.`,
      });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to save key",
      });
    }
  }

  async function handleDeleteKey(provider: "groq" | "gemini") {
    setBanner(null);
    try {
      const updated = await api.deleteByokKey(provider);
      setSettings(updated);
      onSettingsChanged?.(updated);
      setBanner({ type: "ok", text: `Removed stored ${provider.toUpperCase()} key.` });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to delete key",
      });
    }
  }

  async function handleSaveSafeguards(e: FormEvent) {
    e.preventDefault();
    if (!settings) return;
    setSaving(true);
    setBanner(null);
    try {
      const updated = await api.updateSettings({
        full_name: settings.full_name,
        daily_send_cap: settings.daily_send_cap,
        pacing_delay_seconds: settings.pacing_delay_seconds,
        global_pause: settings.global_pause,
        dry_run_mode: settings.dry_run_mode,
        auto_ack_enabled: settings.auto_ack_enabled,
        auto_ack_categories: settings.auto_ack_categories,
      });
      setSettings(updated);
      onSettingsChanged?.(updated);
      setBanner({ type: "ok", text: "Safeguard & pacing settings saved." });
    } catch (err) {
      setBanner({
        type: "err",
        text: err instanceof Error ? err.message : "Failed to save settings",
      });
    } finally {
      setSaving(false);
    }
  }

  if (loading || !settings) {
    return <div className="text-sm text-slate-500">Loading settings...</div>;
  }

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h2 className="text-lg font-semibold text-slate-900">Settings &amp; Connections</h2>
        <p className="text-xs text-slate-500 mt-0.5">
          All OAuth tokens and optional BYOK API keys are encrypted at rest with Fernet and never returned to the browser.
        </p>
      </div>

      {banner && (
        <div
          className={`rounded-xl border px-4 py-3 text-xs flex items-center gap-2 ${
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

      {/* 1. Gmail OAuth 2.0 Card */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
              <Mail className="h-5 w-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-slate-900">
                Gmail Connection (OAuth 2.0)
              </h3>
              <p className="text-xs text-slate-500">
                {settings.gmail_connected
                  ? `Connected as ${settings.gmail_email || settings.email}`
                  : "No Gmail account connected yet. Passwords are never collected."}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {settings.gmail_connected && (
              <button
                type="button"
                onClick={handleDisconnectGmail}
                className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 bg-white hover:bg-red-50 px-3 py-2 text-xs font-medium text-red-600 transition-colors"
              >
                <Unplug className="h-3.5 w-3.5" />
                Disconnect
              </button>
            )}
            <button
              type="button"
              disabled={connectingGmail}
              onClick={handleConnectGmail}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-4 py-2 text-xs font-medium text-white transition-colors"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              {connectingGmail
                ? "Redirecting..."
                : settings.gmail_needs_reconnect
                ? "Reconnect Gmail"
                : settings.gmail_connected
                ? "Reconnect"
                : "Connect Gmail"}
            </button>
          </div>
        </div>

        <p className="text-[11px] text-slate-500 bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2">
          In Google OAuth <strong>Testing mode</strong>, refresh tokens expire every 7 days. When that happens, a <strong>Reconnect Gmail</strong> banner appears automatically at the top of the app.
        </p>
      </section>

      {/* 2. Optional BYOK AI Keys */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
        <div className="flex items-center gap-2.5">
          <KeyRound className="h-4.5 w-4.5 text-indigo-600" />
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Optional AI API Keys (BYOK)
            </h3>
            <p className="text-xs text-slate-500">
              Paste your own free OpenRouter or Gemini key to avoid sharing one rate-limit bucket.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Groq */}
          <form
            onSubmit={(e) => handleSaveKey("groq", e)}
            className="rounded-xl border border-slate-200 p-4 space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-800">OpenRouter (Primary)</span>
              <span
                className={`text-[11px] font-mono px-2 py-0.5 rounded-full border ${
                  settings.groq_has_key
                    ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                    : "bg-slate-100 border-slate-200 text-slate-500"
                }`}
              >
                {settings.groq_has_key ? settings.groq_key_hint : "Platform default"}
              </span>
            </div>
            <input
              type="password"
              value={groqKey}
              onChange={(e) => setGroqKey(e.target.value)}
              placeholder="sk-or-v1-..."
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-mono focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
            <div className="flex items-center gap-2">
              <button
                type="submit"
                disabled={!groqKey.trim()}
                className="flex-1 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-white text-xs font-medium py-1.5"
              >
                Save Key
              </button>
              {settings.groq_has_key && (
                <button
                  type="button"
                  onClick={() => handleDeleteKey("groq")}
                  className="rounded-lg border border-red-200 px-2.5 py-1.5 text-red-600 hover:bg-red-50"
                  title="Delete OpenRouter key"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </form>

          {/* Gemini */}
          <form
            onSubmit={(e) => handleSaveKey("gemini", e)}
            className="rounded-xl border border-slate-200 p-4 space-y-3"
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-800">Gemini (Fallback)</span>
              <span
                className={`text-[11px] font-mono px-2 py-0.5 rounded-full border ${
                  settings.gemini_has_key
                    ? "bg-emerald-50 border-emerald-200 text-emerald-700"
                    : "bg-slate-100 border-slate-200 text-slate-500"
                }`}
              >
                {settings.gemini_has_key ? settings.gemini_key_hint : "Platform default"}
              </span>
            </div>
            <input
              type="password"
              value={geminiKey}
              onChange={(e) => setGeminiKey(e.target.value)}
              placeholder="AIza..."
              className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-mono focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20"
            />
            <div className="flex items-center gap-2">
              <button
                type="submit"
                disabled={!geminiKey.trim()}
                className="flex-1 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-white text-xs font-medium py-1.5"
              >
                Save Key
              </button>
              {settings.gemini_has_key && (
                <button
                  type="button"
                  onClick={() => handleDeleteKey("gemini")}
                  className="rounded-lg border border-red-200 px-2.5 py-1.5 text-red-600 hover:bg-red-50"
                  title="Delete Gemini key"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </form>
        </div>
      </section>

      {/* 3. Sending Safeguards */}
      <form
        onSubmit={handleSaveSafeguards}
        className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4"
      >
        <div className="flex items-center gap-2.5">
          <ShieldCheck className="h-4.5 w-4.5 text-emerald-600" />
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Sending Safeguards &amp; Pacing
            </h3>
            <p className="text-xs text-slate-500">
              Approval-required by default for every outbound one-to-one email.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Daily Send Cap (1–200)
            </label>
            <input
              type="number"
              min={1}
              max={200}
              value={settings.daily_send_cap}
              onChange={(e) =>
                setSettings({ ...settings, daily_send_cap: Number(e.target.value) })
              }
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">
              Pacing Delay (seconds, 10–600)
            </label>
            <input
              type="number"
              min={10}
              max={600}
              value={settings.pacing_delay_seconds}
              onChange={(e) =>
                setSettings({
                  ...settings,
                  pacing_delay_seconds: Number(e.target.value),
                })
              }
              className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
        </div>

        <div className="space-y-2.5 pt-1">
          <label className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-4 py-3 cursor-pointer">
            <div>
              <div className="text-xs font-semibold text-slate-900">
                Dry-Run / Test Mode
              </div>
              <div className="text-[11px] text-slate-500">
                Simulate sends and log them without dispatching real emails.
              </div>
            </div>
            <input
              type="checkbox"
              checked={settings.dry_run_mode}
              onChange={(e) =>
                setSettings({ ...settings, dry_run_mode: e.target.checked })
              }
              className="h-4 w-4 accent-indigo-600"
            />
          </label>

          <label className="flex items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/50 px-4 py-3 cursor-pointer">
            <div className="flex items-center gap-2">
              <PauseCircle className="h-4 w-4 text-amber-600 shrink-0" />
              <div>
                <div className="text-xs font-semibold text-slate-900">
                  Global Pause Switch
                </div>
                <div className="text-[11px] text-slate-600">
                  Immediately halt all outbound sends across your account.
                </div>
              </div>
            </div>
            <input
              type="checkbox"
              checked={settings.global_pause}
              onChange={(e) =>
                setSettings({ ...settings, global_pause: e.target.checked })
              }
              className="h-4 w-4 accent-amber-600"
            />
          </label>

          <label className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-4 py-3 cursor-pointer">
            <div>
              <div className="text-xs font-semibold text-slate-900">
                Narrow Auto-Acknowledgement (OFF by default)
              </div>
              <div className="text-[11px] text-slate-500">
                Only allow-listed low-risk replies; never auto-sends scheduling, compensation, or offers.
              </div>
            </div>
            <input
              type="checkbox"
              checked={settings.auto_ack_enabled}
              onChange={(e) =>
                setSettings({ ...settings, auto_ack_enabled: e.target.checked })
              }
              className="h-4 w-4 accent-indigo-600"
            />
          </label>
        </div>

        <div className="flex justify-end pt-2">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 px-4 py-2 text-xs font-medium text-white transition-colors"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? "Saving..." : "Save Safeguards"}
          </button>
        </div>
      </form>
    </div>
  );
}
