import { useEffect, useState } from "react";
import {
  AlertTriangle,
  FileText,
  Inbox,
  LayoutDashboard,
  LogOut,
  Mail,
  RefreshCw,
  Settings,
  Users,
} from "lucide-react";

import { AuthView } from "./components/AuthView";
import { ContactsDraftsView } from "./components/ContactsDraftsView";
import { DashboardView } from "./components/DashboardView";
import { InboxQuestionsView } from "./components/InboxQuestionsView";
import { ResumesView } from "./components/ResumesView";
import { SettingsView } from "./components/SettingsView";
import { TemplatesView } from "./components/TemplatesView";
import { api, getToken, setToken } from "./lib/api";
import type { User, UserSettings } from "./lib/types";

type NavPage = "overview" | "templates" | "resumes" | "contacts" | "inbox" | "settings";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(true);
  const [page, setPage] = useState<NavPage>("overview");

  useEffect(() => {
    const token = getToken();
    if (!token) {
      setChecking(false);
      return;
    }
    api
      .me()
      .then((me) => setUser(me))
      .catch(() => {
        setToken(null);
        setUser(null);
      })
      .finally(() => setChecking(false));
  }, []);

  function handleLogout() {
    setToken(null);
    setUser(null);
  }

  function handleSettingsChanged(s: UserSettings) {
    setUser((prev) =>
      prev
        ? {
            ...prev,
            full_name: s.full_name,
            gmail_connected: s.gmail_connected,
            gmail_email: s.gmail_email,
            gmail_needs_reconnect: s.gmail_needs_reconnect,
          }
        : prev
    );
  }

  async function handleQuickReconnect() {
    try {
      const { auth_url } = await api.getGmailConnectUrl();
      window.location.href = auth_url;
    } catch {
      setPage("settings");
    }
  }

  if (checking) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-slate-500">
        Loading workspace...
      </div>
    );
  }

  if (!user) {
    return (
      <AuthView
        onAuthenticated={(u) => {
          setUser(u);
          setPage("settings");
        }}
      />
    );
  }

  const navItems: { id: NavPage; label: string; icon: typeof Settings }[] = [
    { id: "overview", label: "Dashboard", icon: LayoutDashboard },
    { id: "templates", label: "Templates", icon: Mail },
    { id: "resumes", label: "Resumes", icon: FileText },
    { id: "contacts", label: "Contacts & Drafts", icon: Users },
    { id: "inbox", label: "Inbox & Questions", icon: Inbox },
    { id: "settings", label: "Settings", icon: Settings },
  ];

  return (
    <div className="min-h-screen flex bg-slate-50">
      {/* Sidebar */}
      <aside className="w-60 shrink-0 bg-slate-950 text-slate-200 flex flex-col sticky top-0 h-screen">
        <div className="h-14 px-4 flex items-center gap-2.5 border-b border-slate-800/80">
          <div className="h-8 w-8 rounded-xl bg-indigo-500 text-white flex items-center justify-center">
            <Mail className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold text-white leading-tight">
              Outreach Agent
            </div>
            <div className="text-[10px] text-emerald-400">All 5 Phases Complete</div>
          </div>
        </div>

        <nav className="p-3 space-y-1 flex-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = page === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setPage(item.id)}
                className={`w-full flex items-center justify-between rounded-xl px-3 py-2 text-xs font-medium transition-colors ${
                  active
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:bg-slate-900 hover:text-slate-200"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
              </button>
            );
          })}
        </nav>

        <div className="p-3 border-t border-slate-800/80 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-xs font-medium text-slate-200 truncate">
              {user.full_name || user.email}
            </div>
            <div className="text-[10px] text-slate-400 truncate">{user.email}</div>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
            title="Sign out"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {user.gmail_needs_reconnect && (
          <div className="bg-amber-500 text-slate-950 px-6 py-2.5 flex items-center justify-between gap-3 text-xs font-medium">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Your Gmail Testing-mode refresh token expired (7-day limit). Reconnect to resume syncing and sending.
            </span>
            <button
              type="button"
              onClick={handleQuickReconnect}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-950 text-white px-3 py-1.5 text-xs hover:bg-slate-800 shrink-0"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Reconnect Gmail
            </button>
          </div>
        )}

        <main className="flex-1 p-6 max-w-5xl w-full mx-auto">
          {page === "overview" ? (
            <DashboardView />
          ) : page === "settings" ? (
            <SettingsView onSettingsChanged={handleSettingsChanged} />
          ) : page === "templates" ? (
            <TemplatesView />
          ) : page === "resumes" ? (
            <ResumesView />
          ) : page === "contacts" ? (
            <ContactsDraftsView />
          ) : (
            <InboxQuestionsView />
          )}
        </main>
      </div>
    </div>
  );
}
