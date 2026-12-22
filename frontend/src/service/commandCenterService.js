// service/commandCenterService.js
// -----------------------------------
// Frontend calls for the Super Admin Command Center sections (Zoiko
// Commercial / Payroll Operations / Platform). All cross-tenant reads
// against backend/app/modules/super_admin/command_center_router.py, plus
// the pre-existing billing admin endpoints (backend/app/modules/billing/
// admin_router.py) used by the Plans & Entitlements page.
import { apiFetch } from "../api/client";
import { API_BASE_URL, getAccessToken } from "./api";

// ── Zoiko Commercial ────────────────────────────────────────────────────

// Rows carry countries_used / countries_limit (null = unlimited) /
// countries_over_limit; params.country_limit = "OVER" narrows to orgs over
// their plan's country cap.
export const listAllSubscriptions = (params) =>
  apiFetch("/api/super-admin/billing/subscriptions", { params });

export const listPublishedPlans = () => apiFetch("/api/billing/plans");

// Every plan and version in any status, plus Enterprise as an order-form column.
export const getEntitlementMatrix = () => apiFetch("/api/super-admin/billing/entitlement-matrix");

export const createBillingPlan = (payload) =>
  apiFetch("/api/super-admin/billing/plans", { method: "POST", body: payload });

// "Create plan" form: plan + first DRAFT version (limits/features) + DRAFT price, awaiting a second admin.
export const createPlanWithDraft = (payload) =>
  apiFetch("/api/super-admin/billing/plans/with-draft", { method: "POST", body: payload });

// "Edit" = a new DRAFT version copied from this one with the changes applied.
export const clonePlanVersion = (planVersionId, changes) =>
  apiFetch(`/api/super-admin/billing/plan-versions/${planVersionId}/clone`, { method: "POST", body: { changes } });

export const getPlanVersionChanges = (planVersionId) =>
  apiFetch(`/api/super-admin/billing/plan-versions/${planVersionId}/changes`);

export const proposePriceItem = (payload) =>
  apiFetch("/api/super-admin/billing/price-catalog/items", { method: "POST", body: payload });

export const transitionPriceItem = (itemId, status) =>
  apiFetch(`/api/super-admin/billing/price-catalog/items/${itemId}/status`, { method: "PUT", body: { status } });

export const createBillingPlanVersion = (planId, payload) =>
  apiFetch(`/api/super-admin/billing/plans/${planId}/versions`, { method: "POST", body: payload });

export const transitionPlanVersionStatus = (planVersionId, status) =>
  apiFetch(`/api/super-admin/billing/plan-versions/${planVersionId}/status`, {
    method: "PUT",
    body: { status },
  });

export const addEntitlementFlag = (planVersionId, payload) =>
  apiFetch(`/api/super-admin/billing/plan-versions/${planVersionId}/entitlement-flags`, {
    method: "POST",
    body: payload,
  });

export const listEntitlementOverrides = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/entitlement-overrides`);

export const getEntitlementSummary = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/entitlement-summary`);

export const removeEntitlementOverride = (organizationId, overrideId, reason) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/entitlement-overrides/${overrideId}/remove`, {
    method: "POST",
    body: { reason },
  });

export const createEntitlementOverride = (organizationId, payload) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/entitlement-overrides`, {
    method: "POST",
    body: payload,
  });

// ── Enterprise Order Forms (Step 6 / Part 12) ────────────────────────────

export const listOrderForms = (params) => apiFetch("/api/super-admin/billing/order-forms", { params });

export const listOrderFormEligibleOrgs = () =>
  apiFetch("/api/super-admin/billing/order-form-eligible-orgs").then((data) => data.organizations || []);

// Draft -> send -> accept. Nothing is activated until accept.
export const draftOrderForm = (organizationId, payload) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/draft`, {
    method: "POST",
    body: payload,
  });

// Emails the customer: the API refuses unless confirm_send is set (callers confirm the recipients first).
export const sendOrderForm = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/send`, {
    method: "POST",
    params: { confirm_send: true },
  });

// The exact addresses a billing email to this organization goes to (shown in the confirm dialog).
export const getBillingRecipients = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/billing-recipients`).then((d) => d.recipients || []);

// sendEmail (true/false) is required by the API: true emails the customer the signed copy.
export const acceptOrderForm = (organizationId, sendEmail) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/accept`, {
    method: "POST",
    params: { send_email: Boolean(sendEmail) },
  });

export const getOrderForm = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form`);

export const createOrderForm = (organizationId, payload) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form`, {
    method: "POST",
    body: payload,
  });

// -> { events: [...], invoices: [...], documents: [...] }
export const getOrderFormHistory = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/history`);

// payload.change = "AMENDED" | "RENEWED"; omitted fields keep their value.
export const changeOrderForm = (organizationId, payload) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/change`, {
    method: "POST",
    body: payload,
  });

export const endOrderForm = (organizationId, reason) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/end`, {
    method: "POST",
    body: { reason },
  });

// payload.send_email (true/false) is required: true emails the billing contacts, false issues without email.
export const issueContractInvoice = (organizationId, payload) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/invoice`, {
    method: "POST",
    body: payload,
  });

export const markInvoicePaid = (organizationId, invoiceId, payload = {}) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/invoices/${invoiceId}/mark-paid`, {
    method: "POST",
    body: payload,
  });

// Credit note against one invoice (Stripe invoices also create the Stripe credit note; contract invoices are Zoiko-only).
// payload: { invoice_id, amount_cents, reason, request_id }
export const issueCreditNote = (organizationId, payload) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/credit-note`, { method: "POST", body: payload });

// Multipart upload (apiFetch only sends JSON).
export async function uploadSignedContract(organizationId, file) {
  const form = new FormData();
  form.append("file", file);
  const token = getAccessToken();
  const res = await fetch(
    `${API_BASE_URL}/api/super-admin/billing/organizations/${organizationId}/order-form/signed-contract`,
    { method: "POST", headers: token ? { Authorization: `Bearer ${token}` } : {}, body: form },
  );
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data?.detail;
    throw new Error((Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : detail) || "Upload failed.");
  }
  return data;
}

// ── Zoiko Commercial — Revenue & Collections (Step 5) ─────────────────────
// Zoiko's own subscription revenue (PAID BillingInvoice rows), distinct
// from /finance/* which reports customer payroll money movement. See the
// backend endpoint's docstring for the never-merge rationale.
export const getRevenueCollections = (params = {}) =>
  apiFetch("/api/super-admin/commercial/revenue-collections", { params });

// ── Alerts & Incidents (unified triage feed) ──────────────────────────────
// One feed over signals each existing Command Center page already computes —
// severity is derived on the backend from the source signal, never invented
// on the client. Also polled by SuperAdminShell for the nav badge.
export const listAlerts = () => apiFetch("/api/super-admin/alerts");

// ── Payroll Operations ──────────────────────────────────────────────────

// Aggregates only (ZP-PRIV B.1): run counts by jurisdiction x status and
// an at-risk count — individual runs are tenant data.
export const listAllPayrollRuns = (params) =>
  apiFetch("/api/super-admin/payroll/runs", { params });

// Filing coverage counts per jurisdiction. Recording/editing/deleting a
// filing is tenant-run (ZP-PRIV decision 3) — the Super Admin PUT/DELETE
// endpoints are retired.
export const listFilingsRemittances = () =>
  apiFetch("/api/super-admin/compliance/filings-remittances");

// Stuck-in-review runs as counts only ({run_count, organization_count,
// older_than_days}), plus platform billing reconciliation rows (BWM plan
// overages and BWM/invoice mismatches) and country_limit_exceptions
// (orgs over their plan's country cap or with employees in unentitled countries).
export const listExceptions = (params) =>
  apiFetch("/api/super-admin/compliance/exceptions", { params });

// ── Platform ────────────────────────────────────────────────────────────

export const getServiceHealth = () => apiFetch("/api/super-admin/platform/service-health");

export const listIntegrations = () => apiFetch("/api/super-admin/platform/integrations");

export const getSecurityAuditLog = (params) => apiFetch("/api/super-admin/security/audit", { params });

// ── Billing emails (Super Admin) ───────────────────────────────────────────
// { emails: [{ id, organizationId, organizationName, eventType, templateId,
//   recipient, outcome, attempts, error, createdAt }], deliveryProblems: [str] }
export const getBillingEmailLog = (params) =>
  apiFetch("/api/super-admin/billing/email-log", { params });

export const listOrganizationInvoices = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/invoices`);

export const getOrganizationInvoiceDownload = (organizationId, invoiceId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/invoices/${invoiceId}/download`);

// Re-read the org's Stripe subscription and apply its current state locally
// (a missed webhook). Never charges or changes anything on Stripe. Returns the
// refreshed registry row (same shape as one listAllSubscriptions row).
export const syncOrganizationFromStripe = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/sync-stripe`, { method: "POST" });

// kind: "both" | "invoice" | "receipt" -> { results: [{ recipient, eventType, outcome, error }] }
export const resendOrganizationInvoice = (organizationId, invoiceId, kind = "both") =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/invoices/${invoiceId}/resend`, {
    method: "POST",
    params: { kind, confirm_send: true },
  });

// ── Billing document center (P4) ───────────────────────────────────────────
// { documents: [{ id, organizationId, organizationName, kind, kindLabel, number,
//   source: "zoiko" | "stripe", currency, total, issuedAt, status, hasPdf }], total }
export const listBillingDocuments = (params) =>
  apiFetch("/api/super-admin/billing/documents", { params });

// A Zoiko document streams its stored PDF; a Stripe invoice opens Stripe's own copy
// (Stripe's invoice is the legal document for card payments).
async function fetchDocumentPdf(document, inline) {
  const token = getAccessToken();
  const res = await fetch(
    `${API_BASE_URL}/api/super-admin/billing/documents/${document.id}/pdf${inline ? "?inline=true" : ""}`,
    { headers: token ? { Authorization: `Bearer ${token}` } : {} },
  );
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail?.detail || "This document has no PDF available.");
  }
  if ((res.headers.get("content-type") || "").includes("application/pdf")) {
    return { blobUrl: URL.createObjectURL(await res.blob()) };
  }
  const links = await res.json();
  return { externalUrl: links.url || links.pdfUrl || links.hostedUrl };
}

// Download = save the file.
export async function downloadBillingDocument(document) {
  const { blobUrl, externalUrl } = await fetchDocumentPdf(document, false);
  if (externalUrl) {
    window.open(externalUrl, "_blank", "noopener,noreferrer");
    return;
  }
  const a = window.document.createElement("a");
  a.href = blobUrl;
  a.download = `${document.number || `document-${document.id}`}.pdf`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}

// View = read it in the browser (an in-app preview tab), never a download. Returns the URL to show in a viewer.
export async function viewBillingDocument(document) {
  const { blobUrl, externalUrl } = await fetchDocumentPdf(document, true);
  return blobUrl || externalUrl;
}

// -> { results: [{ recipient, eventType, outcome, deliveryStatus, error }] }
export const resendBillingDocument = (documentId) =>
  apiFetch(`/api/super-admin/billing/documents/${documentId}/resend`, { method: "POST", params: { confirm_send: true } });

// -> { eventType, subject, html, recipient, template, attachments } - nothing is sent or logged.
export const previewBillingEmail = (params) =>
  apiFetch("/api/super-admin/billing/email-preview", { params });

// -> { mode, smtp_host_set, from_address, from_domain_valid, sandbox_enabled,
//   sandbox_target, emails_leave_this_server, delivered_status_available, problems }
export const getEmailHealth = () => apiFetch("/api/super-admin/platform/email-health");

// ── Billing emails: on/off switches and test sends (billing/lifecycle_emails.py) ─
export const getBillingEmailSettings = () => apiFetch("/api/super-admin/billing/billing-email-settings");
export const updateBillingEmailSetting = (key, enabled, reason) =>
  apiFetch("/api/super-admin/billing/billing-email-settings", { method: "PUT", body: { key, enabled, reason } });
export const sendBillingEmailTest = (key) =>
  apiFetch("/api/super-admin/billing/billing-email-settings/test", { method: "POST", body: { key } });

// ── Default payment terms (billing/payment_terms.py) ────────────────────
export const getPaymentTerms = () => apiFetch("/api/super-admin/billing/payment-terms");
export const updatePaymentTerms = (days, reason) =>
  apiFetch("/api/super-admin/billing/payment-terms", { method: "PUT", body: { days, reason } });

// ── Dunning policy (billing/dunning_policy.py) ──────────────────────────
export const getDunningPolicy = () => apiFetch("/api/super-admin/billing/dunning-policy");
export const updateDunningPolicy = (policy, reason) =>
  apiFetch("/api/super-admin/billing/dunning-policy", { method: "PUT", body: { policy, reason } });

// ── Issuing entity (billing/issuing_entity.py) ──────────────────────────
export const getIssuingEntity = () => apiFetch("/api/super-admin/billing/issuing-entity");
export const updateIssuingEntity = (entity, reason) =>
  apiFetch("/api/super-admin/billing/issuing-entity", { method: "PUT", body: { entity, reason } });

// ── QA 2026-12-15 diagnostics (read-only; billing/qa_diagnostics.py) ─────────────
export const getCountryMismatchOrgs = () => apiFetch("/api/super-admin/billing/diagnostics/country-mismatch");
export const getPlanChangesBeforeFix = () => apiFetch("/api/super-admin/billing/diagnostics/plan-changes-before-fix");

// A3: mark / unmark an organization as a TEST organization (Super Admin only, needs a reason, audited).
export const setTestOrgFlag = (organizationId, isTestOrg, reason) =>
  apiFetch(`/api/super-admin/organizations/${organizationId}/test-flag`, { method: "PUT", body: { isTestOrg, reason } });

// G3: dunning email wording - draft (editable), confirmed (what customers get), and a preview with sample values.
export const getDunningWording = () => apiFetch("/api/super-admin/billing/dunning-wording");
export const saveDunningWording = (wording, reason) =>
  apiFetch("/api/super-admin/billing/dunning-wording", { method: "PUT", body: { wording, reason } });
export const confirmDunningWording = (reason) =>
  apiFetch("/api/super-admin/billing/dunning-wording/confirm", { method: "POST", body: { reason } });
export const sendDunningWordingTest = (kind) =>
  apiFetch("/api/super-admin/billing/dunning-wording/test", { method: "POST", body: { kind } });

// G2: several issuing entities (one default); documents pick by customer country / currency.
export const getIssuingEntities = () => apiFetch("/api/super-admin/billing/issuing-entities");
export const updateIssuingEntities = (entities, reason) =>
  apiFetch("/api/super-admin/billing/issuing-entities", { method: "PUT", body: { entities, reason } });

// H1: tax rules entered by the Super Admin (per issuing entity + customer country).
export const getTaxRules = () => apiFetch("/api/super-admin/billing/tax-rules");
export const updateTaxRules = (rules, reason) =>
  apiFetch("/api/super-admin/billing/tax-rules", { method: "PUT", body: { rules, reason } });

// E5: what a contract invoice would look like (due date, tax line, issuing entity). Nothing is created or sent.
export const getInvoicePreview = (organizationId, amount) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/order-form/invoice-preview`, { params: { amount } });

// ── Plan limits: Off / Warn / Enforce per key (billing/plan_limits.py) ───
export const getPlanLimits = () => apiFetch("/api/super-admin/billing/plan-limits");
export const getPlanLimitOverLimit = (key) => apiFetch(`/api/super-admin/billing/plan-limits/${encodeURIComponent(key)}/over-limit`);
export const setPlanLimitMode = (key, mode, reason) =>
  apiFetch(`/api/super-admin/billing/plan-limits/${encodeURIComponent(key)}`, { method: "PUT", body: { mode, reason } });
export const getOrganizationPlanLimits = (organizationId) =>
  apiFetch(`/api/super-admin/billing/organizations/${organizationId}/plan-limits`);
export const getOverLimitOrganizations = () => apiFetch("/api/super-admin/billing/plan-limits-over-limit/organizations");
