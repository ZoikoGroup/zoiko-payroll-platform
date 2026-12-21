import { useCallback, useEffect, useRef, useState } from "react";
import {
  CalendarClock, CheckCircle2, Download, Eye, FilePen, FileText, Loader2, Receipt, RefreshCcw, Upload, XCircle,
} from "lucide-react";
import Drawer from "../../Drawer";
import Modal from "../../Modal";
import SendConfirmDialog from "../SendConfirmDialog";
import PdfPreviewModal from "../PdfPreviewModal";
import StatusPill from "../../StatusPill";
import CountryLimitOverrideDialog from "../CountryLimitOverrideDialog";
import ContractTermsForm from "./ContractTermsForm";
import { useToast } from "../../../context/ToastContext";
import { isDowngradeBlockedError } from "../../../utils/planLimits";
import {
  acceptOrderForm, changeOrderForm, downloadBillingDocument, endOrderForm, getOrderFormHistory, issueContractInvoice,
  markInvoicePaid, sendOrderForm, uploadSignedContract,
} from "../../../service/commandCenterService";
import {
  FREQUENCIES, STATUS_META, addYears, describeLimits, formatDay, frequencyLabel, isoDay, money, parseDay,
  payloadFromTerms, readPrice, statusDetail, termsFromOrderForm, todayIso, validateTerms,
} from "./orderFormTerms";

const btn = "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold "
  + "text-foreground-secondary hover:bg-surface-muted disabled:opacity-50";
const primaryBtn = "inline-flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white "
  + "hover:bg-primary-hover disabled:opacity-50";
const ghostBtn = "rounded-lg bg-surface-muted px-4 py-2 text-sm font-medium text-foreground-secondary hover:bg-border-light disabled:opacity-50";
const inputCls = "mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground";

const EVENT_LABEL = {
  ENTERPRISE_ORDER_FORM_RECORDED: "Contract recorded",
  ENTERPRISE_ORDER_FORM_AMENDED: "Contract amended",
  ENTERPRISE_ORDER_FORM_RENEWED: "Contract renewed",
  ENTERPRISE_ORDER_FORM_ENDED: "Contract ended",
  CONTRACT_INVOICE_ISSUED: "Invoice issued",
  CONTRACT_INVOICE_PAID: "Invoice marked paid",
  SIGNED_CONTRACT_UPLOADED: "Signed contract uploaded",
  COUNTRY_LIMIT_DOWNGRADE_OVERRIDE: "Country limit override",
};

const INVOICE_PILL = { PAID: "active", OPEN: "pending", PAST_DUE: "rejected", OVERDUE: "rejected", VOID: "inactive" };

function when(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function priceText(price) {
  if (!price || price.amount == null) return "No price on file";
  return `${money(price.amount, price.currency)} ${frequencyLabel(price.frequency)}`.trim();
}

// "Before -> after" lines for an amend / renew event.
function changeLines(before = {}, after = {}) {
  const lines = [];
  if (before.contract_reference !== after.contract_reference) {
    lines.push(`Reference: ${before.contract_reference || "—"} → ${after.contract_reference || "—"}`);
  }
  if (before.term_start !== after.term_start || before.term_end !== after.term_end) {
    lines.push(`Term: ${formatDay(before.term_start)} – ${before.term_end ? formatDay(before.term_end) : "open"} → `
      + `${formatDay(after.term_start)} – ${after.term_end ? formatDay(after.term_end) : "open"}`);
  }
  const bp = readPrice(before.negotiated_price_terms);
  const ap = readPrice(after.negotiated_price_terms);
  if (bp.amount !== ap.amount || bp.currency !== ap.currency || bp.frequency !== ap.frequency) {
    lines.push(`Price: ${priceText(bp)} → ${priceText(ap)}`);
  }
  const bl = describeLimits(before.negotiated_scale_limits || {});
  const al = describeLimits(after.negotiated_scale_limits || {});
  al.numeric.forEach((line, i) => { if (line !== bl.numeric[i]) lines.push(`${bl.numeric[i]} → ${line}`); });
  const added = al.on.filter((f) => !bl.on.includes(f));
  const removed = bl.on.filter((f) => !al.on.includes(f));
  if (added.length) lines.push(`Switched on: ${added.join(", ")}`);
  if (removed.length) lines.push(`Switched off: ${removed.join(", ")}`);
  return lines;
}

// ── Amend / renew ──────────────────────────────────────────────────────────

function ChangeContractDialog({ row, mode, onClose, onDone }) {
  const { addToast } = useToast() || {};
  const renewing = mode === "RENEWED";
  const [terms, setTerms] = useState(() => {
    const t = termsFromOrderForm(row);
    if (renewing) {
      // A new term starts the day after the current one ends (today when it
      // already ended or never had an end), for one year by default.
      const end = parseDay(row.term_end);
      const today = parseDay(todayIso());
      const start = end && end >= today ? new Date(end.getFullYear(), end.getMonth(), end.getDate() + 1) : today;
      t.term_start = isoDay(start);
      t.term_end = addYears(t.term_start, 1);
      t.open_ended = false;
    }
    return t;
  });
  const [reason, setReason] = useState(renewing ? "Contract renewed" : "");
  const [showErrors, setShowErrors] = useState(false);
  const [busy, setBusy] = useState(false);
  const [countryBlock, setCountryBlock] = useState(null);
  const { errors, warnings } = validateTerms(terms);

  const [confirmEmail, setConfirmEmail] = useState(false);     // A1: recipients confirmation
  const [sendChoice, setSendChoice] = useState(false);         // the explicit choice, kept for a country-limit retry

  async function submit(override = null, sendEmail = sendChoice) {
    const payload = payloadFromTerms(terms);
    setSendChoice(sendEmail);
    setBusy(true);
    try {
      await changeOrderForm(row.organization_id, {
        send_email: sendEmail,
        change: mode,
        reason: reason.trim(),
        contract_reference: payload.contract_reference,
        negotiated_scale_limits: payload.negotiated_scale_limits,
        negotiated_price_terms: payload.negotiated_price_terms,
        term_start: payload.term_start,
        term_end: payload.term_end,
        clear_term_end: payload.term_end === null,
        ...(override ? { override_country_limit: true, override_reason: override } : {}),
      });
      addToast?.(renewing ? "Contract renewed. A new order form document was issued." : "Contract amended. A new order form document was issued.", "success");
      onDone();
    } catch (err) {
      if (override) throw err;
      if (isDowngradeBlockedError(err)) setCountryBlock(err);
      else addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  function onSubmit(e) {
    e.preventDefault();
    setShowErrors(true);
    if (Object.keys(errors).length || !reason.trim()) return;
    setConfirmEmail(true);
  }

  return (
    <>
      {confirmEmail && (
        <SendConfirmDialog title={`${renewing ? "Renew" : "Amend"} the contract for ${row.organization_name} and email the new order form?`}
          organizationId={row.organization_id} confirmLabel={renewing ? "Renew & email" : "Amend & email"}
          onConfirm={() => submit(null, true)} onSkip={() => submit(null, false)} onClose={() => setConfirmEmail(false)} />
      )}
      {countryBlock && (
        <CountryLimitOverrideDialog
          error={countryBlock}
          onOverride={(r) => submit(r)}
          onClose={() => setCountryBlock(null)}
        />
      )}
      <Modal title={`${renewing ? "Renew" : "Amend"} contract · ${row.organization_name}`} onClose={() => !busy && onClose()} maxWidth="max-w-3xl">
        <form onSubmit={onSubmit} className="space-y-4">
          <p className="text-sm text-foreground-muted">
            {renewing
              ? "A new term on the same organization. Adjust the terms if they changed at renewal."
              : "Change the terms mid-contract. The previous terms stay in the history."}
          </p>
          <ContractTermsForm value={terms} onChange={setTerms} errors={showErrors ? errors : {}} warnings={warnings} />
          <label className="block">
            <span className="text-xs font-medium text-foreground-secondary">Reason *</span>
            <input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              maxLength={500}
              placeholder={renewing ? "e.g. Renewed for 2027 at the same terms" : "e.g. Addendum 2: two more countries"}
              className={inputCls}
            />
            {showErrors && !reason.trim() && <p className="mt-1 text-[11px] text-error">Say why the contract changes.</p>}
          </label>
          <div className="flex justify-end gap-3">
            <button type="button" onClick={onClose} disabled={busy} className={ghostBtn}>Cancel</button>
            <button type="submit" disabled={busy} className={primaryBtn}>
              {busy && <Loader2 size={15} className="animate-spin" />}
              {renewing ? "Renew contract" : "Save amendment"}
            </button>
          </div>
        </form>
      </Modal>
    </>
  );
}

// ── End ────────────────────────────────────────────────────────────────────

function EndContractDialog({ row, onClose, onDone }) {
  const { addToast } = useToast() || {};
  const [reason, setReason] = useState("");
  const [understood, setUnderstood] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    if (!reason.trim() || !understood) return;
    setBusy(true);
    try {
      await endOrderForm(row.organization_id, reason.trim());
      addToast?.(`Contract ${row.contract_reference} ended.`, "success");
      onDone();
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="End this contract?" onClose={() => !busy && onClose()} maxWidth="max-w-md">
      <form onSubmit={submit} className="space-y-4">
        <div className="rounded-lg border border-error/30 bg-error-light px-3.5 py-3 text-xs text-error">
          <p className="font-semibold">{row.organization_name} loses paid access today.</p>
          <p className="mt-1">
            Its subscription is cancelled and the term ends today. Nothing is deleted, and renewing the contract
            later re-activates it. To end it on a future date instead, amend the term end.
          </p>
        </div>
        <label className="block">
          <span className="text-xs font-medium text-foreground-secondary">Reason *</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500}
                 placeholder="e.g. Customer did not renew" className={inputCls} />
        </label>
        <label className="flex items-start gap-2 text-sm text-foreground">
          <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} className="mt-1" />
          I understand the organization loses access to paid features now.
        </label>
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onClose} disabled={busy} className={ghostBtn}>Cancel</button>
          <button type="submit" disabled={busy || !reason.trim() || !understood}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-error px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {busy && <Loader2 size={15} className="animate-spin" />} End contract
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Invoice ────────────────────────────────────────────────────────────────

function nextPeriod(row, lastInvoiceEnd) {
  const months = FREQUENCIES.find((f) => f.value === row.price?.frequency)?.months || 12;
  const start = lastInvoiceEnd || parseDay(row.term_start) || new Date();
  const end = new Date(start.getFullYear(), start.getMonth() + months, start.getDate() - 1);
  const termEnd = parseDay(row.term_end);
  return { start: isoDay(start), end: isoDay(termEnd && end > termEnd ? termEnd : end) };
}

function InvoiceDialog({ row, lastInvoiceEnd, onClose, onDone }) {
  const { addToast } = useToast() || {};
  const period = nextPeriod(row, lastInvoiceEnd);
  const [form, setForm] = useState({
    period_start: period.start,
    period_end: period.end,
    amount: row.price?.amount ?? "",
    currency: row.price?.currency || "USD",
    note: "",
  });
  const [busy, setBusy] = useState(false);
  const [confirmEmail, setConfirmEmail] = useState(false);   // A1: recipients confirmation before "Issue & email"
  const valid = form.period_start && form.period_end && form.period_end >= form.period_start && Number(form.amount) > 0;

  // sendEmail is explicit: true emails the billing contacts (after the confirm dialog), false only issues it.
  async function issue(sendEmail) {
    const res = await issueContractInvoice(row.organization_id, {
      period_start: form.period_start, period_end: form.period_end, amount: Number(form.amount),
      currency: form.currency, note: form.note || undefined, send_email: sendEmail,
    });
    addToast?.(sendEmail
      ? `Invoice ${res.document?.number || ""} issued and emailed to the organization's billing contacts.`
      : `Invoice ${res.document?.number || ""} issued. It has not been emailed.`, "success");
    onDone();
  }

  async function submit(e) {
    e.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    try {
      await issue(false);
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={`Issue invoice · ${row.organization_name}`} onClose={() => !busy && onClose()} maxWidth="max-w-lg">
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-foreground-muted">
          A numbered Zoiko invoice (ZP-INV) with a PDF. Choose whether to email it to the organization now. It counts as outstanding in
          Revenue &amp; Collections until you mark it paid.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="text-xs font-medium text-foreground-secondary">Period start</span>
            <input type="date" value={form.period_start} onChange={(e) => setForm({ ...form, period_start: e.target.value })} className={inputCls} />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-foreground-secondary">Period end</span>
            <input type="date" value={form.period_end} min={form.period_start} onChange={(e) => setForm({ ...form, period_end: e.target.value })} className={inputCls} />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-foreground-secondary">Amount</span>
            <input type="number" min={0} step="0.01" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} className={inputCls} />
          </label>
          <label className="block">
            <span className="text-xs font-medium text-foreground-secondary">Currency</span>
            <input value={form.currency} maxLength={3} onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })} className={inputCls} />
          </label>
          <label className="block sm:col-span-2">
            <span className="text-xs font-medium text-foreground-secondary">Note on the invoice (optional)</span>
            <input value={form.note} maxLength={300} onChange={(e) => setForm({ ...form, note: e.target.value })}
                   placeholder="e.g. Payment due within 30 days" className={inputCls} />
          </label>
        </div>
        <p className="text-sm text-foreground">
          Total: <span className="font-semibold">{money(form.amount, form.currency)}</span>
          <span className="text-foreground-muted"> · {formatDay(form.period_start)} – {formatDay(form.period_end)}</span>
        </p>
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onClose} disabled={busy} className={ghostBtn}>Cancel</button>
          <button type="submit" disabled={busy || !valid} className={ghostBtn}>
            {busy && <Loader2 size={15} className="animate-spin" />} Issue only (no email)
          </button>
          <button type="button" disabled={busy || !valid} onClick={() => setConfirmEmail(true)} className={primaryBtn}>
            Issue &amp; email invoice
          </button>
        </div>
      </form>
      {confirmEmail && (
        <SendConfirmDialog title={`Issue and email this invoice to ${row.organization_name}?`}
          organizationId={row.organization_id} confirmLabel="Issue & email"
          onConfirm={() => issue(true)} onClose={() => setConfirmEmail(false)} />
      )}
    </Modal>
  );
}

function MarkPaidDialog({ row, invoice, onClose, onDone }) {
  const { addToast } = useToast() || {};
  const [paidOn, setPaidOn] = useState(todayIso());
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      await markInvoicePaid(row.organization_id, invoice.id, { paid_on: paidOn, payment_reference: reference || undefined });
      addToast?.(`Invoice ${invoice.document_number || ""} marked paid.`, "success");
      onDone();
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={`Mark ${invoice.document_number || "invoice"} paid`} onClose={() => !busy && onClose()} maxWidth="max-w-md">
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-foreground">{money(invoice.total, invoice.currency)} received from {row.organization_name}.</p>
        <label className="block">
          <span className="text-xs font-medium text-foreground-secondary">Paid on</span>
          <input type="date" value={paidOn} max={todayIso()} onChange={(e) => setPaidOn(e.target.value)} className={inputCls} />
        </label>
        <label className="block">
          <span className="text-xs font-medium text-foreground-secondary">Payment reference (optional)</span>
          <input value={reference} maxLength={200} onChange={(e) => setReference(e.target.value)}
                 placeholder="e.g. bank transfer ID" className={inputCls} />
        </label>
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onClose} disabled={busy} className={ghostBtn}>Cancel</button>
          <button type="submit" disabled={busy} className={primaryBtn}>
            {busy && <Loader2 size={15} className="animate-spin" />} Mark paid
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ── Drawer ─────────────────────────────────────────────────────────────────

const TABS = [
  { key: "overview", label: "Overview" },
  { key: "invoices", label: "Invoices" },
  { key: "documents", label: "Documents" },
  { key: "history", label: "History" },
];

export default function ContractDrawer({ row, onClose, onChanged }) {
  const { addToast } = useToast() || {};
  const [tab, setTab] = useState("overview");
  const [history, setHistory] = useState(null);
  const [loading, setLoading] = useState(true);
  const [dialog, setDialog] = useState(null); // {type, invoice?}
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setHistory(await getOrderFormHistory(row.organization_id));
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setLoading(false);
    }
  }, [row.organization_id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]); // eslint-disable-line react-hooks/set-state-in-effect

  const done = () => { setDialog(null); load(); onChanged?.(); };
  const meta = STATUS_META[row.status] || STATUS_META.active;
  const ended = row.status === "ended";
  const pendingForm = row.status === "draft" || row.status === "sent";
  const [stepBusy, setStepBusy] = useState(false);
  const [confirmSendForm, setConfirmSendForm] = useState(false);
  const [confirmAccept, setConfirmAccept] = useState(false);       // A1: "Record as signed" emails the signed copy
  const [preview, setPreview] = useState(null);   // A2: in-app PDF preview   // A1: recipients confirmation
  async function runStep(fn, okMsg) {
    setStepBusy(true);
    try {
      await fn(row.organization_id);
      addToast?.(okMsg, "success");
      load();
      onChanged?.();
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setStepBusy(false);
    }
  }
  const limits = describeLimits(row.negotiated_scale_limits);
  const invoices = history?.invoices || [];
  const documents = history?.documents || [];
  const events = history?.events || [];
  const lastInvoiceEnd = (() => {
    const ev = events.find((e) => e.event_type === "CONTRACT_INVOICE_ISSUED" && e.payload?.period_end);
    const d = ev ? parseDay(ev.payload.period_end) : null;
    return d ? new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1) : null;
  })();

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.type && file.type !== "application/pdf") {
      addToast?.("Choose a PDF file.", "error");
      return;
    }
    setUploading(true);
    try {
      await uploadSignedContract(row.organization_id, file);
      addToast?.("Signed contract uploaded.", "success");
      load();
      onChanged?.();
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setUploading(false);
    }
  }

  async function download(doc) {
    try {
      await downloadBillingDocument(doc);
    } catch (err) {
      addToast?.(err.message, "error");
    }
  }

  return (
    <>
      <Drawer
        title={row.organization_name}
        subtitle={`Contract ${row.contract_reference} · ${row.organization_code || ""}`}
        badge={<StatusPill status={meta.pill} label={meta.label} />}
        onClose={onClose}
        width="max-w-2xl"
      >
        <div className="mb-4 flex flex-wrap gap-2">
          {pendingForm && (
            <>
              <button type="button" className={btn} disabled={stepBusy}
                      onClick={() => setConfirmSendForm(true)}>
                <FileText size={14} /> {row.status === "sent" ? "Send again" : "Send to customer"}
              </button>
              <button type="button" className={btn} disabled={stepBusy || row.status !== "sent"}
                      title={row.status !== "sent" ? "Send the order form first" : undefined}
                      onClick={() => setConfirmAccept(true)}>
                <CheckCircle2 size={14} /> Record as signed (activate)
              </button>
            </>
          )}
          {!ended && !pendingForm && (
            <button type="button" className={btn} onClick={() => setDialog({ type: "amend" })}>
              <FilePen size={14} /> Amend
            </button>
          )}
          {!pendingForm && (
            <button type="button" className={btn} onClick={() => setDialog({ type: "renew" })}>
              <RefreshCcw size={14} /> Renew
            </button>
          )}
          {!ended && !pendingForm && (
            <button type="button" className={btn} onClick={() => setDialog({ type: "invoice" })}
                    disabled={!(Number(row.price?.amount) > 0)} title={Number(row.price?.amount) > 0 ? undefined : "Add a price first"}>
              <Receipt size={14} /> Issue invoice
            </button>
          )}
          <button type="button" className={btn} onClick={() => fileRef.current?.click()} disabled={uploading}>
            {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
            {row.has_signed_contract ? "Replace signed PDF" : "Upload signed PDF"}
          </button>
          <input ref={fileRef} type="file" accept="application/pdf" className="hidden" onChange={onFile} />
          {!ended && (
            <button type="button" className={`${btn} ml-auto border-error/40 text-error hover:bg-error-light`}
                    onClick={() => setDialog({ type: "end" })}>
              <XCircle size={14} /> End contract
            </button>
          )}
        </div>

        <div className="mb-4 flex gap-1 border-b border-border" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => setTab(t.key)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === t.key ? "border-primary font-semibold text-foreground" : "border-transparent text-foreground-muted hover:text-foreground"}`}
            >
              {t.label}
              {t.key === "invoices" && invoices.length > 0 && <span className="ml-1 text-xs text-foreground-muted">({invoices.length})</span>}
            </button>
          ))}
        </div>

        {loading && !history ? (
          <div className="flex items-center gap-2 py-10 text-sm text-foreground-muted"><Loader2 size={16} className="animate-spin" /> Loading…</div>
        ) : tab === "overview" ? (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-border p-3">
                <p className="flex items-center gap-1.5 text-xs text-foreground-muted"><CalendarClock size={13} /> Term</p>
                <p className="mt-1 text-sm font-semibold text-foreground">
                  {formatDay(row.term_start)} – {row.term_end ? formatDay(row.term_end) : "open-ended"}
                </p>
                <p className="text-xs text-foreground-muted">{statusDetail(row)}</p>
              </div>
              <div className="rounded-xl border border-border p-3">
                <p className="text-xs text-foreground-muted">Price</p>
                <p className="mt-1 text-sm font-semibold text-foreground">{priceText(row.price)}</p>
                {row.price?.monthly && (
                  <p className="text-xs text-foreground-muted">≈ {money(row.price.monthly, row.price.currency)} per month (counted in MRR)</p>
                )}
              </div>
              <div className="rounded-xl border border-border p-3">
                <p className="text-xs text-foreground-muted">Outstanding invoices</p>
                <p className="mt-1 text-sm font-semibold text-foreground">
                  {row.outstanding?.length ? row.outstanding.map((o) => money(o.total, o.currency)).join(" · ") : "None"}
                </p>
                <p className="text-xs text-foreground-muted">{row.invoice_count} invoice{row.invoice_count === 1 ? "" : "s"} issued</p>
              </div>
              <div className="rounded-xl border border-border p-3">
                <p className="text-xs text-foreground-muted">Signed contract</p>
                <p className="mt-1 text-sm font-semibold text-foreground">{row.has_signed_contract ? "On file" : "Not uploaded"}</p>
                <p className="text-xs text-foreground-muted">Recorded by {row.signed_by_name || "—"} · {when(row.created_at)}</p>
              </div>
            </div>
            <div className="rounded-xl border border-border p-4">
              <p className="mb-2 text-sm font-semibold text-foreground">What the contract includes</p>
              <ul className="space-y-1 text-sm text-foreground">
                {limits.numeric.map((l) => <li key={l}>{l}</li>)}
              </ul>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {limits.on.map((f) => (
                  <span key={f} className="inline-flex items-center gap-1 rounded-full bg-success-light px-2 py-0.5 text-xs text-success">
                    <CheckCircle2 size={12} /> {f}
                  </span>
                ))}
                {limits.off.map((f) => (
                  <span key={f} className="inline-flex items-center gap-1 rounded-full bg-surface-muted px-2 py-0.5 text-xs text-foreground-muted line-through">
                    {f}
                  </span>
                ))}
              </div>
            </div>
          </div>
        ) : tab === "invoices" ? (
          invoices.length === 0 ? (
            <div className="py-10 text-center text-sm text-foreground-muted">
              No contract invoices yet.
              {!ended && Number(row.price?.amount) > 0 && <> <button type="button" className="font-medium text-primary" onClick={() => setDialog({ type: "invoice" })}>Issue the first one</button>.</>}
              {!ended && !(Number(row.price?.amount) > 0) && <> Add a price first.</>}
            </div>
          ) : (
            <div className="overflow-hidden rounded-xl border border-border">
              <table className="w-full text-sm">
                <thead className="bg-background text-left text-xs text-foreground-muted">
                  <tr><th className="px-3 py-2">Invoice</th><th className="px-3 py-2">Issued</th><th className="px-3 py-2 text-right">Amount</th><th className="px-3 py-2">Status</th><th className="px-3 py-2" /></tr>
                </thead>
                <tbody>
                  {invoices.map((inv) => (
                    <tr key={inv.id} className="border-t border-border-light">
                      <td className="px-3 py-2 font-mono text-xs text-foreground">{inv.document_number || `#${inv.id}`}</td>
                      <td className="px-3 py-2 text-foreground-muted">{when(inv.issued_at)}</td>
                      <td className="px-3 py-2 text-right font-medium text-foreground">{money(inv.total, inv.currency)}</td>
                      <td className="px-3 py-2"><StatusPill status={INVOICE_PILL[inv.status] || "inactive"} label={inv.status === "OPEN" ? "Outstanding" : inv.status.toLowerCase().replace(/_/g, " ")} /></td>
                      <td className="px-3 py-2">
                        <div className="flex justify-end gap-1.5">
                          {inv.document_id && (
                            <button type="button" className={btn}
                                    onClick={() => setPreview({ id: inv.document_id, number: inv.document_number })}>
                              <Eye size={13} /> View
                            </button>
                          )}
                          {inv.document_id && (
                            <button type="button" className={btn} title="Download PDF" aria-label="Download PDF"
                                    onClick={() => download({ id: inv.document_id, number: inv.document_number })}>
                              <Download size={13} />
                            </button>
                          )}
                          {["OPEN", "PAST_DUE", "OVERDUE"].includes(inv.status) && (
                            <button type="button" className={btn} onClick={() => setDialog({ type: "paid", invoice: inv })}>
                              <CheckCircle2 size={13} /> Mark paid
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        ) : tab === "documents" ? (
          documents.length === 0 ? (
            <p className="py-10 text-center text-sm text-foreground-muted">No documents yet.</p>
          ) : (
            <ul className="divide-y divide-border-light rounded-xl border border-border">
              {documents.map((doc) => (
                <li key={doc.id} className="flex items-center gap-3 px-3 py-2.5">
                  <FileText size={16} className="shrink-0 text-foreground-muted" />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-foreground">
                      {doc.kindLabel}{doc.number ? ` · ${doc.number}` : doc.filename ? ` · ${doc.filename}` : ""}
                    </p>
                    <p className="text-xs text-foreground-muted">
                      {when(doc.issuedAt)}{doc.total && Number(doc.total) > 0 ? ` · ${money(doc.total, doc.currency)}` : ""}
                      {doc.status === "void" ? " · void" : ""}
                    </p>
                  </div>
                  {doc.hasPdf && (
                    <span className="flex gap-1.5">
                      <button type="button" className={btn} onClick={() => setPreview(doc)}><Eye size={13} /> View</button>
                      <button type="button" className={btn} title="Download PDF" aria-label="Download PDF" onClick={() => download(doc)}><Download size={13} /></button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )
        ) : events.length === 0 ? (
          <p className="py-10 text-center text-sm text-foreground-muted">No history yet.</p>
        ) : (
          <ol className="relative space-y-4 border-l border-border pl-5">
            {events.map((ev) => {
              const p = ev.payload || {};
              const lines = ev.event_type.endsWith("_AMENDED") || ev.event_type.endsWith("_RENEWED")
                ? changeLines(p.before, p.after) : [];
              return (
                <li key={ev.id} className="relative">
                  <span className="absolute -left-[25px] top-1 h-2.5 w-2.5 rounded-full border-2 border-surface bg-primary" />
                  <p className="text-sm font-semibold text-foreground">{EVENT_LABEL[ev.event_type] || ev.event_type}</p>
                  <p className="text-xs text-foreground-muted">{when(ev.created_at)} · {ev.actor_name || "System"}</p>
                  {p.reason && <p className="mt-1 text-sm text-foreground">“{p.reason}”</p>}
                  {ev.event_type === "CONTRACT_INVOICE_ISSUED" && (
                    <p className="mt-1 text-xs text-foreground-secondary">
                      {money(p.amount, p.currency)} · {formatDay(p.period_start)} – {formatDay(p.period_end)}
                    </p>
                  )}
                  {ev.event_type === "CONTRACT_INVOICE_PAID" && p.payment_reference && (
                    <p className="mt-1 text-xs text-foreground-secondary">Reference {p.payment_reference}</p>
                  )}
                  {ev.event_type === "SIGNED_CONTRACT_UPLOADED" && p.filename && (
                    <p className="mt-1 text-xs text-foreground-secondary">{p.filename}</p>
                  )}
                  {lines.length > 0 && (
                    <ul className="mt-1 space-y-0.5 text-xs text-foreground-secondary">
                      {lines.map((l) => <li key={l}>{l}</li>)}
                    </ul>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </Drawer>

      {dialog?.type === "amend" && <ChangeContractDialog row={row} mode="AMENDED" onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.type === "renew" && <ChangeContractDialog row={row} mode="RENEWED" onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.type === "end" && <EndContractDialog row={row} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.type === "invoice" && <InvoiceDialog row={row} lastInvoiceEnd={lastInvoiceEnd} onClose={() => setDialog(null)} onDone={done} />}
      {confirmSendForm && (
        <SendConfirmDialog title={`Send order form ${row.contract_reference} to ${row.organization_name}?`}
          organizationId={row.organization_id} confirmLabel="Send order form"
          onConfirm={async () => {
            await sendOrderForm(row.organization_id);
            addToast?.("Order form emailed to the billing contacts.", "success");
            load();
            onChanged?.();
          }}
          onClose={() => setConfirmSendForm(false)} />
      )}
      {confirmAccept && (
        <SendConfirmDialog title={`Record ${row.contract_reference} as signed and email the signed copy?`}
          organizationId={row.organization_id} confirmLabel="Activate & email"
          onConfirm={() => runStep((id) => acceptOrderForm(id, true), "Order form accepted and emailed. The subscription is now active.")}
          onSkip={() => runStep((id) => acceptOrderForm(id, false), "Order form accepted (not emailed). The subscription is now active.")}
          onClose={() => setConfirmAccept(false)} />
      )}
      {preview && <PdfPreviewModal document={preview} onClose={() => setPreview(null)} />}
      {dialog?.type === "paid" && <MarkPaidDialog row={row} invoice={dialog.invoice} onClose={() => setDialog(null)} onDone={done} />}
    </>
  );
}
