import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Download, Eye, FileText, Info, Loader2, Mail, Receipt, Send } from "lucide-react";

import Drawer from "../Drawer";
import Modal from "../Modal";
import StatusPill from "../StatusPill";
import {
  downloadBillingDocument,
  getBillingEmailLog,
  getEmailHealth,
  getOrganizationInvoiceDownload,
  issueCreditNote,
  markInvoicePaid,
  clearEmailSuppression, listBillingDocuments, listEmailSuppressions,
  listOrganizationInvoices,
  previewBillingEmail,
  resendBillingDocument,
  resendOrganizationInvoice,
} from "../../service/commandCenterService";
import { formatBillingDate } from "../../utils/billingDates";
import { parseUtc } from "../../utils/time";

// Super Admin billing document center: an organization's (or every
// organization's) billing documents and every billing / welcome email with
// its delivery status. organization = null shows the platform-wide view.

const EVENT_LABEL = {
  "billing.payment_succeeded": "Payment receipt",
  "billing.invoice_issued": "Invoice",
  "billing.payment_failed": "Payment failed",
  "billing.renewal_upcoming": "Renewal reminder",
  "billing.trial_ending": "Trial ending",
  "billing.order_form_issued": "Order form",
  "billing.credit_note_issued": "Credit note",
  "billing.contract_invoice_issued": "Contract invoice",
  "billing.contract_expiring": "Contract expiring",
  "billing.dunning_notice": "Payment reminder (dunning)",
  "commercial.organization_created": "Organization created (welcome)",
  "commercial.evaluation_created": "Trial created (welcome)",
};

// Server-side delivery_status (billing/notifications.py DELIVERY_STATUS).
// delivered / bounced_* / complaint come from the provider's delivery webhook (docs/billing/EMAIL_WEBHOOK_SETUP.md);
// until it is set up nothing claims "Delivered" and rows stay at Sent.
const DELIVERY = {
  queued: { pill: "pending", label: "Queued" },
  sent: { pill: "inactive", label: "Sent" },
  delivered: { pill: "active", label: "Delivered" },
  bounced_soft: { pill: "rejected", label: "Bounced (soft)" },
  bounced_hard: { pill: "rejected", label: "Bounced (hard)" },
  complaint: { pill: "rejected", label: "Spam complaint" },
  suppressed_address: { pill: "on_hold", label: "Suppressed (address bounced)" },
  failed: { pill: "rejected", label: "Failed" },
  suppressed_local_mode: { pill: "on_hold", label: "Suppressed (not sent)" },
  duplicate_skipped: { pill: "inactive", label: "Duplicate skipped" },
};
const DELIVERY_FILTERS = [["", "All"], ["queued", "Queued"], ["sent", "Sent"], ["delivered", "Delivered"],
  ["bounced", "Bounced"], ["failed", "Failed"], ["suppressed_address", "Suppressed"],
  ["suppressed_local_mode", "Not sent (local)"], ["duplicate_skipped", "Duplicate skipped"]];
const RESENDABLE = new Set(["failed", "bounced_soft", "bounced_hard", "complaint", "suppressed_address"]);

// Emails the server can preview, and what each needs.
const PREVIEWABLE = new Set([
  "billing.trial_ending", "billing.order_form_issued", "billing.credit_note_issued",
  "billing.invoice_issued", "billing.payment_succeeded", "billing.payment_failed",
]);
const DOCUMENT_EMAIL = { order_form: "billing.order_form_issued", credit_note: "billing.credit_note_issued", invoice: "billing.invoice_issued" };

// Send times keep their time of day; API timestamps are naive UTC.
function formatDateTime(iso) {
  const d = parseUtc(iso);
  return d ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";
}

function money(amount, currency) {
  const n = Number(amount);
  return Number.isFinite(n) ? `${currency || ""} ${n.toFixed(2)}`.trim() : "—";
}

function resultNote(results) {
  const sent = results.filter((r) => r.outcome === "sent").length;
  const problem = results.find((r) => r.outcome !== "sent");
  if (!results.length) return { ok: false, text: "No billing contact to email." };
  if (sent === results.length) return { ok: true, text: `Sent to ${[...new Set(results.map((r) => r.recipient))].join(", ")}` };
  const why = problem?.deliveryStatus === "suppressed_local_mode" || problem?.outcome === "not_delivered"
    ? "suppressed on this server (not sent)" : (problem?.error || problem?.outcome || "");
  return { ok: false, text: `${sent}/${results.length} sent - ${why}` };
}

const BTN = "inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-semibold text-foreground-secondary hover:bg-surface-muted disabled:opacity-50";
const spin = <Loader2 size={13} className="animate-spin" />;

function HealthBanner({ health, fallbackProblems }) {
  const problems = health?.problems || fallbackProblems || [];
  if (health && health.mode !== "production") {
    return (
      <div className="mb-4 rounded-lg border border-warning/40 bg-warning-light px-3 py-2 text-sm text-warning" data-testid="email-delivery-problems">
        <p className="flex items-center gap-1.5 font-semibold"><Info size={14} /> {health.mode === "test" ? "Test" : "Local"} mode: emails are logged, not delivered</p>
        <p className="mt-1">
          {health.sandbox_enabled
            ? `Emails go to the local mail sandbox (${health.sandbox_target}) instead of real inboxes.`
            : "Every email is logged as Suppressed (not sent). Turn on LOCAL_MAIL_SANDBOX_ENABLED to catch them in Mailpit - see docs/billing/EMAIL_AND_BILLING_SETTINGS.md."}
        </p>
        {problems.length > 0 && <ul className="mt-1 list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      </div>
    );
  }
  if (!problems.length) return null;
  return (
    <div className="mb-4 rounded-lg border border-warning/40 bg-warning-light px-3 py-2 text-sm text-warning" data-testid="email-delivery-problems">
      <p className="mb-1 flex items-center gap-1.5 font-semibold"><AlertTriangle size={14} /> Email is not reaching inboxes on this server</p>
      <ul className="list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
    </div>
  );
}

function PreviewModal({ preview, onClose }) {
  if (!preview) return null;
  return (
    <Modal title={preview.subject || "Email preview"} onClose={onClose} maxWidth="max-w-3xl">
      <p className="mb-2 text-xs text-foreground-muted">
        To {preview.recipient || "—"} · template {preview.template}
        {preview.attachments?.length ? ` · attachment: ${preview.attachments.join(", ")}` : ""} · preview only, nothing was sent
      </p>
      {/* sandbox="" : no scripts, no forms, no navigation from the preview. */}
      <iframe title="Email preview" sandbox="" srcDoc={preview.html} className="h-[60vh] w-full rounded-lg border border-border bg-white" />
    </Modal>
  );
}

function InvoiceRow({ organizationId, invoice, onSent }) {
  const [busy, setBusy] = useState(null);
  const [note, setNote] = useState(null);
  const [form, setForm] = useState(null);        // "paid" | "credit" while its inline form is open
  const [paidOn, setPaidOn] = useState("");
  const [reference, setReference] = useState("");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [requestId] = useState(() => (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`).slice(0, 36));
  const paid = invoice.status === "PAID";
  const manual = !invoice.stripe_invoice_id;
  const unpaid = ["OPEN", "PAST_DUE", "OVERDUE"].includes(invoice.status);
  const creditable = !["VOID", "REFUNDED", "CREDITED"].includes(invoice.status)
    && Number(invoice.total) - Number(invoice.amount_credited || 0) - Number(invoice.amount_refunded || 0) > 0;

  const download = async () => {
    setBusy("download");
    setNote(null);
    try {
      if (invoice.document_id) {
        await downloadBillingDocument({ id: invoice.document_id, number: invoice.number });
      } else {
        const links = await getOrganizationInvoiceDownload(organizationId, invoice.id);
        window.open(links.pdfUrl || links.hostedUrl, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      setNote({ ok: false, text: err.message || "PDF not available." });
    } finally {
      setBusy(null);
    }
  };

  const resend = async (kind) => {
    setBusy(kind);
    setNote(null);
    try {
      const { results = [] } = await resendOrganizationInvoice(organizationId, invoice.id, kind);
      setNote(resultNote(results));
      onSent?.();
    } catch (err) {
      setNote({ ok: false, text: err.message || "Resend failed." });
    } finally {
      setBusy(null);
    }
  };

  const submitPaid = async (e) => {
    e.preventDefault();
    setBusy("paid");
    setNote(null);
    try {
      await markInvoicePaid(organizationId, invoice.id, { paid_on: paidOn || undefined, payment_reference: reference || undefined });
      setNote({ ok: true, text: "Marked as paid." });
      setForm(null);
      onSent?.();
    } catch (err) {
      setNote({ ok: false, text: err.message || "Could not mark it paid." });
    } finally {
      setBusy(null);
    }
  };

  const submitCredit = async (e) => {
    e.preventDefault();
    setBusy("credit");
    setNote(null);
    try {
      await issueCreditNote(organizationId, {
        invoice_id: invoice.id, amount_cents: Math.round(Number(amount) * 100), reason, request_id: requestId,
      });
      setNote({ ok: true, text: "Credit note issued. The invoice itself is unchanged." });
      setForm(null);
      onSent?.();
    } catch (err) {
      setNote({ ok: false, text: err.message || "Could not issue the credit note." });
    } finally {
      setBusy(null);
    }
  };

  const field = "rounded-lg border border-border bg-surface px-2 py-1 text-xs text-foreground";
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm">
          {invoice.number && <span className="mr-2 font-semibold text-foreground">{invoice.number}</span>}
          <span className="font-semibold text-foreground">{money(invoice.total, invoice.currency)}</span>
          <span className="ml-2 text-foreground-muted">{formatBillingDate(invoice.issued_at)}</span>
          {invoice.due_date && !paid && <span className="ml-2 text-foreground-muted">due {formatBillingDate(invoice.due_date)}</span>}
          {invoice.paid_at && <span className="ml-2 text-foreground-muted">paid {formatBillingDate(invoice.paid_at)}</span>}
          {Number(invoice.amount_credited) > 0 && <span className="ml-2 text-foreground-muted">credited {money(invoice.amount_credited, invoice.currency)}</span>}
          <span className="ml-2"><StatusPill status={paid ? "active" : "pending"} label={invoice.status} /></span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <button type="button" className={BTN} onClick={download} disabled={!!busy}>
            {busy === "download" ? spin : <Download size={13} />} {invoice.document_id ? "PDF" : "Stripe PDF"}
          </button>
          <button type="button" className={BTN} onClick={() => resend(paid ? "invoice" : "both")} disabled={!!busy}>
            {busy === "invoice" || busy === "both" ? spin : <Send size={13} />} {paid ? "Resend invoice" : "Resend notice"}
          </button>
          {paid && (
            <button type="button" className={BTN} onClick={() => resend("receipt")} disabled={!!busy}>
              {busy === "receipt" ? spin : <Receipt size={13} />} Resend receipt
            </button>
          )}
          {manual && unpaid && (
            <button type="button" className={BTN} onClick={() => setForm(form === "paid" ? null : "paid")} disabled={!!busy}>Mark paid</button>
          )}
          {creditable && (
            <button type="button" className={BTN} onClick={() => setForm(form === "credit" ? null : "credit")} disabled={!!busy}>Credit note</button>
          )}
        </div>
      </div>
      {form === "paid" && (
        <form onSubmit={submitPaid} className="mt-2 flex flex-wrap items-end gap-2">
          <label className="text-xs text-foreground-muted">Paid on <input type="date" value={paidOn} onChange={(e) => setPaidOn(e.target.value)} className={`${field} ml-1`} /></label>
          <label className="text-xs text-foreground-muted">Payment reference <input value={reference} onChange={(e) => setReference(e.target.value)} className={`${field} ml-1`} /></label>
          <button type="submit" className={BTN} disabled={!!busy}>{busy === "paid" ? spin : null} Confirm paid</button>
        </form>
      )}
      {form === "credit" && (
        <form onSubmit={submitCredit} className="mt-2 flex flex-wrap items-end gap-2">
          <label className="text-xs text-foreground-muted">Amount ({invoice.currency}) <input required type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} className={`${field} ml-1 w-24`} /></label>
          <label className="text-xs text-foreground-muted">Reason <input required value={reason} onChange={(e) => setReason(e.target.value)} className={`${field} ml-1 w-56`} /></label>
          <button type="submit" className={BTN} disabled={!!busy}>{busy === "credit" ? spin : null} Issue credit note</button>
        </form>
      )}
      {note && <p className={`mt-1 text-xs ${note.ok ? "text-success" : "text-error"}`}>{note.text}</p>}
    </li>
  );
}

function DocumentRow({ document, showOrg, onPreview, onSent }) {
  const [busy, setBusy] = useState(null);
  const [note, setNote] = useState(null);
  const emailEvent = DOCUMENT_EMAIL[document.kind];

  const run = async (key, fn) => {
    setBusy(key);
    setNote(null);
    try {
      await fn();
    } catch (err) {
      setNote({ ok: false, text: err.message || "That action failed." });
    } finally {
      setBusy(null);
    }
  };

  return (
    <li className="py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm">
          <span className="font-semibold text-foreground">{document.number || "Stripe invoice"}</span>
          <span className="ml-2 text-foreground-secondary">{document.kindLabel}</span>
          {showOrg && <span className="ml-2 text-foreground-muted">{document.organizationName || `Org ${document.organizationId}`}</span>}
          <span className="ml-2 text-foreground-muted">{formatBillingDate(document.issuedAt)}</span>
          <span className="ml-2 font-medium tabular-nums">{money(document.total, document.currency)}</span>
          <span className="ml-2"><StatusPill status={document.source === "zoiko" ? "approved" : "inactive"} label={document.source === "zoiko" ? "Zoiko" : "Stripe"} /></span>
          {document.status === "void" && <span className="ml-2"><StatusPill status="rejected" label="Void" /></span>}
        </div>
        <div className="flex flex-wrap gap-1.5">
          <button type="button" className={BTN} disabled={!!busy || !document.hasPdf}
            onClick={() => run("download", () => downloadBillingDocument(document))}>
            {busy === "download" ? spin : <Download size={13} />} {document.source === "zoiko" ? "PDF" : "Stripe PDF"}
          </button>
          {emailEvent && (
            <button type="button" className={BTN} disabled={!!busy}
              onClick={() => run("preview", async () => onPreview(await previewBillingEmail({ event_type: emailEvent, document_id: document.id })))}>
              {busy === "preview" ? spin : <Eye size={13} />} Preview email
            </button>
          )}
          <button type="button" className={BTN} disabled={!!busy}
            onClick={() => run("resend", async () => {
              const { results = [] } = await resendBillingDocument(document.id);
              setNote(resultNote(results));
              onSent?.();
            })}>
            {busy === "resend" ? spin : <Send size={13} />} Resend
          </button>
        </div>
      </div>
      {note && <p className={`mt-1 text-xs ${note.ok ? "text-success" : "text-error"}`}>{note.text}</p>}
    </li>
  );
}

export default function BillingEmailsDrawer({ organization, onClose, initialTab = "documents", initialDeliveryStatus = "" }) {
  const orgId = organization?.organization_id ?? null;
  const [tab, setTab] = useState(initialTab);
  const [suppressions, setSuppressions] = useState([]);
  const [clearReason, setClearReason] = useState("");
  const [emails, setEmails] = useState(null);
  const [problems, setProblems] = useState([]);
  const [health, setHealth] = useState(null);
  const [documents, setDocuments] = useState(null);
  const [invoices, setInvoices] = useState(null);
  const [deliveryStatus, setDeliveryStatus] = useState(initialDeliveryStatus);
  const [eventType, setEventType] = useState("");
  const [preview, setPreview] = useState(null);
  const [rowNote, setRowNote] = useState(null);
  const [error, setError] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  useEffect(() => {
    let cancelled = false;
    getEmailHealth().then((h) => !cancelled && setHealth(h)).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    getBillingEmailLog({ organization_id: orgId, delivery_status: deliveryStatus || undefined, event_type: eventType || undefined, limit: 200 })
      .then((data) => {
        if (cancelled) return;
        setEmails(data.emails || []);
        setProblems(data.deliveryProblems || []);
      })
      .catch((err) => !cancelled && setError(err.message || "Could not load the email log."));
    listBillingDocuments({ organization_id: orgId, page_size: 100 })
      .then((data) => !cancelled && setDocuments(data.documents || []))
      .catch(() => !cancelled && setDocuments([]));
    if (orgId != null) {
      listOrganizationInvoices(orgId)
        .then((data) => !cancelled && setInvoices(data.invoices || []))
        .catch(() => !cancelled && setInvoices([]));
    }
    return () => { cancelled = true; };
  }, [orgId, deliveryStatus, eventType, refreshKey]);

  useEffect(() => {
    let cancelled = false;
    listEmailSuppressions(orgId ?? undefined)
      .then((d) => !cancelled && setSuppressions(d.suppressions || []))
      .catch(() => !cancelled && setSuppressions([]));
    return () => { cancelled = true; };
  }, [orgId, refreshKey]);
  const suppressedSet = new Set(suppressions.map((s) => s.email));

  const clearSuppression = async (s) => {
    setRowNote(null);
    try {
      await clearEmailSuppression(s.id, clearReason);
      setClearReason("");
      setRowNote(`${s.email} can receive billing emails again.`);
      refresh();
    } catch (err) {
      setRowNote(err.message || "Could not clear the suppression.");
    }
  };

  const previewRow = async (e) => {
    setRowNote(null);
    try {
      const params = e.documentId
        ? { event_type: e.eventType, document_id: e.documentId }
        : { event_type: e.eventType, organization_id: e.organizationId };
      setPreview(await previewBillingEmail(params));
    } catch (err) {
      setRowNote(err.message || "This email cannot be previewed.");
    }
  };

  const resendRow = async (e) => {
    setRowNote(null);
    try {
      const { results = [] } = await resendBillingDocument(e.documentId);
      setRowNote(resultNote(results).text);
      refresh();
    } catch (err) {
      setRowNote(err.message || "Resend failed.");
    }
  };

  const tabBtn = (key, label, Icon) => (
    <button type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
      className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium ${tab === key ? "bg-primary text-white" : "text-foreground-secondary hover:bg-surface-muted"}`}>
      <Icon size={14} /> {label}
    </button>
  );

  return (
    <Drawer
      title={organization ? `${organization.organization_name} — documents & emails` : "Billing documents & emails"}
      subtitle="Invoices, order forms, credit notes, and every billing email with its delivery status"
      onClose={onClose}
      width="max-w-3xl"
    >
      <HealthBanner health={health} fallbackProblems={problems} />
      {error && <p className="mb-4 rounded-lg bg-error-light px-3 py-2 text-sm text-error">{error}</p>}

      {suppressions.length > 0 && tab !== "emails" && (
        <p role="alert" className="mb-3 rounded-lg border border-error/40 bg-error-light px-3 py-2 text-xs font-semibold text-error">
          Billing email bouncing: {suppressions.map((s) => s.email).join(", ")} &ndash; update contact
          <button type="button" className="ml-2 underline" onClick={() => setTab("emails")}>Open Emails</button>
        </p>
      )}
      <div className="mb-4 inline-flex rounded-lg border border-border p-0.5" role="tablist">
        {tabBtn("documents", "Documents", FileText)}
        {tabBtn("emails", "Emails", Mail)}
      </div>

      {tab === "documents" && (
        <>
          <section className="mb-6">
            <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-foreground-muted">Documents</h4>
            <p className="mb-2 text-xs text-foreground-muted">
              Zoiko documents (order forms, credit notes) carry a Zoiko number and PDF. Card invoices are Stripe&apos;s - Stripe&apos;s copy is the legal document.
            </p>
            {documents == null ? (
              <p className="text-sm text-foreground-muted">Loading…</p>
            ) : documents.length === 0 ? (
              <p className="text-sm text-foreground-muted">No documents yet. They appear when an order form or credit note is issued, or Stripe bills a card.</p>
            ) : (
              <ul className="divide-y divide-border-light">
                {documents.map((d) => <DocumentRow key={d.id} document={d} showOrg={orgId == null} onPreview={setPreview} onSent={refresh} />)}
              </ul>
            )}
          </section>
          {orgId != null && (
            <section className="mb-6">
              <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-foreground-muted">Card invoices (Stripe)</h4>
              {invoices == null ? (
                <p className="text-sm text-foreground-muted">Loading…</p>
              ) : invoices.length === 0 ? (
                <p className="text-sm text-foreground-muted">No card invoices recorded for this organization.</p>
              ) : (
                <ul className="divide-y divide-border-light">
                  {invoices.map((inv) => <InvoiceRow key={inv.id} organizationId={orgId} invoice={inv} onSent={refresh} />)}
                </ul>
              )}
            </section>
          )}
        </>
      )}

      {tab === "emails" && (
        <section>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap gap-1" role="group" aria-label="Filter by delivery status">
              {DELIVERY_FILTERS.map(([value, label]) => (
                <button key={value || "all"} type="button" aria-pressed={deliveryStatus === value} onClick={() => setDeliveryStatus(value)}
                  className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${deliveryStatus === value ? "border-primary bg-primary text-white" : "border-border text-foreground-secondary hover:bg-surface-muted"}`}>
                  {label}
                </button>
              ))}
            </div>
            <select value={eventType} onChange={(e) => setEventType(e.target.value)}
              className="rounded-lg border border-border bg-surface px-2 py-1 text-xs text-foreground" aria-label="Filter by email">
              <option value="">All emails</option>
              {Object.entries(EVENT_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </div>
          {rowNote && <p className="mb-2 text-xs text-foreground-secondary">{rowNote}</p>}
          {suppressions.length > 0 && (
            <div role="alert" className="mb-3 rounded-lg border border-error/40 bg-error-light px-3 py-2 text-xs text-error">
              {suppressions.map((s) => (
                <p key={s.id} className="py-0.5">
                  <strong>Billing email bouncing: {s.email}</strong> &ndash; update contact{s.reason === "complaint" ? " (marked as spam)" : ""}.
                </p>
              ))}
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <input value={clearReason} onChange={(ev) => setClearReason(ev.target.value)} aria-label="Reason for clearing the suppression"
                  placeholder="Reason to allow emails again (required)" className="min-w-[14rem] flex-1 rounded border border-border bg-surface px-2 py-1 text-foreground" />
                {suppressions.map((s) => (
                  <button key={s.id} type="button" className={BTN} disabled={clearReason.trim().length < 5} onClick={() => clearSuppression(s)}>
                    Clear {s.email}
                  </button>
                ))}
              </div>
            </div>
          )}
          {emails == null ? (
            <p className="text-sm text-foreground-muted">Loading…</p>
          ) : emails.length === 0 ? (
            <p className="text-sm text-foreground-muted">No billing emails recorded{deliveryStatus || eventType ? " for these filters" : ""}.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-foreground-muted">
                  <tr>
                    <th className="py-2 pr-3">When</th>
                    {orgId == null && <th className="py-2 pr-3">Organization</th>}
                    <th className="py-2 pr-3">Email</th>
                    <th className="py-2 pr-3">Recipient</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {emails.map((e) => {
                    const meta = DELIVERY[e.deliveryStatus] || { pill: "inactive", label: e.deliveryStatusLabel || e.outcome };
                    const canPreview = PREVIEWABLE.has(e.eventType) && (e.documentId || e.eventType === "billing.trial_ending");
                    return (
                      <tr key={e.id} className="border-t border-border-light align-top">
                        <td className="whitespace-nowrap py-2 pr-3 text-foreground-muted">{formatDateTime(e.createdAt)}</td>
                        {orgId == null && <td className="py-2 pr-3 text-foreground-secondary">{e.organizationName || e.organizationId || "—"}</td>}
                        <td className="py-2 pr-3 text-foreground">
                          {EVENT_LABEL[e.eventType] || e.eventType}
                          {e.documentNumber && <span className="block text-foreground-muted">{e.documentNumber}</span>}
                        </td>
                        <td className="break-all py-2 pr-3 text-foreground-secondary">{e.recipient}</td>
                        <td className="whitespace-nowrap py-2 pr-3" title={e.error || undefined}>
                          <StatusPill status={meta.pill} label={meta.label} />
                          {e.attempts > 1 && <span className="ml-1 text-foreground-muted">×{e.attempts}</span>}
                        </td>
                        <td className="whitespace-nowrap py-2 text-right">
                          {canPreview && <button type="button" className={BTN} onClick={() => previewRow(e)}><Eye size={12} /> Preview</button>}
                          {e.documentId && RESENDABLE.has(e.deliveryStatus) && (
                            <button type="button" className={`${BTN} ml-1`} disabled={suppressedSet.has((e.recipient || "").toLowerCase())}
                              title={suppressedSet.has((e.recipient || "").toLowerCase()) ? "This address is suppressed. Clear the suppression first." : undefined}
                              onClick={() => resendRow(e)}><Send size={12} /> Resend</button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      <PreviewModal preview={preview} onClose={() => setPreview(null)} />
    </Drawer>
  );
}
