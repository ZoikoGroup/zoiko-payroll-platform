import { useCallback, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  buildIndiaTdsLiability, getIndiaTdsLedger, recordIndiaTdsChallan, reverseIndiaTdsChallan,
} from "../../../service/payrollService";
import ConfirmDialog from "../../../components/ConfirmDialog";
import {
  Field, LoadGate, Notice, PrimaryButton, cardClass, formatDate, formatMoney, inputClass, sectionTitleClass, useLoadState,
} from "./reportsUi";

// India salary TDS deposit ledger (Income-tax Rules 2026, rule 218): per month,
// the TDS deducted from finalized payslips, the due date (7th of the next month;
// March by 30 April), the challans deposited and what is still outstanding.
// Every figure comes from the backend; a challan is recorded or reversed, never edited.
const MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"];
const money = (value) => formatMoney(value ?? 0, "INR");

function currentIndiaTaxYear() {
  const now = new Date();
  const startYear = now.getMonth() + 1 >= 4 ? now.getFullYear() : now.getFullYear() - 1;
  return `${startYear}-${String(startYear + 1).slice(-2)}`;
}

// "2026-27" + month index 0..11 (April first) -> { year, month }
function monthOf(taxYear, index) {
  const start = Number((taxYear || "").split("-")[0]);
  const month = ((index + 3) % 12) + 1;
  return { year: index >= 9 ? start + 1 : start, month };
}

const STATUS = {
  PAID: ["bg-success/10 text-success", "Paid"], PART_PAID: ["bg-warning/10 text-foreground", "Part paid"],
  ACCRUED: ["bg-error/10 text-error", "Not deposited"], OVERPAID: ["bg-warning/10 text-foreground", "Overpaid"],
  NIL: ["bg-surface-muted text-foreground-muted", "Nil"],
};
const EMPTY_CHALLAN = { bsrCode: "", challanSerial: "", depositDate: "", taxAmount: "" };

function ChallanForm({ liability, onSaved }) {
  const [form, setForm] = useState(EMPTY_CHALLAN);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  async function save() {
    setBusy(true);
    setError("");
    try {
      await recordIndiaTdsChallan(liability.id, form);
      setForm(EMPTY_CHALLAN);
      onSaved();
    } catch (err) {
      setError(err.message || "Could not record the challan.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 space-y-3">
      <p className="text-[12px] font-semibold text-foreground">Record a challan</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <Field label="BSR code (7 digits)"><input className={inputClass} inputMode="numeric" value={form.bsrCode} onChange={set("bsrCode")} maxLength={7} /></Field>
        <Field label="Challan serial (5 digits)"><input className={inputClass} inputMode="numeric" value={form.challanSerial} onChange={set("challanSerial")} maxLength={5} /></Field>
        <Field label="Deposit date"><input className={inputClass} type="date" value={form.depositDate} onChange={set("depositDate")} /></Field>
        <Field label="Amount (₹)"><input className={inputClass} type="number" min="0" step="0.01" value={form.taxAmount} onChange={set("taxAmount")} /></Field>
      </div>
      <div className="flex justify-end">
        <PrimaryButton busy={busy} busyLabel="Saving…" onClick={save}
          disabled={!form.bsrCode || !form.challanSerial || !form.depositDate || !form.taxAmount}>
          Record challan
        </PrimaryButton>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
    </div>
  );
}

export default function INTdsLedgerPanel({ years = [] } = {}) {
  const [taxYear, setTaxYear] = useState(() => {
    const current = currentIndiaTaxYear();
    return years.length && !years.includes(current) ? years[0] : current;
  });
  const fetchLedger = useCallback(() => getIndiaTdsLedger(taxYear), [taxYear]);
  const ledgerState = useLoadState(fetchLedger);
  const ledger = ledgerState.data;
  const [error, setError] = useState("");
  const [building, setBuilding] = useState(null);
  const [confirmBuild, setConfirmBuild] = useState(null);   // month index to rebuild
  const [reversing, setReversing] = useState(null);
  const [reverseBusy, setReverseBusy] = useState(false);
  const [open, setOpen] = useState(null);

  async function build(index) {
    const { year, month } = monthOf(taxYear, index);
    setConfirmBuild(null);
    setBuilding(index);
    setError("");
    try {
      await buildIndiaTdsLiability(year, month);
      ledgerState.reload();
    } catch (err) {
      setError(err.message || "Could not build this month.");
    } finally {
      setBuilding(null);
    }
  }

  async function reverse(reason) {
    setReverseBusy(true);
    try {
      await reverseIndiaTdsChallan(reversing.id, reason);
      setReversing(null);
      ledgerState.reload();
    } catch (err) {
      setError(err.message || "Could not reverse the challan.");
      setReversing(null);
    } finally {
      setReverseBusy(false);
    }
  }

  const byKey = Object.fromEntries((ledger?.months || []).map((m) => [m.periodKey, m]));
  const yearOptions = [...new Set([...years, taxYear])];

  return (
    <div className={`max-w-4xl ${cardClass}`} data-testid="india-tds-ledger">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h3 className={sectionTitleClass}>TDS deposit ledger</h3>
          <p className="mt-1 text-[12px] text-foreground-secondary">
            TDS deducted from finalized payroll, due by the 7th of the next month (March by 30 April), and the challans
            deposited. Build a month after its payroll is approved; building again only adds payslips finalized later.
          </p>
        </div>
        <div className="flex items-end gap-2">
          <Field label="Tax year">
            <select className={inputClass} value={taxYear} onChange={(e) => setTaxYear(e.target.value)}>
              {yearOptions.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
          </Field>
          <button type="button" onClick={ledgerState.reload} aria-label="Refresh the TDS ledger" title="Refresh"
            className="rounded-[12px] border border-border p-2.5 text-foreground-secondary hover:bg-surface-muted">
            <RefreshCw size={14} className={ledgerState.refreshing ? "animate-spin" : ""} aria-hidden="true" />
          </button>
        </div>
      </div>
      {error && <div className="mb-3"><Notice tone="error">{error}</Notice></div>}
      <LoadGate state={ledgerState} loadingText="Loading the TDS ledger…">
        {ledger?.totals && (
          <p className="mb-3 text-[12px] text-foreground-secondary">
            {taxYear}: deducted <b>{money(ledger.totals.tdsDeducted)}</b> · deposited <b>{money(ledger.totals.deposited)}</b> ·
            outstanding <b>{money(ledger.totals.outstanding)}</b>
          </p>
        )}
        <div className="overflow-x-auto rounded-[12px] border border-border-light">
          <table className="w-full text-[12px]">
            <thead className="bg-surface-muted">
              <tr>
                {["Month", "Due", "Deducted", "Deposited", "Outstanding", "Status"].map((h) => (
                  <th key={h} scope="col" className="px-3 py-2 text-left font-bold text-foreground-muted whitespace-nowrap">{h}</th>
                ))}
                <th scope="col" className="px-3 py-2"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-light">
              {MONTHS.map((label, index) => {
                const { year, month } = monthOf(taxYear, index);
                const key = `${year}-${String(month).padStart(2, "0")}`;
                const row = byKey[key];
                const [style, statusText] = STATUS[row?.status] || ["", row?.status];
                return (
                  <tr key={key} className="align-top">
                    <td className="px-3 py-2 font-medium text-foreground whitespace-nowrap">{label} {year}</td>
                    <td className="px-3 py-2 text-foreground-secondary whitespace-nowrap">{row ? formatDate(row.dueDate) : "—"}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{row ? money(row.tdsDeducted) : "—"}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{row ? money(row.deposited) : "—"}</td>
                    <td className="px-3 py-2 whitespace-nowrap">{row ? money(row.outstanding) : "—"}</td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {row ? <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${style}`}>{statusText}</span>
                        : <span className="text-foreground-muted">Not built yet</span>}
                      {row?.challans?.some((c) => c.late) && (
                        <span className="ml-1 rounded-full bg-error/10 px-2 py-0.5 text-[11px] font-semibold text-error">Late</span>
                      )}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap text-right">
                      <button type="button" onClick={() => (row ? setConfirmBuild(index) : build(index))} disabled={building !== null}
                        className="text-[12px] font-semibold text-primary hover:underline disabled:opacity-50">
                        {building === index ? "Building…" : row ? "Rebuild" : "Build"}
                      </button>
                      {row && (
                        <button type="button" onClick={() => setOpen(open === key ? null : key)} aria-expanded={open === key}
                          className="ml-3 text-[12px] font-semibold text-primary hover:underline">
                          Challans ({row.challans.filter((c) => c.status === "RECORDED" && !c.reversed).length})
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {open && byKey[open] && (
          <div className="mt-3 rounded-[12px] border border-border-light p-3" data-testid="india-tds-challans">
            <p className="text-[12px] font-bold text-foreground">Challans for {MONTHS[(Number(open.slice(5)) + 8) % 12]} {open.slice(0, 4)}</p>
            {byKey[open].challans.length === 0 && <p className="py-1 text-[12px] text-foreground-muted">No challans recorded.</p>}
            {byKey[open].challans.map((c) => (
              <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-border-light py-1.5 text-[12px]">
                <span className={c.status === "REVERSED" || c.reversed ? "text-foreground-muted line-through" : "text-foreground"}>
                  CIN {c.cin} · {formatDate(c.depositDate)} · {money(c.taxAmount)}{c.late ? " · late" : ""}
                  {c.status === "REVERSED" ? ` · reversed: ${c.reason}` : ""}
                </span>
                {c.status === "RECORDED" && !c.reversed && (
                  <button type="button" onClick={() => setReversing(c)} className="text-[12px] font-semibold text-error hover:underline">Reverse</button>
                )}
              </div>
            ))}
            <ChallanForm liability={byKey[open]} onSaved={ledgerState.reload} />
          </div>
        )}
      </LoadGate>
      {confirmBuild !== null && (
        <ConfirmDialog
          title={`Rebuild ${MONTHS[confirmBuild]} ${monthOf(taxYear, confirmBuild).year}?`}
          message="This adds TDS from any payslips finalized since the last build. Recorded challans are kept."
          confirmLabel="Rebuild"
          tone="neutral"
          onConfirm={() => build(confirmBuild)}
          onClose={() => setConfirmBuild(null)}
        />
      )}
      {reversing && (
        <ConfirmDialog
          title="Reverse this challan?"
          message={`CIN ${reversing.cin} · ${money(reversing.taxAmount)}. The challan stays on record as reversed.`}
          confirmLabel="Reverse challan"
          reason
          reasonLabel="Reason for the reversal"
          busy={reverseBusy}
          onConfirm={reverse}
          onClose={() => setReversing(null)}
        />
      )}
    </div>
  );
}
