import { useState } from "react";
import { calculateCaWsdrf } from "../../../service/payrollService";
import { Field, Notice, PrimaryButton, cardClass, formatMoney, inputClass, sectionTitleClass } from "./reportsUi";

// Quebec WSDRF (Workforce Skills Development and Recognition Fund,
// ZP-TAX-CA-2026-001 §13/§15, gap-closure Phase 7) — an ANNUAL
// reconciliation figure (1% of total Quebec payroll minus declared
// eligible training expenditure), not tied to any single payroll run,
// same reasoning as CAPd7aPanel/INForm138Panel for its own tab.
// Training expenditure comes from component QC_WSDRF_TRAINING_EXPENDITURE.
const cad = (n) => formatMoney(n ?? 0, "CAD");

export default function CAWsdrfPanel() {
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [result, setResult] = useState(null);
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const rangeInvalid = Boolean(periodStart && periodEnd && periodEnd < periodStart);

  async function handleCalculate() {
    setStatus("calculating");
    setMessage("");
    setResult(null);
    try {
      const data = await calculateCaWsdrf({ periodStart, periodEnd });
      setResult(data);
      setStatus("done");
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not calculate WSDRF.");
    }
  }

  return (
    <div className="max-w-xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}>WSDRF — Workforce Skills Development and Recognition Fund</h3>
        <p className="mb-4 text-[12px] text-foreground-secondary">
          1% of total Quebec payroll (finalized payslips only) for the period, minus the eligible training expenditure
          you declared in Compliance &gt; Canada &gt; Workers&apos; Compensation &amp; Employer Profiles. A yearly
          reconciliation figure, not a payslip deduction. Nothing is saved.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Field label="Period start"><input type="date" className={inputClass} value={periodStart} onChange={(e) => setPeriodStart(e.target.value)} /></Field>
          <Field label="Period end">
            <input type="date" className={inputClass} value={periodEnd} min={periodStart || undefined}
                   aria-invalid={rangeInvalid || undefined} onChange={(e) => setPeriodEnd(e.target.value)} />
          </Field>
        </div>
        {rangeInvalid && <p className="mt-2 text-[12px] text-error">The period end must be on or after the period start.</p>}
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={status === "calculating"} busyLabel="Calculating…" onClick={handleCalculate}
            disabled={!periodStart || !periodEnd || rangeInvalid}>
            Calculate WSDRF
          </PrimaryButton>
        </div>
        {message && <div className="mt-3"><Notice tone="error">{message}</Notice></div>}
        {result && (
          <dl className="mt-3 space-y-1 rounded-[12px] border border-border-light bg-surface p-3.5 text-[12px]">
            <div className="flex justify-between"><dt className="text-foreground-muted">Total Quebec payroll</dt><dd className="text-foreground">{cad(result.totalQuebecPayroll)}</dd></div>
            <div className="flex justify-between"><dt className="text-foreground-muted">Required investment ({Number(result.wsdrfRatePct)}%)</dt><dd className="text-foreground">{cad(result.requiredInvestment)}</dd></div>
            <div className="flex justify-between"><dt className="text-foreground-muted">Eligible training expenditure</dt><dd className="text-foreground">{cad(result.trainingExpenditure)}</dd></div>
            <div className="flex justify-between border-t border-border-light pt-1"><dt className="font-semibold text-foreground">Shortfall owed</dt><dd className="font-bold text-foreground">{cad(result.shortfall)}</dd></div>
          </dl>
        )}
      </div>
    </div>
  );
}
