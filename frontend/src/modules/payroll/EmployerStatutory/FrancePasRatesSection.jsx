import { useState } from "react";
import { Check, Plus, Upload, X } from "lucide-react";
import { decideFrancePasRate, enterFrancePasRate, importFrancePasRates, listFrancePasRates } from "./employerStatutoryApi";
import { getEmployees } from "../../../service/payrollService";
import { getStoredUser } from "../../../service/api";
import { useAction, useLoad } from "./hooks";
import {
  btnDanger, btnPrimary, btnSecondary, cardCls, DataTable, EmptyState, ErrorState, Field, FormActions, inputCls,
  LoadingState, Messages, SectionHeader, StatusBadge,
} from "./ui";
import { opt } from "./format";

// France PAS (prelevement a la source) rates. The source document is the DGFiP rate return / CRM message. A rate entered here waits
// for a DIFFERENT user to approve it and is used by no payroll until then; every entry and decision is audited (server side).
const BLANK = { employeeId: "", rateType: "PERSONALIZED", ratePct: "", dgfipRateId: "", crmReference: "", receivedDate: "", effectiveFrom: "", effectiveTo: "", correctionOfId: "" };
const IMPORT_HEADER = "employeeCode,rateType,ratePct,dgfipRateId,crmReference,receivedDate,effectiveFrom,effectiveTo";

const loadAll = () => Promise.all([listFrancePasRates(), getEmployees({}, { throwOnError: true })]).then(([rates, emps]) => ({
  rates: Array.isArray(rates) ? rates : [],
  employees: (emps?.items || emps || []).filter((e) => (e.countryCode || e.country_code) === "FR"),
}));

// CSV import: every problem names its row and column. Rows that parse are sent; the server validates each again on its own.
function parsePasCsv(text, employees) {
  const lines = String(text || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return { rows: [], errors: ["The file is empty."] };
  const head = lines[0].split(",").map((h) => h.trim());
  const errors = [];
  IMPORT_HEADER.split(",").slice(0, 7).forEach((h) => {
    if (!head.includes(h)) errors.push(`Column "${h}" is missing from the header row.`);
  });
  if (errors.length) return { rows: [], errors };
  const rows = lines.slice(1).map((line, i) => {
    const cells = line.split(",").map((c) => c.trim());
    const rec = Object.fromEntries(head.map((h, k) => [h, cells[k] || ""]));
    const emp = employees.find((e) => e.employeeCode === rec.employeeCode);
    if (!emp) {
      errors.push(`Row ${i + 2}, column employeeCode: no France employee "${rec.employeeCode}".`);
      return null;
    }
    return {
      employeeId: emp.id, rateType: rec.rateType.toUpperCase(), ratePct: rec.ratePct || null, dgfipRateId: opt(rec.dgfipRateId),
      crmReference: opt(rec.crmReference), receivedDate: opt(rec.receivedDate), effectiveFrom: rec.effectiveFrom, effectiveTo: opt(rec.effectiveTo),
    };
  }).filter(Boolean);
  return { rows, errors };
}

function EntryForm({ employees, rates, onCancel, onSaved }) {
  const [form, setForm] = useState(BLANK);
  const { run, busy, error, setError } = useAction();
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const personalized = form.rateType === "PERSONALIZED";
  const priors = rates.filter((r) => String(r.employeeId) === String(form.employeeId) && ["ACTIVE", "PENDING", "STALE"].includes(r.status));

  async function submit(e) {
    e.preventDefault();
    if (!form.employeeId) return setError("Choose the employee this rate is for.");
    if (personalized) {
      const pct = Number(form.ratePct);
      if (form.ratePct === "" || Number.isNaN(pct) || pct < 0 || pct > 100) {
        return setError("The PAS rate is a percentage between 0 and 100, exactly as on the DGFiP rate return.");
      }
      if (!form.dgfipRateId.trim() || !form.crmReference.trim() || !form.receivedDate) {
        return setError("A personalised rate needs the DGFiP rate identifier, the CRM reference and the date you received it.");
      }
    }
    const payload = {
      employeeId: Number(form.employeeId), rateType: form.rateType, ratePct: personalized ? form.ratePct : null,
      dgfipRateId: personalized ? form.dgfipRateId.trim() : null, crmReference: personalized ? form.crmReference.trim() : null,
      receivedDate: personalized ? form.receivedDate : null, effectiveFrom: form.effectiveFrom, effectiveTo: opt(form.effectiveTo),
      correctionOfId: form.correctionOfId ? Number(form.correctionOfId) : null,
    };
    const res = await run(() => enterFrancePasRate(payload));
    if (res.ok) onSaved("PAS rate entered. It is used only after a different user approves it.");
  }

  return (
    <form onSubmit={submit} className="mb-4 grid grid-cols-1 gap-3 rounded-[14px] border border-border p-4 md:grid-cols-3" aria-label="PAS rate">
      <Messages error={error} />
      <Field id="pas-emp" label="Employee" required>
        <select id="pas-emp" className={inputCls} value={form.employeeId} onChange={set("employeeId")} required>
          <option value="">Choose…</option>
          {employees.map((e) => <option key={e.id} value={e.id}>{e.name} ({e.employeeCode})</option>)}
        </select>
      </Field>
      <Field id="pas-type" label="Rate type" required>
        <select id="pas-type" className={inputCls} value={form.rateType} onChange={set("rateType")}>
          <option value="PERSONALIZED">Personalised (DGFiP rate return / CRM)</option>
          <option value="NEUTRAL">Neutral grid (no personalised rate)</option>
        </select>
      </Field>
      <Field id="pas-from" label="Applies from" required>
        <input id="pas-from" type="date" className={inputCls} value={form.effectiveFrom} onChange={set("effectiveFrom")} required />
      </Field>
      {personalized && (
        <>
          <Field id="pas-pct" label="PAS rate (%)" required hint="Percentage as written on the DGFiP return, e.g. 7.5">
            <input id="pas-pct" className={inputCls} inputMode="decimal" value={form.ratePct} onChange={set("ratePct")} />
          </Field>
          <Field id="pas-dgfip" label="DGFiP rate identifier" required>
            <input id="pas-dgfip" className={inputCls} value={form.dgfipRateId} onChange={set("dgfipRateId")} />
          </Field>
          <Field id="pas-crm" label="CRM reference" required>
            <input id="pas-crm" className={inputCls} value={form.crmReference} onChange={set("crmReference")} />
          </Field>
          <Field id="pas-recv" label="Date received" required hint="The rate must start within 60 days of this date">
            <input id="pas-recv" type="date" className={inputCls} value={form.receivedDate} onChange={set("receivedDate")} />
          </Field>
        </>
      )}
      <Field id="pas-to" label="Applies until (optional)">
        <input id="pas-to" type="date" className={inputCls} value={form.effectiveTo} onChange={set("effectiveTo")} />
      </Field>
      {priors.length > 0 && (
        <Field id="pas-corr" label="Corrects an earlier rate (optional)" hint="Use this when the earlier entry was wrong; it is replaced only after approval">
          <select id="pas-corr" className={inputCls} value={form.correctionOfId} onChange={set("correctionOfId")}>
            <option value="">No, this is a new rate</option>
            {priors.map((r) => <option key={r.id} value={r.id}>{r.ratePct ?? "neutral"}% from {r.effectiveFrom}</option>)}
          </select>
        </Field>
      )}
      <FormActions busy={busy} submitLabel="Submit for approval" onCancel={onCancel} />
    </form>
  );
}

export default function FrancePasRatesSection({ readOnly }) {
  const { data, error, initialLoading, reload } = useLoad(loadAll);
  const [adding, setAdding] = useState(false);
  const [notice, setNotice] = useState(null);
  const [importReport, setImportReport] = useState(null);
  const act = useAction();
  const me = getStoredUser()?.id;

  if (initialLoading) return <LoadingState text="Loading PAS rates…" />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  const rates = data?.rates || [];
  const employees = data?.employees || [];
  const nameOf = (id) => employees.find((e) => e.id === id)?.name || `Employee ${id}`;

  async function decide(rate, decision) {
    let reason = null;
    if (decision === "reject") {
      reason = window.prompt("Why is this PAS rate rejected?");
      if (!reason) return;
    }
    const res = await act.run(() => decideFrancePasRate(rate.id, decision, reason));
    if (res.ok) {
      setNotice(decision === "approve" ? "PAS rate approved." : "PAS rate rejected.");
      reload();
    }
  }

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const parsed = parsePasCsv(await file.text(), employees);
    if (parsed.errors.length && !parsed.rows.length) {
      setImportReport({ accepted: 0, refused: parsed.errors });
      return;
    }
    const res = await act.run(() => importFrancePasRates(parsed.rows));
    if (res.ok) {
      setImportReport({ accepted: res.data.accepted.length, refused: [...parsed.errors, ...res.data.refused.map((r) => `Row ${r.row}: ${r.reason}`)] });
      reload();
    }
  }

  return (
    <div className="space-y-4">
      <Messages notice={notice} error={act.error} />
      <div className={cardCls}>
        <SectionHeader title="PAS rates (prélèvement à la source)"
          description="Enter the rate from each employee's DGFiP rate return (CRM). A different person must approve it before payroll uses it. Entries and approvals are recorded in the audit trail.">
          {!readOnly && !adding && (
            <div className="flex flex-wrap gap-2">
              <button type="button" className={btnPrimary} onClick={() => { setAdding(true); setNotice(null); }}>
                <Plus size={13} aria-hidden="true" /> Enter a PAS rate
              </button>
              <label className={`${btnSecondary} cursor-pointer`}>
                <Upload size={13} aria-hidden="true" /> Import CSV
                <input type="file" accept=".csv,text/csv" className="sr-only" onChange={onFile} aria-label="Import PAS rates CSV" />
              </label>
            </div>
          )}
        </SectionHeader>
        {!readOnly && <p className="mb-3 text-[11px] text-foreground-muted">CSV header: {IMPORT_HEADER}</p>}
        {importReport && (
          <div className="mb-3 rounded-[12px] border border-border p-3 text-[12px]" role="status">
            <p className="font-semibold">{importReport.accepted} row(s) entered and waiting for approval.</p>
            {importReport.refused.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-error">{importReport.refused.map((r) => <li key={r}>{r}</li>)}</ul>
            )}
          </div>
        )}
        {adding && (
          <EntryForm employees={employees} rates={rates} onCancel={() => setAdding(false)}
            onSaved={(m) => { setAdding(false); setNotice(m); reload(); }} />
        )}
        {rates.length === 0 ? (
          <EmptyState title="No PAS rates yet" text="France payroll for an employee is blocked until a rate (personalised or neutral) covers the pay date." />
        ) : (
          <DataTable label="France PAS rates" rows={rates} columns={[
            { key: "employeeId", label: "Employee", render: (r) => nameOf(r.employeeId) },
            { key: "rateType", label: "Type" },
            { key: "ratePct", label: "Rate", render: (r) => (r.ratePct == null ? "Neutral grid" : `${r.ratePct}%`) },
            { key: "crmReference", label: "CRM reference", render: (r) => r.crmReference || "—" },
            { key: "effectiveFrom", label: "From" },
            { key: "effectiveTo", label: "Until", render: (r) => r.effectiveTo || "—" },
            { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
            {
              key: "actions", label: "",
              render: (r) => {
                if (r.status !== "AWAITING_APPROVAL" || readOnly) return null;
                if (r.createdById === me) return <span className="text-[11px] text-foreground-muted">A different user must approve</span>;
                return (
                  <span className="flex gap-2">
                    <button type="button" className={btnSecondary} disabled={act.busy} onClick={() => decide(r, "approve")}>
                      <Check size={12} aria-hidden="true" /> Approve
                    </button>
                    <button type="button" className={btnDanger} disabled={act.busy} onClick={() => decide(r, "reject")}>
                      <X size={12} aria-hidden="true" /> Reject
                    </button>
                  </span>
                );
              },
            },
          ]} />
        )}
      </div>
    </div>
  );
}
