/**
 * service/billingService.js
 * --------------------------
 * Tenant-facing billing API calls.
 *   GET  /billing/plans           → published plan versions
 *   GET  /billing/my-subscription → current subscription
 *   GET  /billing/trial-status    → banner payload
 *   GET  /billing/plan-change-impact → countries a plan change keeps/pauses/restores
 *   POST /billing/checkout        → create Stripe Checkout Session
 *   POST /billing/checkout/confirm → activate from a paid Checkout Session
 */
import { api, API_BASE_URL, getAccessToken } from "./api";

/** Fetch all publicly listed plans with their entitlement flags. */
export const listPublishedPlans = () => api.get("/api/billing/plans");

/** Fetch the calling org's own subscription + entitlements. */
export const getMySubscription = () => api.get("/api/billing/my-subscription");

/** Fetch lightweight trial-banner payload (null when no subscription). */
export const getTrialStatus = () => api.get("/api/billing/trial-status");

/**
 * What switching to planCode would do to the org's countries:
 * { planCode, newLimit (null = unlimited), currentLimit, countries, keep, pause, restore }.
 */
export const getPlanChangeImpact = (planCode) =>
  api.get("/api/billing/plan-change-impact", { params: { plan_code: planCode } });

/**
 * Create a Stripe Checkout Session for plan_code.
 * Returns { checkout_url } — caller should redirect to it — or, for an org
 * already on an active paid subscription, { plan_changed: true, message }:
 * the plan was changed in place (prorated), there is nothing to redirect to.
 * A plan that would pause countries returns 409 (trace.reason
 * "plan_change_pauses_countries") unless acknowledgeCountryPause is true.
 *
 * @param {string} planCode  e.g. "PROFESSIONAL"
 * @param {{acknowledgeCountryPause?: boolean}} [options]
 * @returns {Promise<{checkout_url: string}>}
 */
export const createCheckoutSession = (planCode, { acknowledgeCountryPause = false } = {}) =>
  api.post("/api/billing/checkout", {
    plan_code: planCode,
    acknowledge_country_pause: acknowledgeCountryPause,
  });

/**
 * Confirm a just-paid Stripe Checkout Session (the `session_id` Stripe
 * appends to the success URL). The server re-reads the session from Stripe
 * and activates the subscription if the webhook hasn't yet — idempotent.
 * Returns { status, workspace_type, plan_code, deferred, trial_ends_at }.
 */
export const confirmCheckoutSession = (sessionId) =>
  api.post("/api/billing/checkout/confirm", { session_id: sessionId });

/** Fetch the calling org's own invoices, newest first (Step 3). */
export const listMyInvoices = () => api.get("/api/billing/my-subscription/invoices");

/** Stripe PDF + hosted-page links for one invoice: { pdfUrl, hostedUrl, number }. Org admin. */
export const getMyInvoiceDownload = (invoiceId) =>
  api.get(`/api/billing/my-subscription/invoices/${invoiceId}/download`);

/**
 * Resend an invoice and/or its payment receipt to the organization's billing
 * contacts. kind: "both" | "invoice" | "receipt". Returns { results: [{ recipient,
 * eventType, outcome, error }] } with each recipient's real delivery outcome.
 */
export const resendMyInvoice = (invoiceId, kind = "both") =>
  api.post(`/api/billing/my-subscription/invoices/${invoiceId}/resend`, { kind });

/** Billing + welcome emails sent for this organization: { emails: [...] }. Org admin. */
export const getMyBillingEmailLog = (limit = 50) =>
  api.get("/api/billing/my-subscription/email-log", { params: { limit } });

/** Fetch a specific invoice's per-employee explanation (Step 3 / Part 7). */
export const getMyInvoiceExplanation = (invoiceId) =>
  api.get(`/api/billing/my-subscription/invoice-explanation/${invoiceId}`);

/** Fetch lightweight dunning-banner payload (null when no dunning row exists). Step 4. */
export const getDunningStatus = () => api.get("/api/billing/dunning-status");

/** Create a Stripe Billing Portal session; returns { portal_url } to redirect to. Step 4. */
export const createBillingPortalSession = () =>
  api.post("/api/billing/my-subscription/billing-portal");

/** Schedule cancellation at the end of the current Stripe billing period. */
export const cancelMySubscription = () =>
  api.post("/api/billing/cancel");

/** Cancel a downgrade that is scheduled for the end of the period. */
export const cancelScheduledPlanChange = () =>
  api.post("/api/billing/my-subscription/scheduled-change/cancel", {});

/** The bell: this user's in-app notifications ({ unread, notifications: [{ id, kind, title, body, link, createdAt, read }] }). */
export const getMyNotifications = () => api.get("/api/billing/my-notifications");
export const markNotificationRead = (id) => api.post(`/api/billing/my-notifications/${id}/read`, {});
export const markAllNotificationsRead = () => api.post("/api/billing/my-notifications/read-all", {});

/** Every billing document (invoices, receipts, credit notes, order forms) this organization received. */
export const listMyDocuments = () => api.get("/api/billing/my-subscription/documents");

/** Download a document's PDF (stored Zoiko PDF, or Stripe's own copy opened in a new tab). */
export async function downloadMyDocument(document) {
  const token = getAccessToken();
  const res = await fetch(`${API_BASE_URL}/api/billing/my-subscription/documents/${document.id}/pdf`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail?.detail || "This document has no PDF available.");
  }
  if ((res.headers.get("content-type") || "").includes("application/pdf")) {
    const url = URL.createObjectURL(await res.blob());
    const a = window.document.createElement("a");
    a.href = url;
    a.download = `${document.number || `document-${document.id}`}.pdf`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
    return;
  }
  const links = await res.json();
  window.open(links.url || links.pdfUrl || links.hostedUrl, "_blank", "noopener,noreferrer");
}
