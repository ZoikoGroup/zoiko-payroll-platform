import { useEffect, useMemo, useState } from "react";
import {
  getApplicableReportTemplate, generateIndiaForm138,
  listIndiaForm138Filings, recordIndiaForm138Filing, reverseIndiaForm138Filing,
} from "../../../service/payrollService";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { Field, Notice, PrimaryButton, cardClass, formatDate, formatMoney, inputClass, sectionTitleClass } from "./reportsUi";

// India Form 138 — quarterly salary TDS statement (ZP-TAX-IN-2026-27-001
// §6.2/§6.3, successor to Form 24Q), gap-closure Phase E, 2026-09-10.
// Whole-quarter, employer-level, never tied to a single PayrollRun (a
// quarter spans ~3 monthly runs), so it is not a run-based form.

const QUARTERS = [
  { value: "Q1", label: "Q1 — April-June (due 31 Jul)" },
  { value: "Q2", label: "Q2 — July-September (due 31 Oct)" },
  { value: "Q3", label: "Q3 — October-December (due 31 Jan)" },
  { value: "Q4", label: "Q4 — January-March (due 31 May)" },
];

function currentIndiaTaxYear() {
  const now = new Date();
  const startYear = now.getMonth() + 1 >= 4 ? now.getFullYear() : now.getFullYear() - 1;
  return `${startYear}-${String(startYear + 1).slice(-2)}`;
}


// ── Filing record: the acknowledgement received for each quarter's statement.
// Optional — nothing else waits for it. Form 130 shows the original (REGULAR)
// statement's receipt number in its quarter table.
const EMPTY_FILING = { quarter: "Q1", statementType: "REGULAR", receiptNo: "", filingDate: "" };

function Form138FilingsSection({ taxYear, defaultQuarter }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState({ ...EMPTY_FILING, quarter: defaultQuarter });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [reversing, setReversing] = useState(null);   // the filing row being reversed

  useEffect(() => {
    let alive = true;
    listIndiaForm138Filings(taxYear)
      .then((d) => { if (alive) { setData(d); setError(""); } })
      .catch((err) => { if (alive) { setData(null); setError(err.message || "Could not load the filing record."); } });
    return () => { alive = false; };
  }, [taxYear]);

  async function handleRecord() {
    setSaving(true);
    setError("");
    try {
      setData(await recordIndiaForm138Filing({ taxYear, ...form }));
      setForm((p) => ({ ...EMPTY_FILING, quarter: p.quarter }));
    } catch (err) {
      setError(err.message || "Could not record this filing.");
    } finally {
      setSaving(false);
    }
  }

  async function handleReverse(reason) {
    setSaving(true);
    setError("");
    try {
      setData(await reverseIndiaForm138Filing(reversing.id, reason));
      setReversing(null);
    } catch (err) {
      setError(err.message || "Could not reverse this filing.");
      setReversing(null);
    } finally {
      setSaving(false);
    }
  }

  const rows = (data?.quarters || []).flatMap((q) => [q.regular, ...(q.corrections || [])].filter(Boolean));
  return (
    <div className={cardClass} data-testid="form138-filings">
      <h3 className={`mb-1 ${sectionTitleClass}`}>Filing record — {taxYear}</h3>
      <p className="mb-4 text-[12px] text-foreground-secondary">
        Optional. After filing a statement, record the receipt / token number from the acknowledgement. Form 130 shows
        the original statement&apos;s number for each quarter. A wrong entry is reversed, not edited.
      </p>
      {rows.length > 0 ? (
        <table className="mb-4 w-full text-[12px]">
          <thead>
            <tr className="text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
              <th scope="col" className="py-1.5">Quarter</th><th scope="col">Statement</th><th scope="col">Receipt no.</th>
              <th scope="col">Filed on</th><th scope="col"><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-light">
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="py-1.5 font-semibold text-foreground">{r.quarter}</td>
                <td className="text-foreground-secondary">{r.statementType === "REGULAR" ? "Original" : "Correction"}</td>
                <td className="font-mono text-foreground">{r.receiptNo}</td>
                <td className="text-foreground-secondary">{formatDate(r.filingDate)}</td>
                <td className="text-right">
                  <button type="button" onClick={() => setReversing(r)} className="text-[12px] font-semibold text-error hover:underline">
                    Reverse
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        data ? <p className="mb-4 text-[12px] text-foreground-muted">No filing recorded for {taxYear}.</p>
          : !error && <p className="mb-4 text-[12px] text-foreground-muted">Loading the filing record…</p>
      )}
      {reversing && (
        <ConfirmDialog
          title={`Reverse the ${reversing.quarter} filing?`}
          message={`Receipt ${reversing.receiptNo}. The entry stays on record as reversed.`}
          confirmLabel="Reverse filing"
          reason
          reasonLabel="Reason for the reversal"
          busy={saving}
          onConfirm={handleReverse}
          onClose={() => setReversing(null)}
        />
      )}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <Field label="Quarter">
          <select className={inputClass} value={form.quarter} onChange={(e) => setForm((p) => ({ ...p, quarter: e.target.value }))}>
            {QUARTERS.map((q) => <option key={q.value} value={q.value}>{q.label.split(" (")[0]}</option>)}
          </select>
        </Field>
        <Field label="Statement type">
          <select className={inputClass} value={form.statementType} onChange={(e) => setForm((p) => ({ ...p, statementType: e.target.value }))}>
            <option value="REGULAR">Original (regular)</option>
            <option value="CORRECTION">Correction</option>
          </select>
        </Field>
        <Field label="Receipt / token number">
          <input className={inputClass} value={form.receiptNo} placeholder="15-digit provisional receipt no."
                 onChange={(e) => setForm((p) => ({ ...p, receiptNo: e.target.value }))} />
        </Field>
        <Field label="Filing date">
          <input type="date" className={inputClass} value={form.filingDate} onChange={(e) => setForm((p) => ({ ...p, filingDate: e.target.value }))} />
        </Field>
      </div>
      <div className="mt-4 flex justify-end">
        <PrimaryButton busy={saving && !reversing} busyLabel="Saving…" onClick={handleRecord} disabled={!form.receiptNo.trim() || !form.filingDate}>
          Record filing
        </PrimaryButton>
      </div>
      {error && <div className="mt-3"><Notice tone="error">{error}</Notice></div>}
    </div>
  );
}

// years / filingCalendar come from the Super Admin report catalog (Reports
// page); without them the panel keeps its original free-text year and the
// standard quarter due dates.
// templates: the catalog's [{reportingYear, templateId}] — the Active template the
// Reports page already found for each year; onGenerated refreshes Report History.
export default function INForm138Panel({ years = [], templates = [], filingCalendar = [], onGenerated } = {}) {
  const [reportingYear, setReportingYear] = useState(() => {
    const current = currentIndiaTaxYear();
    return years.length && !years.includes(current) ? years[0] : current;
  });
  const [periodKey, setPeriodKey] = useState("Q1");
  // Quarter labels carry the real due date Super Admin published for the
  // chosen year when there is one.
  const quarters = useMemo(() => QUARTERS.map((q) => {
    const row = filingCalendar.find((c) => c.reportingYear === reportingYear && c.periodKey === q.value);
    return row?.dueDate ? { ...q, label: `${q.label.split(" (")[0]} (due ${formatDate(row.dueDate)})` } : q;
  }), [filingCalendar, reportingYear]);
  const due = filingCalendar.find((c) => c.reportingYear === reportingYear && c.periodKey === periodKey);
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const [result, setResult] = useState(null);

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    setResult(null);
    try {
      const fromCatalog = templates.find((t) => t.reportingYear === reportingYear && t.templateId);
      const template = fromCatalog
        ? { id: fromCatalog.templateId }
        : (await getApplicableReportTemplate({ reportingYear, reportType: "FORM_138", country: "IN" })).template;
      if (!template) {
        setStatus("error");
        setMessage(`Form 138 is not set up for ${reportingYear} yet. Ask your platform administrator to publish the Form 138 template for this year.`);
        return;
      }
      const generated = await generateIndiaForm138({ reportTemplateId: template.id, reportingYear, periodKey });
      setResult(generated);
      setStatus("done");
      setMessage(`Generated — report #${generated.id}. It is listed in Report History.`);
      onGenerated?.(generated);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this statement.");
    }
  }

  return (
    <div className="max-w-4xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}>Form 138 — Quarterly Salary TDS Statement</h3>
        <p className="mb-4 text-[12px] text-foreground-secondary">
          Lists every approved India payslip paid in the quarter, the challans recorded in the TDS ledger below, and a
          reconciliation. Q4 adds the annual salary annexure. This is a working report — file the statement through the
          Income Tax Department&apos;s utility.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Field label="Reporting year (India FY)">
            {years.length > 0 ? (
              <select className={inputClass} value={reportingYear} onChange={(e) => setReportingYear(e.target.value)}>
                {[...new Set([...years, reportingYear])].map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            ) : (
              <input className={inputClass} value={reportingYear} onChange={(e) => setReportingYear(e.target.value)} placeholder="2026-27" />
            )}
          </Field>
          <Field label="Quarter">
            <select className={inputClass} value={periodKey} onChange={(e) => setPeriodKey(e.target.value)}>
              {quarters.map((q) => <option key={q.value} value={q.value}>{q.label}</option>)}
            </select>
          </Field>
        </div>
        {due?.dueDate && (
          <p className="mt-3 text-[12px] text-foreground-secondary" data-testid="form138-due-date">
            Due date: <span className="font-semibold text-foreground">{formatDate(due.dueDate)}</span>
            {due.paymentDueDate ? ` · payment due ${formatDate(due.paymentDueDate)}` : ""}
          </p>
        )}
        <div className="mt-4 flex justify-end">
          <PrimaryButton busy={status === "generating"} busyLabel="Generating…" onClick={handleGenerate}>Generate Form 138</PrimaryButton>
        </div>
        {message && <div className="mt-3"><Notice tone={status === "error" ? "error" : "success"}>{message}</Notice></div>}
        {result?.renderedData?.reconciliation && (
          <div className="mt-3 grid grid-cols-1 sm:grid-cols-3 gap-2 text-[12px]" data-testid="form138-reconciliation">
            {[
              ["TDS deducted", result.renderedData.reconciliation.employerTotalTds],
              ["Deposited", result.renderedData.reconciliation.deposited],
              ["Not yet deposited", result.renderedData.reconciliation.outstanding],
            ].map(([label, value]) => (
              <div key={label} className="rounded-[10px] bg-surface-muted px-3 py-2">
                <p className="text-[10px] font-bold uppercase tracking-widest text-foreground-muted">{label}</p>
                <p className="font-semibold text-foreground">{formatMoney(value ?? 0, "INR")}</p>
              </div>
            ))}
          </div>
        )}
        {(result?.renderedData?.validation || []).map((v) => (
          <p key={`${v.code}-${v.message}`} className={`mt-2 rounded-[10px] px-3 py-2 text-[12px] ${v.level === "ERROR" ? "bg-error/10 text-error" : "bg-warning/10 text-foreground"}`}>
            {v.message}
          </p>
        ))}
      </div>
      {/^\d{4}-\d{2}$/.test(reportingYear) && <Form138FilingsSection taxYear={reportingYear} defaultQuarter={periodKey} />}
    </div>
  );
}
