import { useEffect, useState } from "react";
import Drawer from "../../../../components/Drawer";
import { getPayslipComparison, getRunStatusHistory } from "../../../../service/payrollService";
import { formatCurrency } from "../../../../utils/currency";
import { EmptyRow } from "../PayslipsUi";
import RunHistoryList from "./RunHistoryList";

// "View history" for one payslip: the same employee's previous payslip
// next to this one, line by line (stored figures only), and the approval
// history of the payroll run that issued it.
export default function PayslipHistoryDrawer({ payslip, currency, onClose }) {
  const [state, setState] = useState({ id: null, comparison: null, history: null, error: null });

  useEffect(() => {
    let cancelled = false;
    Promise.all([getPayslipComparison(payslip.id), payslip.runId ? getRunStatusHistory(payslip.runId) : Promise.resolve([])])
      .then(([comparison, history]) => { if (!cancelled) setState({ id: payslip.id, comparison, history, error: null }); })
      .catch((err) => { if (!cancelled) setState({ id: payslip.id, comparison: null, history: null, error: err.message || "Could not load the history." }); });
    return () => { cancelled = true; };
  }, [payslip.id, payslip.runId]);

  const loading = state.id !== payslip.id;
  const c = state.comparison;
  const money = (v) => formatCurrency(v || 0, currency);
  const diffCls = (v) => (v > 0 ? "text-success" : v < 0 ? "text-error" : "text-foreground-muted");

  return (
    <Drawer title={`History — ${payslip.employee}`} subtitle={`${payslip.period} · payslip ${payslip.payslipNumber || payslip.id}`}
      onClose={onClose} width="max-w-2xl">
      {loading ? <EmptyRow title="Loading…" /> : state.error ? <p className="text-[12px] text-error">{state.error}</p> : (
        <div className="space-y-6">
          <section>
            <p className="mb-2 text-[12px] font-bold text-foreground">Compared with the previous payslip</p>
            {!c?.previous ? (
              <p className="text-[12px] text-foreground-muted">This is the employee&apos;s first payslip — nothing to compare with.</p>
            ) : (
              <>
                <div className="mb-3 grid grid-cols-3 gap-2 text-[12px]">
                  {[["Gross", "gross"], ["Deductions", "totalDeductions"], ["Net pay", "netPay"]].map(([label, key]) => (
                    <div key={key} className="rounded-[10px] border border-border p-3">
                      <p className="text-[10px] font-bold uppercase tracking-wider text-foreground-muted">{label}</p>
                      <p className="font-bold text-foreground">{money(c.current[key])}</p>
                      <p className="text-[11px] text-foreground-muted">was {money(c.previous[key])}</p>
                      <p className={`text-[11px] font-semibold ${diffCls(c.difference[key])}`}>
                        {c.difference[key] > 0 ? "+" : ""}{money(c.difference[key])}
                      </p>
                    </div>
                  ))}
                </div>
                <p className="mb-2 text-[11px] text-foreground-muted">Previous: {c.previous.period} (paid {c.previous.payDate || "—"})</p>
                <table className="w-full text-[12px]">
                  <thead>
                    <tr className="border-b border-border text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
                      <th className="py-2">Line</th><th className="py-2 text-right">Previous</th>
                      <th className="py-2 text-right">This payslip</th><th className="py-2 text-right">Difference</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {c.lines.map((l) => (
                      <tr key={`${l.kind}-${l.code}`}>
                        <td className="py-1.5 text-foreground">
                          {l.label}<span className="ml-1 text-[10px] text-foreground-muted">{l.kind === "earning" ? "earning" : "deduction"}</span>
                        </td>
                        <td className="py-1.5 text-right text-foreground-muted">{money(l.previous)}</td>
                        <td className="py-1.5 text-right text-foreground">{money(l.current)}</td>
                        <td className={`py-1.5 text-right font-semibold ${diffCls(l.difference)}`}>
                          {l.difference > 0 ? "+" : ""}{money(l.difference)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </section>
          <section>
            <p className="mb-2 text-[12px] font-bold text-foreground">Approval history of the payroll run</p>
            <RunHistoryList events={state.history || []} />
          </section>
          <p className="text-[11px] text-foreground-muted">
            Distribution history and revisions of this payslip arrive in phases 4 and 6.
          </p>
        </div>
      )}
    </Drawer>
  );
}
