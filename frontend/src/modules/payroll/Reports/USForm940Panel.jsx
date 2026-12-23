import { useState } from "react";
import { getApplicableReportTemplate, generateUs940 } from "../../../service/payrollService";
import { Field, Notice, PrimaryButton, cardClass, formatMoney, inputClass, sectionTitleClass } from "./reportsUi";

// US Form 940 — Employer's Annual Federal Unemployment (FUTA) Tax Return
// (Production-Readiness Plan Phase 5). Calendar year, employer-level,
// never tied to a single PayrollRun — same reasoning as USForm941Panel.
// The generated report lists its own disclosed simplifications (knownGaps).
const THIS_YEAR = new Date().getFullYear();
const YEARS = [THIS_YEAR, THIS_YEAR - 1, THIS_YEAR - 2];

export default function USForm940Panel({ onGenerated }) {
  const [year, setYear] = useState(THIS_YEAR);
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const { template } = await getApplicableReportTemplate({ reportingYear: String(year), reportType: "940" });
      if (!template) {
        setStatus("error");
        setMessage(`Form 940 is not set up for ${year} yet. Ask your platform administrator to publish the Form 940 template for this year.`);
        return;
      }
      const generated = await generateUs940({ reportTemplateId: template.id, year: Number(year) });
      setStatus("done");
      const taxDue = generated.renderedData?.employer?.futa_tax_due ?? 0;
      setMessage(`Form 940 generated. FUTA tax due for ${year}: ${formatMoney(taxDue, "USD")}.`);
      onGenerated?.(generated);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this return.");
    }
  }

  return (
    <div className="max-w-xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}>Form 940 — Employer&apos;s Annual FUTA Tax Return</h3>
        <p className="mb-2 text-[12px] text-foreground-secondary">
          Adds up total payments and FUTA tax from every finalized US payslip paid in the calendar year, applying the
          $7,000 per employee per year wage base. Runs still in Draft or Review are not counted.
        </p>
        <p className="mb-4 text-[12px] text-foreground-muted">
          Please check before filing: payments exempt from FUTA and credit-reduction states are not included.
          The generated report lists every simplification.
        </p>
        <Field label="Year">
          <select className={inputClass} value={year} onChange={(e) => setYear(Number(e.target.value))}>
            {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        </Field>
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={status === "generating"} busyLabel="Generating…" onClick={handleGenerate}>Generate Form 940</PrimaryButton>
        </div>
        {message && <div className="mt-3"><Notice tone={status === "error" ? "error" : "success"}>{message}</Notice></div>}
      </div>
    </div>
  );
}
