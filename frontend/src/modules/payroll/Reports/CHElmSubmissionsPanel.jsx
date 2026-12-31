import { useState } from "react";
import { ChevronDown, ChevronUp, Loader2, Send, Inbox, XCircle } from "lucide-react";
import { buildSwissElmSubmissions, listSwissElmSubmissions, transitionSwissElmSubmission, transmitSwissElmSubmission } from "../../../service/payrollService";
import { CH_ELM_DOMAINS } from "../../../components/jurisdiction/switzerland/chComponentConfig";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { Field, LoadGate, Notice, PrimaryButton, inputClass, statusLabel, useLoadState } from "./reportsUi";

// Switzerland ELM (electronic salary statement for the cantonal authorities)
// — filing-side view, also embedded in the Swiss Employer Profile tab.
// Envelopes come ONLY from COMMITTED payslips; building never opens a network
// call (transport stays NOT_SENT until you transmit, which the backend refuses
// while CH_ELM_TRANSMIT_ENABLED=False). Authority RECEIVE/REJECT is recorded
// manually here — a rejection never touches payroll.

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const fetchSubmissions = () => listSwissElmSubmissions().then((rows) => (Array.isArray(rows) ? rows : []));

function StatusChip({ label, value }) {
  const tone = ["VALID", "SENT", "ACCEPTED", "SETTLED", "RECEIVED", "OK"].includes(value)
    ? "bg-primary/10 text-primary"
    : ["REJECTED", "ERROR", "FAILED"].includes(value)
    ? "bg-error/10 text-error"
    : "bg-foreground-muted/10 text-foreground-muted";
  return (
    <span className="inline-flex items-center gap-1">
      {label}
      <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${tone}`}>{value ? statusLabel(value) : "—"}</span>
    </span>
  );
}

function ElmRow({ sub, onChanged, busy, transmitEnabled }) {
  const [showPayload, setShowPayload] = useState(false);
  const [receipt, setReceipt] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [acting, setActing] = useState("");
  const [rowError, setRowError] = useState(null);

  async function act(action, reason) {
    setActing(action); setRowError(null);
    try {
      if (action === "RECEIVE") await transitionSwissElmSubmission(sub.submissionId, { action: "RECEIVE", receiptReference: receipt.trim() || null });
      if (action === "REJECT") await transitionSwissElmSubmission(sub.submissionId, { action: "REJECT", reason });
      if (action === "TRANSMIT") await transmitSwissElmSubmission(sub.submissionId);
      setRejecting(false);
      onChanged();
    } catch (e) {
      setRowError(e?.message || "Action failed.");
      setRejecting(false);
    } finally {
      setActing("");
    }
  }

  const notSent = sub.transportStatus === "NOT_SENT" || sub.transportStatus === "RECEIVED";
  const transmitOff = transmitEnabled === false;
  const name = `${sub.domain} · ${sub.periodKey}`;
  const receiptId = `ch-elm-receipt-${sub.submissionId}`;

  return (
    <div className="px-3 py-3 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[12px] font-bold text-foreground">{name}</span>
        <span className="text-[11px] text-foreground-muted">Receiver {sub.receiverId}</span>
        <span className="text-[11px] text-foreground-muted">Canton {sub.canton || "—"}</span>
        {sub.correctionOfId && <span className="rounded-full bg-warning/10 px-2 py-0.5 text-[10px] font-bold text-warning">Correction of #{sub.correctionOfId}</span>}
      </div>
      <div className="flex flex-wrap items-center gap-3 text-[11px] text-foreground-muted">
        <StatusChip label="Sent" value={sub.transportStatus} />
        <StatusChip label="Validation" value={sub.receiverValidationStatus} />
        <StatusChip label="Authority reply" value={sub.authorityAckStatus} />
        <StatusChip label="Settlement" value={sub.settlementStatus} />
      </div>
      {sub.receiptReference && <p className="text-[11px] text-foreground-muted">Receipt: <span className="font-mono">{sub.receiptReference}</span></p>}
      {sub.rejectionDetail && <p className="text-[11px] text-error">Rejected: {sub.rejectionDetail}</p>}
      {rowError && <p role="alert" className="text-[11px] font-medium text-error">{rowError}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => act("TRANSMIT")} disabled={busy || acting !== "" || !notSent || transmitOff}
          className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[11px] font-bold text-foreground-muted hover:text-foreground disabled:opacity-40"
          title={transmitOff ? "Sending to the authority is switched off on this platform." : "Send this envelope to the authority"}>
          <Send size={12} aria-hidden="true" /> {acting === "TRANSMIT" ? <Loader2 size={12} className="animate-spin" /> : "Transmit"}
        </button>
        <label htmlFor={receiptId} className="sr-only">Receipt reference for {name}</label>
        <input id={receiptId} className={`${inputClass} !w-44 !py-1.5`} value={receipt} onChange={(e) => setReceipt(e.target.value)} placeholder="Receipt reference" />
        <button type="button" onClick={() => act("RECEIVE")} disabled={busy || acting !== "" || !receipt.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-primary/10 px-3 py-1.5 text-[11px] font-bold text-primary hover:bg-primary/20 disabled:opacity-40">
          <Inbox size={12} aria-hidden="true" /> {acting === "RECEIVE" ? <Loader2 size={12} className="animate-spin" /> : "Record received"}
        </button>
        <button type="button" onClick={() => setRejecting(true)} disabled={busy || acting !== ""}
          className="inline-flex items-center gap-1.5 rounded-lg bg-error/10 px-3 py-1.5 text-[11px] font-bold text-error hover:bg-error/20 disabled:opacity-40">
          <XCircle size={12} aria-hidden="true" /> Record rejection
        </button>
        {sub.payload && (
          <button type="button" onClick={() => setShowPayload((s) => !s)} aria-expanded={showPayload}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-foreground-muted hover:text-foreground">
            {showPayload ? <ChevronUp size={12} aria-hidden="true" /> : <ChevronDown size={12} aria-hidden="true" />}
            {showPayload ? "Hide technical details" : "Show technical details"}
          </button>
        )}
      </div>
      {transmitOff && notSent && (
        <p className="text-[11px] text-foreground-muted">Transmit is unavailable: sending to the authority is switched off on this platform.</p>
      )}
      {showPayload && sub.payload && (
        <pre className="max-h-48 overflow-auto rounded-lg bg-muted/50 border border-border p-3 text-[10px] leading-relaxed text-foreground-muted whitespace-pre-wrap">
          {sub.payload}
        </pre>
      )}
      {rejecting && (
        <ConfirmDialog
          title="Record a rejection?"
          message={`Record that the authority rejected ${name}. Payroll is not changed.`}
          confirmLabel="Record rejection"
          reason
          reasonLabel="Rejection reason"
          busy={acting === "REJECT"}
          onConfirm={(reason) => act("REJECT", reason)}
          onClose={() => setRejecting(false)}
        />
      )}
    </div>
  );
}

export default function CHElmSubmissionsPanel() {
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [month, setMonth] = useState("");
  const [domain, setDomain] = useState("");
  const [building, setBuilding] = useState(false);
  const [buildMsg, setBuildMsg] = useState(null);
  const [buildError, setBuildError] = useState(null);
  const [transmitEnabled, setTransmitEnabled] = useState(null);
  const listState = useLoadState(fetchSubmissions);
  const list = listState.data || [];
  const yearInvalid = !/^\d{4}$/.test(year);

  async function build() {
    setBuilding(true); setBuildMsg(null); setBuildError(null);
    try {
      const res = await buildSwissElmSubmissions({
        year: Number(year),
        month: month ? Number(month) : null,
        domain: domain || null,
      });
      setTransmitEnabled(res?.transmitEnabled ?? null);
      const subs = res?.submissions || [];
      setBuildMsg(`Built ${subs.length} envelope${subs.length === 1 ? "" : "s"} for ${res?.periodKey}.`);
      listState.reload();
    } catch (e) {
      setBuildError(e?.message || "Could not build the ELM submissions.");
    } finally {
      setBuilding(false);
    }
  }

  return (
    <div className="bg-surface border border-border rounded-[14px] p-5 space-y-4">
      <div>
        <h3 className="text-[15px] font-bold text-foreground">ELM submissions</h3>
        <p className="mt-1 text-[12px] text-foreground-secondary">
          Electronic salary statements for the cantonal authorities, built from committed Switzerland payslips for a period.
          Building can be repeated safely and sends nothing; sending to the authority is a separate step.
        </p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-[110px_160px_160px_auto] items-end gap-3">
        <Field label="Year">
          <input className={inputClass} inputMode="numeric" value={year} aria-invalid={yearInvalid || undefined}
                 onChange={(e) => setYear(e.target.value.trim())} />
        </Field>
        <Field label="Month (optional)">
          <select className={inputClass} value={month} onChange={(e) => setMonth(e.target.value)}>
            <option value="">Whole year</option>
            {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
          </select>
        </Field>
        <Field label="Domain (optional)">
          <select className={inputClass} value={domain} onChange={(e) => setDomain(e.target.value)}>
            <option value="">All domains</option>
            {CH_ELM_DOMAINS.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
        </Field>
        <PrimaryButton busy={building} busyLabel="Building…" onClick={build} disabled={yearInvalid}>Build ELM submissions</PrimaryButton>
      </div>

      {transmitEnabled === false && (
        <Notice tone="info">Sending to the authority is switched off on this platform. Envelopes stay &quot;Not sent&quot; until it is switched on.</Notice>
      )}
      {buildMsg && <p role="status" className="text-[12px] font-medium text-primary">{buildMsg}</p>}
      {buildError && <Notice tone="error">{buildError}</Notice>}

      <div className="overflow-hidden rounded-xl border border-border">
        <LoadGate state={listState} loadingText="Loading ELM submissions…">
          {list.length === 0 ? (
            <p className="px-4 py-8 text-center text-[12px] text-foreground-muted">
              No ELM submissions yet — commit Switzerland payslips for a period, then build them here.
            </p>
          ) : (
            <div className="divide-y divide-border-light">
              {list.map((sub) => (
                <ElmRow key={sub.submissionId} sub={sub} onChanged={listState.reload} busy={listState.loading} transmitEnabled={transmitEnabled} />
              ))}
            </div>
          )}
        </LoadGate>
      </div>
    </div>
  );
}
