import { Suspense, useLayoutEffect, useRef } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { Clock, Eye, LogOut, ShieldCheck } from "lucide-react";
import { PageLoading } from "./LazyPage";
import { getStoredUser } from "../api/client";
import { SUPPORT_MODULE_ROUTES, endSupportSession, supportModuleForPath, useSupportSession } from "../utils/supportSession";
import { formatCountdown, formatDateTime, msUntil } from "../utils/time";
import useNow from "../utils/useNow";

// The shell a temporary support login (role support_temp) works in (2026-12-30): the organization's own
// Org Admin pages, limited to the modules the organization approved, in view-only mode. The server is the
// control (module, organization and read-only checks on every request); this shell shows only the granted
// modules and hides every action button, so the support user sees the pages as the admin does but can only
// look and switch tabs.

// Buttons whose label starts with one of these words change data or leave the platform (files):
// hidden in a support session. Tabs (role="tab", or inside a tablist) are never hidden.
const ACTION_LABEL = new RegExp(
  "^\\s*(\\+\\s*)?(add|new(?!\\s+zealand)|edit|delete|remove|save|update|run|approve|authori[sz]e|reject|decline|"
  + "return to|submit|send|resend|upload|import|export|download|generate|create|recalculate|mark|reset|revoke|"
  + "assign|duplicate|clone|archive|restore|activate|deactivate|publish|lock|unlock|confirm|apply|sync|seed|"
  + "print|email|retry|finali[sz]e|reopen|change|set as|make|invite|enable|disable|connect|disconnect|"
  + "review short days|start|stop|pause|resume|link|unlink|attach|replace|request|use default|turn on|turn off)\\b",
  "i",
);

function labelOf(el) {
  return [el.getAttribute("aria-label"), el.getAttribute("title"), el.textContent].filter(Boolean).join(" ").trim();
}

function hideActions(root) {
  if (!root) return;
  root.querySelectorAll("button, a[role='button'], [role='menuitem'], input[type='submit'], input[type='file']").forEach((el) => {
    if (el.dataset.supportHidden === "1" || el.closest("[data-support-allow]")) return;
    if (el.getAttribute("role") === "tab" || el.closest("[role='tablist']")) return;
    const isFile = el.tagName === "INPUT" && el.type === "file";
    if (isFile || ACTION_LABEL.test(labelOf(el))) {
      el.style.display = "none";
      el.setAttribute("aria-hidden", "true");
      el.dataset.supportHidden = "1";
    }
  });
}

// View-only boundary: hides action buttons as pages render, and stops any form submit or file drop.
function ReadOnlyBoundary({ children }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const root = ref.current;
    if (!root) return undefined;
    hideActions(root);
    const observer = new MutationObserver(() => hideActions(root));
    observer.observe(root, { childList: true, subtree: true, characterData: true });
    const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
    root.addEventListener("submit", stop, true);
    root.addEventListener("drop", stop, true);
    return () => {
      observer.disconnect();
      root.removeEventListener("submit", stop, true);
      root.removeEventListener("drop", stop, true);
    };
  }, []);
  return <div ref={ref} data-testid="support-read-only">{children}</div>;
}

export function SupportBanner({ session }) {
  const navigate = useNavigate();
  const now = useNow(1000);
  const user = getStoredUser();
  const remaining = session?.expiresAt ? msUntil(session.expiresAt, now) : null;
  const ended = remaining != null && remaining <= 0;
  return (
    <div className="sticky top-0 z-30 border-b border-warning/40 bg-warning-light px-4 py-2 text-sm" role="status">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex min-w-0 items-center gap-2 font-semibold text-foreground">
          <ShieldCheck size={16} className="shrink-0 text-warning" aria-hidden="true" />
          <span className="truncate">
            Support session{session?.organizationName ? ` · ${session.organizationName}` : ""} · view only
          </span>
          {session?.isBreakGlass && (
            <span className="rounded-full bg-error-light px-2 py-0.5 text-xs font-semibold text-error">Emergency</span>
          )}
        </p>
        <div className="flex items-center gap-3">
          <span className="hidden text-xs text-foreground-secondary md:inline">{user?.email}</span>
          {remaining != null && (
            <span className={`flex items-center gap-1 font-semibold tabular-nums ${ended ? "text-error" : "text-foreground"}`}
              title={`Ends ${formatDateTime(session.expiresAt)}`}>
              <Clock size={14} aria-hidden="true" /> {ended ? "Ended" : formatCountdown(remaining)}
            </span>
          )}
          <button type="button" data-support-allow onClick={() => endSupportSession(navigate)}
            className="flex items-center gap-1.5 rounded-lg bg-warning px-3 py-1 font-medium text-white hover:opacity-90">
            <LogOut size={14} aria-hidden="true" /> End session
          </button>
        </div>
      </div>
    </div>
  );
}

export function SupportModuleNav({ session }) {
  const modules = session?.modules || [];
  const link = ({ isActive }) =>
    `block rounded-lg px-3 py-2 text-sm ${isActive ? "bg-blue-600 font-semibold text-white" : "text-foreground hover:bg-surface-muted"}`;
  return (
    <nav aria-label="Support session modules" className="space-y-1">
      <NavLink to="/support-session" end className={link}>Session overview</NavLink>
      {modules.map((m) => (
        <NavLink key={m.key} to={SUPPORT_MODULE_ROUTES[m.key]?.[0] || "/support-session"} end={m.key === "dashboard"}
          className={link} data-testid={`support-nav-${m.key}`}>
          {m.label}
        </NavLink>
      ))}
      {session && session.scopeType !== "modules" && (
        <p className="px-3 pt-2 text-xs text-foreground-secondary">This older request covers its own records only (see overview).</p>
      )}
    </nav>
  );
}

export function SupportLayout({ session, children }) {
  return (
    <div className="min-h-screen bg-background">
      <SupportBanner session={session} />
      <div className="mx-auto grid max-w-[1600px] gap-4 p-4 md:grid-cols-[14rem_1fr]">
        <aside className="rounded-xl border border-border-light bg-surface p-3 md:sticky md:top-14 md:self-start">
          <p className="mb-2 flex items-center gap-1.5 px-3 text-xs font-semibold uppercase tracking-wide text-foreground-muted">
            <Eye size={13} aria-hidden="true" /> View only
          </p>
          <SupportModuleNav session={session} />
        </aside>
        <main className="min-w-0">{children}</main>
      </div>
    </div>
  );
}

// Wraps an Org Admin page (PayrollShell's children) for a support login.
export default function SupportShell({ children }) {
  const { pathname } = useLocation();
  const session = useSupportSession();
  const module = supportModuleForPath(pathname);
  const granted = (session?.modules || []).some((m) => m.key === module);
  let body;
  if (session === undefined) body = <PageLoading />;
  else if (!session) {
    body = <p className="rounded-xl border border-border bg-surface p-4 text-sm text-foreground">This support session has ended. Sign out and ask for a new request if more time is needed.</p>;
  } else if (!granted) {
    body = (
      <div className="rounded-xl border border-border bg-surface p-6 text-sm text-foreground" data-testid="support-module-not-granted">
        <p className="font-semibold">Not part of this support session</p>
        <p className="mt-1 text-foreground-secondary">The organization approved only the modules listed on the left.</p>
      </div>
    );
  } else {
    body = (
      <ReadOnlyBoundary>
        <Suspense fallback={<PageLoading />}>{children}</Suspense>
      </ReadOnlyBoundary>
    );
  }
  return <SupportLayout session={session}>{body}</SupportLayout>;
}
