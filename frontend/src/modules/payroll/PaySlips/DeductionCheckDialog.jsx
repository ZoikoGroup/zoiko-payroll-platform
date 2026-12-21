import { useState } from "react";
import Modal from "../../../components/Modal";
import { getPayslipDeductionCheck, getPayslipsDeductionCheckList } from "../../../service/payrollService";

// Read-only check (QA 2026-12-15): which components make up a payslip's Total Deductions, and is the gap the old payslip
// screen hid now explained by LOP / the employee LWF. This organization's payslips only; amounts and ids, no names.
const obj = (o) => (o && Object.keys(o).length ? Object.entries(o).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(", ") : "-");
const th = "px-2 py-1 text-left text-[11px] font-semibold uppercase tracking-wide text-foreground-muted";
const td = "px-2 py-1 text-xs text-foreground align-top";

export default function DeductionCheckDialog({ onClose }) {
  const [payslipId, setPayslipId] = useState("");
  const [one, setOne] = useState(null);
  const [list, setList] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (fn, set) => {
    setBusy(true); setError("");
    try { set(await fn()); } catch (e) { setError(e?.response?.data?.detail || e?.message || "The check could not run."); }
    finally { setBusy(false); }
  };

  return (
    <Modal title="Check payslip deductions (read-only)" onClose={onClose} maxWidth="max-w-3xl">
      <p className="mb-3 text-xs text-foreground-muted">
        Total Deductions = the LOP (unpaid-leave) deduction + every statutory component. This shows whether every part now has a row on the payslip.
      </p>
      {error && <p className="mb-2 text-xs text-danger" role="alert">{error}</p>}
      <div className="mb-3 flex items-end gap-2">
        <label className="text-sm text-foreground">Payslip ID
          <input value={payslipId} onChange={(e) => setPayslipId(e.target.value.replace(/\D/g, ""))} inputMode="numeric" placeholder="e.g. 1060"
                 className="ml-2 w-28 rounded-lg border border-border bg-surface px-2 py-1 text-sm text-foreground" />
        </label>
        <button type="button" disabled={busy || !payslipId} onClick={() => run(() => getPayslipDeductionCheck(payslipId), setOne)}
                className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Check</button>
        <button type="button" disabled={busy} onClick={() => run(getPayslipsDeductionCheckList, setList)}
                className="rounded-lg border border-border px-3 py-1.5 text-xs font-semibold text-foreground-secondary disabled:opacity-50">List payslips with LOP / LWF</button>
      </div>

      {one && (
        <div className="mb-4 space-y-2">
          <p className={one.fullyExplainedNow ? "text-sm font-semibold text-success" : "text-sm font-semibold text-warning"}>
            {one.fullyExplainedNow ? "Fully explained: every part of Total Deductions has a row now." : `Still unexplained: ${one.stillUnexplained}`}
          </p>
          <table className="w-full border-collapse rounded-lg border border-border">
            <tbody className="divide-y divide-border-light">
              {[
                ["Payslip / run", `${one.payslipId} / ${one.payrollRunId}`], ["Country / status", `${one.country || "-"} / ${one.status}`],
                ["Gross pay", one.grossPay], ["Total deductions", one.totalDeductions], ["Net pay", one.netPay],
                ["Components the old screen listed", obj(one.componentsListedBeforeFix)], ["Hidden before the fix", one.hiddenBeforeFix],
                ["Added by the fix (LOP / LWF)", obj(one.componentsAddedByFix)], ["Unpaid leave days", one.unpaidLeaveDays ?? "-"],
                ["Still unexplained", one.stillUnexplained],
              ].map(([k, v]) => <tr key={k}><td className={`${td} w-2/5 font-semibold`}>{k}</td><td className={td}>{v}</td></tr>)}
            </tbody>
          </table>
          <p className="text-xs text-foreground-muted">{one.note}</p>
        </div>
      )}

      {list && (
        <div>
          <p className="mb-2 text-sm text-foreground">{list.totalAffected} payslip(s) carry a LOP deduction or an employee LWF; showing the latest {list.shown}.</p>
          <div className="max-h-72 overflow-auto rounded-lg border border-border">
            <table className="w-full border-collapse">
              <thead className="sticky top-0 bg-surface-muted"><tr>{["Payslip", "Country", "Total ded.", "LOP / LWF", "Unexplained"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
              <tbody className="divide-y divide-border-light">
                {list.payslips.map((x) => (
                  <tr key={x.payslipId}><td className={td}>{x.payslipId}</td><td className={td}>{x.country || "-"}</td><td className={td}>{x.totalDeductions}</td>
                    <td className={td}>{obj(x.componentsAddedByFix)}</td><td className={td}>{x.stillUnexplained}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Modal>
  );
}
