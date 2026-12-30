import { useEffect, useState } from "react";
import { apiFetch, clearSession } from "../api/client";

// Support session helpers (2026-12-30), shared by components/SupportShell.jsx and pages/SupportSessionPage.jsx.

// Module key -> the Org Admin page(s) it opens (first entry = the sidebar link).
export const SUPPORT_MODULE_ROUTES = {
  dashboard: ["/payroll"],
  organization: ["/organization-admin/organization"],
  employees: ["/payroll/employees"],
  attendance: ["/payroll/attendance"],
  leaves: ["/payroll/leaves"],
  policy: ["/payroll/policy"],
  payroll_runs: ["/payroll/payroll-runs"],
  payslips: ["/payroll/payslips"],
  compliance: ["/payroll/compliances", "/payroll/employer-statutory"],
  reports: ["/payroll/reports"],
};

// The module a page belongs to, or null (not a module page).
export function supportModuleForPath(pathname) {
  const path = (pathname || "").replace(/\/+$/, "") || "/";
  for (const [key, routes] of Object.entries(SUPPORT_MODULE_ROUTES)) {
    if (routes.some((r) => (r === "/payroll" ? path === r : path === r || path.startsWith(`${r}/`)))) return key;
  }
  return null;
}

export function useSupportSession() {
  const [session, setSession] = useState(undefined);  // undefined = loading, null = none
  useEffect(() => {
    apiFetch("/api/auth/me")
      .then((me) => setSession(me?.support_session || null))
      .catch(() => setSession(null));
  }, []);
  return session;
}

export async function endSupportSession(navigate) {
  try {
    await apiFetch("/api/auth/logout", { method: "POST", body: {} });
  } catch {
    // the session may already have ended
  }
  clearSession();
  navigate("/login", { replace: true });
}
