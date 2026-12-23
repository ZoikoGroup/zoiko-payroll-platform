import { useState } from "react";
import { getApplicableReportTemplate, generateCaPd7a } from "../../../service/payrollService";
import { Field, Notice, PrimaryButton, cardClass, formatMoney, inputClass, sectionTitleClass } from "./reportsUi";

// Canada PD7A — Statement of Account for Current Source Deductions
// (ZP-TAX-CA-2026-001, forms/reports gap-closure). Period-based,
// employer-level, never tied to a single PayrollRun — a CRA remittance
// period is monthly/quarterly/threshold-based, same reasoning as
// INForm138Panel for why this is not a run-scoped form.
const THIS_YEAR = new Date().getFullYear();
const YEARS = [THIS_YEAR, THIS_YEAR - 1, THIS_YEAR - 2].map(String);

export default function CAPd7aPanel({ onGenerated }) {
  const [reportingYear, setReportingYear] = useState(String(THIS_YEAR));
  const [periodStart, setPeriodStart] = useState("");
  const [periodEnd, setPeriodEnd] = useState("");
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const rangeInvalid = Boolean(periodStart && periodEnd && periodEnd < periodStart);

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const { template } = await getApplicableReportTemplate({ reportingYear, reportType: "PD7A" });
      if (!template) {
        setStatus("error");
        setMessage(`The PD7A is not set up for ${reportingYear} yet. Ask your platform administrator to publish the PD7A template for this year.`);
        return;
      }
      const generated = await generateCaPd7a({ reportTemplateId: template.id, periodStart, periodEnd });
      setStatus("done");
      setMessage(`PD7A generated. Total remittance for this period: ${formatMoney(generated.renderedData?.totalRemittance ?? 0, "CAD")}.`);
      onGenerated?.(generated);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this statement.");
    }
  }

  return (
    <div className="max-w-xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}>PD7A — Statement of Account for Current Source Deductions</h3>
        <p className="mb-4 text-[12px] text-foreground-secondary">
          Adds up income tax withheld, CPP/CPP2 and EI (employee and employer) from every finalized Canada payslip
          whose pay period falls in the remittance dates you choose — across all payroll runs, not just one.
          Runs still in Draft or Review are not counted.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <Field label="Template year">
            <select className={inputClass} value={reportingYear} onChange={(e) => setReportingYear(e.target.value)}>
              {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
          </Field>
          <Field label="Period start">
            <input type="date" className={inputClass} value={periodStart} onChange={(e) => setPeriodStart(e.target.value)} />
          </Field>
          <Field label="Period end">
            <input type="date" className={inputClass} value={periodEnd} min={periodStart || undefined}
                   aria-invalid={rangeInvalid || undefined} onChange={(e) => setPeriodEnd(e.target.value)} />
          </Field>
        </div>
        {rangeInvalid && <p className="mt-2 text-[12px] text-error">The period end must be on or after the period start.</p>}
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={status === "generating"} busyLabel="Generating…" onClick={handleGenerate}
            disabled={!periodStart || !periodEnd || rangeInvalid}>
            Generate PD7A
          </PrimaryButton>
        </div>
        {message && <div className="mt-3"><Notice tone={status === "error" ? "error" : "success"}>{message}</Notice></div>}
      </div>
    </div>
  );
}
