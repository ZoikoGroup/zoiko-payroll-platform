import { useState } from "react";
import { getApplicableReportTemplate, generateUs941 } from "../../../service/payrollService";
import { Field, Notice, PrimaryButton, cardClass, formatMoney, inputClass, sectionTitleClass } from "./reportsUi";

// US Form 941 — Employer's Quarterly Federal Tax Return (Production-
// Readiness Plan Phase 5). A fixed IRS calendar quarter, employer-level,
// never tied to a single PayrollRun — same reasoning as CAPd7aPanel.
// The generated report lists its own disclosed simplifications (knownGaps).
const THIS_YEAR = new Date().getFullYear();
const YEARS = [THIS_YEAR, THIS_YEAR - 1, THIS_YEAR - 2];

export default function USForm941Panel({ onGenerated }) {
  const [year, setYear] = useState(THIS_YEAR);
  const [quarter, setQuarter] = useState(Math.floor(new Date().getMonth() / 3) + 1);
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const { template } = await getApplicableReportTemplate({ reportingYear: String(year), reportType: "941" });
      if (!template) {
        setStatus("error");
        setMessage(`Form 941 is not set up for ${year} yet. Ask your platform administrator to publish the Form 941 template for this year.`);
        return;
      }
      const generated = await generateUs941({ reportTemplateId: template.id, year: Number(year), quarter: Number(quarter) });
      setStatus("done");
      const totalTax = generated.renderedData?.employer?.line6_total_taxes_before_adjustments ?? 0;
      setMessage(`Form 941 generated. Total taxes before adjustments for Q${quarter} ${year}: ${formatMoney(totalTax, "USD")}.`);
      onGenerated?.(generated);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this return.");
    }
  }

  return (
    <div className="max-w-xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}>Form 941 — Employer&apos;s Quarterly Federal Tax Return</h3>
        <p className="mb-2 text-[12px] text-foreground-secondary">
          Adds up wages, federal income tax withheld, and employee + employer Social Security and Medicare tax from
          every finalized US payslip paid in the chosen calendar quarter. Runs still in Draft or Review are not counted.
        </p>
        <p className="mb-4 text-[12px] text-foreground-muted">
          Please check before filing: regular and Additional Medicare (lines 5c/5d) are shown combined, and deposits
          made and balance due are not filled in. The generated report lists every simplification.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Field label="Year">
            <select className={inputClass} value={year} onChange={(e) => setYear(Number(e.target.value))}>
              {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
          </Field>
          <Field label="Quarter">
            <select className={inputClass} value={quarter} onChange={(e) => setQuarter(Number(e.target.value))}>
              <option value={1}>Q1 (Jan–Mar)</option>
              <option value={2}>Q2 (Apr–Jun)</option>
              <option value={3}>Q3 (Jul–Sep)</option>
              <option value={4}>Q4 (Oct–Dec)</option>
            </select>
          </Field>
        </div>
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={status === "generating"} busyLabel="Generating…" onClick={handleGenerate}>Generate Form 941</PrimaryButton>
        </div>
        {message && <div className="mt-3"><Notice tone={status === "error" ? "error" : "success"}>{message}</Notice></div>}
      </div>
    </div>
  );
}
