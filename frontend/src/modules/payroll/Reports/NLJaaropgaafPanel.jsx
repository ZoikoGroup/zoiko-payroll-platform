import { useState } from "react";
import { generateNlAnnualStatement, issueNlAnnualStatement, listNlAnnualStatements } from "../../../service/payrollService";
import { Field, Messages, Table, btn, btnPrimary, card, input, useAction, useLoad } from "../../../components/jurisdiction/netherlands/nlShared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { EmployeeSelect, LoadingLine, formatDateTimeShort, formatMoney, statusLabel, useCountryEmployees } from "./reportsUi";

// Netherlands annual statements (jaaropgaaf, ZP-NL-ENG-001 §15). Figures come
// from the committed payroll ledger of the year; a statement is generated as
// a DRAFT, checked, then issued. An issued statement is never edited. Also
// shown in the NL Compliance Centre.
const money = (v) => (v == null ? "—" : formatMoney(v, "EUR"));

export default function NLJaaropgaafPanel() {
  const [taxYear, setTaxYear] = useState(new Date().getFullYear() - 1);
  const [yearDraft, setYearDraft] = useState(String(taxYear));
  const [rows, loadError, loading, reload] = useLoad(() => listNlAnnualStatements({ tax_year: taxYear }), [taxYear]);
  const employeeState = useCountryEmployees("NL");
  const [employeeId, setEmployeeId] = useState("");
  const [issuing, setIssuing] = useState(null);
  const { run, error, notice, busy } = useAction(reload);
  const names = Object.fromEntries((employeeState.data || []).map((e) => [e.id, e.name]));

  const commitYear = () => { if (/^\d{4}$/.test(yearDraft) && Number(yearDraft) !== taxYear) setTaxYear(Number(yearDraft)); };
  const generate = (e) => {
    e.preventDefault();
    commitYear();
    run(() => generateNlAnnualStatement({ employee_id: Number(employeeId), tax_year: Number(yearDraft) }),
      "Annual statement generated as a draft — check it, then issue it.");
  };
  const issue = async () => {
    await run(() => issueNlAnnualStatement(issuing.id), "Annual statement issued.");
    setIssuing(null);
  };

  return (
    <div className="flex flex-col gap-4">
      <Messages error={loadError || error} notice={notice} />
      <form onSubmit={generate} className={`${card} flex flex-wrap items-end gap-3`} aria-label="Generate an annual statement">
        <Field label="Tax year">
          <input type="number" className={input} value={yearDraft} onChange={(e) => setYearDraft(e.target.value)}
            onBlur={commitYear} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commitYear(); } }} />
        </Field>
        <div className="min-w-[240px]">
          <EmployeeSelect employees={employeeState.data} value={employeeId} onChange={setEmployeeId}
            label="Netherlands employee" loading={employeeState.loading} error={employeeState.error} />
        </div>
        <button type="submit" className={btnPrimary} disabled={busy || !employeeId}>Generate</button>
      </form>
      <div className={card}>
        {loading && !rows ? <LoadingLine>Loading annual statements…</LoadingLine> : (
          <Table
            rows={loadError ? [] : rows}
            empty={loadError ? "Annual statements could not be loaded." : `No annual statements for ${taxYear}.`}
            columns={[
              { key: "employee_id", label: "Employee", render: (r) => names[r.employee_id] || `#${r.employee_id}` },
              { key: "version", label: "Version" },
              { key: "status", label: "Status", render: (r) => statusLabel(r.status) },
              { key: "fiscal_wage", label: "Fiscal wage", render: (r) => money(r.fiscal_wage) },
              { key: "wage_tax_withheld", label: "Loonheffing withheld", render: (r) => money(r.wage_tax_withheld) },
              // Not derived yet: the engine applies the credit inside the official
              // table and reports no amount (needs the AK/AHK split, gate G1).
              { key: "applied_employment_credit", label: "Arbeidskorting applied", render: () => "Not shown yet" },
              { key: "zvw_contribution", label: "Zvw contribution", render: (r) => money(r.zvw_contribution) },
              { key: "delivered_at", label: "Delivered", render: (r) => (r.delivered_at ? formatDateTimeShort(r.delivered_at) : "—") },
              {
                key: "actions", label: "Actions", render: (r) => (r.status === "DRAFT" ? (
                  <button type="button" className={btn} disabled={busy} onClick={() => setIssuing(r)}>Issue</button>
                ) : null),
              },
            ]}
          />
        )}
      </div>
      {issuing && (
        <ConfirmDialog
          title="Issue this annual statement?"
          message={`${names[issuing.employee_id] || `Employee #${issuing.employee_id}`} · ${taxYear}. An issued statement can no longer be changed.`}
          confirmLabel="Issue statement"
          tone="neutral"
          busy={busy}
          onConfirm={issue}
          onClose={() => setIssuing(null)}
        />
      )}
    </div>
  );
}
