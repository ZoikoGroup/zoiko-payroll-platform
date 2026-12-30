// JIT Support Access API (ZP-PRIV Part D).
import { apiFetch } from "../api/client";
import { api } from "./api";

const SA = "/api/super-admin/support-access";
const ORG = "/api/organization-admin/support-access";

// Operator / Platform Security side.
export const supportAccessOperator = {
  config: () => apiFetch(`${SA}/config`),
  jurisdictions: () => apiFetch(`${SA}/jurisdictions`),
  // With a jurisdiction: every active organization of it (no 20-row cap).
  searchTenants: (q, jurisdiction) =>
    apiFetch(`${SA}/tenants`, { params: jurisdiction === undefined ? { q } : { q, jurisdiction: jurisdiction || "none" } }),
  scopeOptions: (organizationId) => apiFetch(`${SA}/tenants/${organizationId}/scope-options`),
  ticketNumber: () => apiFetch(`${SA}/ticket-number`),
  request: (body) => apiFetch(`${SA}/request`, { method: "POST", body }),
  cancel: (id) => apiFetch(`${SA}/${id}/cancel`, { method: "POST" }),
  start: (id) => apiFetch(`${SA}/${id}/start`, { method: "POST" }),
  exit: (id) => apiFetch(`${SA}/${id}/exit`, { method: "POST" }),
  active: () => apiFetch(`${SA}/active`),
  mine: () => apiFetch(`${SA}/mine`),
  credentials: (id) => apiFetch(`${SA}/${id}/credentials`),
  live: () => apiFetch(`${SA}/live`),
  revoke: (id, reason) => apiFetch(`${SA}/${id}/revoke`, { method: "POST", body: { reason } }),
  breakGlass: (body) => apiFetch(`${SA}/break-glass`, { method: "POST", body }),
  pendingReview: () => apiFetch(`${SA}/pending-review`),
  review: (id, outcome, findings) =>
    apiFetch(`${SA}/${id}/review`, { method: "POST", body: { outcome, findings } }),
};

// Tenant (org admin) side.
export const supportAccessTenant = {
  list: () => api.get(`${ORG}/`),
  approve: (id, body) => api.post(`${ORG}/${id}/approve`, body),
  deny: (id, reason) => api.post(`${ORG}/${id}/deny`, { reason }),
  revoke: (id, reason) => api.post(`${ORG}/${id}/revoke`, { reason }),
  audit: () => api.get(`${ORG}/audit`),
};

// Org Admin modules a support request can cover (2026-12-30), in sidebar order. The server's
// /config "modules" list is used when it loads; this is the same list as a fallback.
export const SUPPORT_MODULES = [
  { key: "dashboard", label: "Dashboard", description: "The organization's dashboard cards and payroll readiness." },
  { key: "organization", label: "My Organization", description: "Company details, jurisdiction and registered tax IDs." },
  { key: "employees", label: "Employees", description: "Employee list and profiles; only the field classes the organization allows." },
  { key: "attendance", label: "Attendance", description: "Attendance records, summaries, holidays and overtime." },
  { key: "leaves", label: "Leaves", description: "Leave requests and balances." },
  { key: "policy", label: "Policy", description: "Every Payroll Policy tab: categories, working hours, leave and overtime." },
  { key: "payroll_runs", label: "Payroll Runs", description: "Payroll runs, run review and status history." },
  { key: "payslips", label: "Payslips", description: "Payslips, payslip settings, templates and email settings." },
  { key: "compliance", label: "Compliance", description: "Compliance, employer statutory pages, jurisdiction packs and filings." },
  { key: "reports", label: "Reports", description: "Reports, report templates and generated reports." },
];

// Older request scopes, still shown for past requests in history.
export const SCOPE_LABELS = {
  modules: "Organization modules (read-only)",
  diagnostics: "Diagnostics — organization settings only",
  entity: "One legal entity",
  pay_group: "One pay group",
  employees: "Named employees (up to 10)",
  tenant: "Emergency — all employees, names and contact only",
};

// What each scope lets the temporary login see in the organization's app.
export const SCOPE_HELP = {
  diagnostics:
    "Read-only organization settings: payroll policy, payslip and email settings, jurisdiction packs, tax and contribution tables, payroll runs and their status history. No employee records.",
  entity: "Employee records of one legal entity, limited to the fields the organization allows.",
  pay_group: "Employee records of one pay group, limited to the fields the organization allows.",
  employees: "Only the named employees from the ticket, limited to the fields the organization allows.",
};

export const FIELD_CLASS_LABELS = {
  identifier: "Identity (name, code, role)",
  contact: "Contact details",
  bank: "Bank details",
  tax: "Tax and statutory identifiers",
  salary: "Salary",
  leave: "Leave and health",
};
