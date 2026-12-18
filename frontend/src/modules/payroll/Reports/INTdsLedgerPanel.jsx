import { useCallback, useEffect, useState } from "react";
import { Loader2, RefreshCw } from "lucide-react";
import {
  buildIndiaTdsLiability, getIndiaTdsLedger, recordIndiaTdsChallan, reverseIndiaTdsChallan,
} from "../../../service/payrollService";

// India salary TDS deposit ledger (Income-tax Rules 2026, rule 218): per month,
// the TDS deducted from finalized payslips, the due date (7th of the next month;
// March by 30 April), the challans deposited and what is still outstanding.
// Every figure comes from the backend; a challan is recorded or reversed, never edited.
const inputClass =
  "w-full rounded-[10px] border border-border bg-background px-3 py-2 text-[12px] text-foreground focus:outline-none focus:border-primary";

const MONTHS = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar"];

function money(value) {
  return `₹${Number(value ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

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

const STATUS_STYLE = {
  PAID: "bg-success/10 text-success", PART_PAID: "bg-warning/10 text-foreground", ACCRUED: "bg-error/10 text-error",
  OVERPAID: "bg-warning/10 text-foreground", NIL: "bg-surface-muted text-foreground-muted",
};

function ChallanForm({ liability, onSaved }) {
  const [form, setForm] = useState({ bsrCode: "", challanSerial: "", depositDate: "", taxAmount: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  async function save() {
    setBusy(true);
    setError("");
    try {
      await recordIndiaTdsChallan(liability.id, form);
      setForm({ bsrCode: "", challanSerial: "", depositDate: "", taxAmount: "" });
      onSaved();
    } catch (err) {
      setError(err.message || "Could not record the challan.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-2 grid grid-cols-2 sm:grid-cols-5 gap-2 items-end">
      <input className={inputClass} placeholder="BSR code (7 digits)" value={form.bsrCode} onChange={set("bsrCode")} maxLength={7} />
      <input className={inputClass} placeholder="Challan serial (5 digits)" value={form.challanSerial} onChange={set("challanSerial")} maxLength={5} />
      <input className={inputClass} type="date" value={form.depositDate} onChange={set("depositDate")} />
      <input className={inputClass} type="number" min="0" step="0.01" placeholder="Amount" value={form.taxAmount} onChange={set("taxAmount")} />
      <button
        onClick={save} disabled={busy || !form.bsrCode || !form.challanSerial || !form.depositDate || !form.taxAmount}
        className="rounded-lg bg-primary px-3 py-2 text-[12px] font-semibold text-white hover:bg-primary-hover disabled:opacity-50"
      >
        {busy ? "Saving…" : "Record challan"}
      </button>
      {error && <p className="col-span-full text-[12px] text-error">{error}</p>}
    </div>
  );
}

export default function INTdsLedgerPanel({ years = [] } = {}) {
  const [taxYear, setTaxYear] = useState(() => {
    const current = currentIndiaTaxYear();
    return years.length && !years.includes(current) ? years[0] : current;
  });
  const [ledger, setLedger] = useState(null);
  const [error, setError] = useState("");
  const [building, setBuilding] = useState(null);
  const [open, setOpen] = useState(null);

  const load = useCallback(async () => {
    setError("");
    try {
      setLedger(await getIndiaTdsLedger(taxYear));
    } catch (err) {
      setError(err.message || "Could not load the TDS ledger.");
      setLedger(null);
    }
  }, [taxYear]);

  useEffect(() => { load(); }, [load]);

  async function build(index) {
    const { year, month } = monthOf(taxYear, index);
    setBuilding(index);
    setError("");
    try {
      await buildIndiaTdsLiability(year, month);
      await load();
    } catch (err) {
      setError(err.message || "Could not build this month.");
    } finally {
      setBuilding(null);
    }
  }

  async function reverse(challan) {
    const reason = window.prompt("Reason for reversing this challan?");
    if (!reason) return;
    try {
      await reverseIndiaTdsChallan(challan.id, reason);
      await load();
    } catch (err) {
      setError(err.message || "Could not reverse the challan.");
    }
  }

  const byKey = Object.fromEntries((ledger?.months || []).map((m) => [m.periodKey, m]));
  const yearOptions = [...new Set([...years, taxYear])];

  return (
    <div className="max-w-3xl rounded-[14px] border border-border bg-surface p-5" data-testid="india-tds-ledger">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-[15px] font-bold text-foreground">TDS deposit ledger</h3>
          <p className="text-[12px] text-foreground-secondary">
            TDS deducted from finalized payroll, due by the 7th of the next month (March by 30 April), and the challans
            deposited. Build a month after its payroll is approved; building again only adds payslips finalized later.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select className={inputClass} value={taxYear} onChange={(e) => setTaxYear(e.target.value)}>
            {yearOptions.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
          <button onClick={load} title="Refresh" className="rounded-lg border border-border p-2 text-foreground-secondary hover:bg-surface-muted">
            <RefreshCw size={14} />
          </button>
        </div>
      </div>
      {error && <p className="mb-3 rounded-[10px] bg-error/10 px-3 py-2 text-[12px] text-error">{error}</p>}
      {ledger?.totals && (
        <p className="mb-3 text-[12px] text-foreground-secondary">
          Year: deducted <b>{money(ledger.totals.tdsDeducted)}</b> · deposited <b>{money(ledger.totals.deposited)}</b> ·
          outstanding <b>{money(ledger.totals.outstanding)}</b>
        </p>
      )}
      <div className="overflow-x-auto rounded-[12px] border border-border-light">
        <table className="w-full text-[12px]">
          <thead className="bg-surface-muted">
            <tr>
              {["Month", "Due", "Deducted", "Deposited", "Outstanding", "Status", ""].map((h) => (
                <th key={h} className="px-3 py-2 text-left font-bold text-foreground-muted whitespace-nowrap">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border-light">
            {MONTHS.map((label, index) => {
              const { year, month } = monthOf(taxYear, index);
              const key = `${year}-${String(month).padStart(2, "0")}`;
              const row = byKey[key];
              return (
                <tr key={key} className="align-top">
                  <td className="px-3 py-2 font-medium text-foreground">{label} {year}</td>
                  <td className="px-3 py-2 text-foreground-secondary">{row?.dueDate || "—"}</td>
                  <td className="px-3 py-2">{row ? money(row.tdsDeducted) : "—"}</td>
                  <td className="px-3 py-2">{row ? money(row.deposited) : "—"}</td>
                  <td className="px-3 py-2">{row ? money(row.outstanding) : "—"}</td>
                  <td className="px-3 py-2">
                    {row ? (
                      <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${STATUS_STYLE[row.status] || ""}`}>
                        {row.status.replace("_", " ")}
                      </span>
                    ) : <span className="text-foreground-muted">Not built</span>}
                    {row?.challans?.some((c) => c.late) && (
                      <span className="ml-1 rounded-full bg-error/10 px-2 py-0.5 text-[11px] font-semibold text-error">Late</span>
                    )}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap text-right">
                    <button onClick={() => build(index)} disabled={building !== null}
                            className="text-[12px] font-semibold text-primary hover:underline disabled:opacity-50">
                      {building === index ? <Loader2 size={12} className="inline animate-spin" /> : row ? "Rebuild" : "Build"}
                    </button>
                    {row && (
                      <button onClick={() => setOpen(open === key ? null : key)} className="ml-3 text-[12px] font-semibold text-primary hover:underline">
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
          <p className="text-[12px] font-bold text-foreground">Challans for {open}</p>
          {byKey[open].challans.length === 0 && <p className="text-[12px] text-foreground-muted">No challans recorded.</p>}
          {byKey[open].challans.map((c) => (
            <div key={c.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-border-light py-1.5 text-[12px]">
              <span className={c.status === "REVERSED" || c.reversed ? "text-foreground-muted line-through" : "text-foreground"}>
                CIN {c.cin} · {c.depositDate} · {money(c.taxAmount)}{c.late ? " · late" : ""}
                {c.status === "REVERSED" ? ` · reversal: ${c.reason}` : ""}
              </span>
              {c.status === "RECORDED" && !c.reversed && (
                <button onClick={() => reverse(c)} className="text-[12px] font-semibold text-error hover:underline">Reverse</button>
              )}
            </div>
          ))}
          <ChallanForm liability={byKey[open]} onSaved={load} />
        </div>
      )}
    </div>
  );
}
