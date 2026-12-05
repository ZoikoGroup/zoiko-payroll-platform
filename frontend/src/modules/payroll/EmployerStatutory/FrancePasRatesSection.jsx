import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import * as XLSX from "xlsx";
import { Check, Download, Plus, Upload, X } from "lucide-react";
import { decideFrancePasRate, enterFrancePasRate, importFrancePasRates, listFrancePasRates } from "./employerStatutoryApi";
import { getEmployees } from "../../../service/payrollService";
import { getStoredUser } from "../../../service/api";
import { useAction, useLoad } from "./hooks";
import {
  btnDanger, btnPrimary, btnSecondary, cardCls, DataTable, EmptyState, ErrorState, Field, FormActions, inputCls,
  LoadingState, Messages, SectionHeader, StatusBadge,
} from "./ui";
import { opt } from "./format";
import { csvToAoa, parsePasAoa, pasTemplateAoa } from "./pasImport";

// France PAS (prelevement a la source) rates. The source document is the DGFiP rate return / CRM message. A rate entered here waits
// for a DIFFERENT user to approve it and is used by no payroll until then; every entry and decision is audited (server side).
const BLANK = { employeeId: "", rateType: "PERSONALIZED", ratePct: "", dgfipRateId: "", crmReference: "", receivedDate: "", effectiveFrom: "", effectiveTo: "", correctionOfId: "" };

const loadAll = () => Promise.all([listFrancePasRates(), getEmployees({}, { throwOnError: true })]).then(([rates, emps]) => ({
  rates: Array.isArray(rates) ? rates : [],
  employees: (emps?.items || emps || []).filter((e) => (e.countryCode || e.country_code) === "FR"),
}));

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
  // The import panel (template + upload + validation preview) opens from the readiness card (?import=1) or its button.
  const [params] = useSearchParams();
  const [importOpen, setImportOpen] = useState(params.get("import") === "1");
  const [preview, setPreview] = useState(null);       // { rows, parseErrors, server: { accepted, refused } | null }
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

  function downloadTemplate(kind) {
    const aoa = pasTemplateAoa(employees);
    if (kind === "csv") {
      const csv = aoa.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
      const url = URL.createObjectURL(new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url; a.download = "france_pas_rates_template.csv"; a.click();
      URL.revokeObjectURL(url);
    } else {
      const ws = XLSX.utils.aoa_to_sheet(aoa);
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, ws, "PAS rates");
      XLSX.writeFile(wb, "france_pas_rates_template.xlsx");
    }
  }

  // Read the file, parse it (every problem names its row and column), then VALIDATE it on the server (nothing is stored) and show the result.
  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setImportReport(null);
    let aoa;
    try {
      if (/\.csv$/i.test(file.name)) aoa = csvToAoa(await file.text());
      else {
        const wb = XLSX.read(new Uint8Array(await file.arrayBuffer()), { type: "array", cellDates: true });
        aoa = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]], { header: 1, defval: "", raw: true });
      }
    } catch {
      setPreview({ rows: [], parseErrors: ["Could not read this file. Use the template (CSV or Excel)."], server: null });
      return;
    }
    const parsed = parsePasAoa(aoa, employees);
    if (!parsed.rows.length) { setPreview({ rows: [], parseErrors: parsed.errors, server: null }); return; }
    const res = await act.run(() => importFrancePasRates(parsed.rows.map((r) => r.payload), true));
    setPreview({ rows: parsed.rows, parseErrors: parsed.errors, server: res.ok ? res.data : null });
  }

  // Submit the rows the server accepted in the dry run. They are stored AWAITING APPROVAL; a different user approves them below.
  async function submitPreview() {
    const refusedRows = new Set((preview.server?.refused || []).map((r) => r.row));
    const toSend = preview.rows.filter((_, idx) => !refusedRows.has(idx + 1));
    const res = await act.run(() => importFrancePasRates(toSend.map((r) => r.payload), false));
    if (res.ok) {
      setImportReport({ accepted: res.data.accepted.length, refused: res.data.refused.map((r) => `Row ${r.row}: ${r.reason}`) });
      setPreview(null);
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
              <button type="button" className={btnSecondary} onClick={() => setImportOpen((v) => !v)} aria-expanded={importOpen}>
                <Upload size={13} aria-hidden="true" /> Import PAS rates
              </button>
            </div>
          )}
        </SectionHeader>
        {!readOnly && importOpen && (
          <div className="mb-3 space-y-2 rounded-[12px] border border-border p-3" data-testid="pas-import-panel">
            <p className="text-[12px] text-foreground">
              1. Download the template (one row per France employee), 2. fill in each employee&apos;s rate from the DGFiP rate return: rate %, start date,
              DGFiP reference, CRM reference and the date you received it, 3. upload it. You see a check of every row before anything is stored, and a
              different user must approve the rates before payroll uses them.
            </p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={btnSecondary} onClick={() => downloadTemplate("xlsx")}><Download size={13} aria-hidden="true" /> Template (Excel)</button>
              <button type="button" className={btnSecondary} onClick={() => downloadTemplate("csv")}><Download size={13} aria-hidden="true" /> Template (CSV)</button>
              <label className={`${btnPrimary} cursor-pointer`}>
                <Upload size={13} aria-hidden="true" /> Upload filled template
                <input type="file" accept=".csv,.xlsx,.xls,text/csv" className="sr-only" onChange={onFile} aria-label="Upload PAS rates file" />
              </label>
            </div>
          </div>
        )}
        {preview && (
          <div className="mb-3 rounded-[12px] border border-border p-3 text-[12px]" role="status" data-testid="pas-import-preview">
            <p className="font-semibold">Check before saving</p>
            {preview.parseErrors.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-error">{preview.parseErrors.map((m) => <li key={m}>{m}</li>)}</ul>
            )}
            {preview.server && (
              <>
                <p className="mt-1" data-testid="pas-import-counts">
                  {preview.server.accepted.length} row(s) are valid and ready to submit for approval
                  {preview.server.refused.length ? `, ${preview.server.refused.length} refused by the server:` : "."}
                </p>
                {preview.server.refused.length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-error">{preview.server.refused.map((r) => <li key={r.row}>Row {r.row}: {r.reason}</li>)}</ul>
                )}
              </>
            )}
            <div className="mt-2 flex gap-2">
              <button type="button" className={btnPrimary} disabled={act.busy || !preview.server || preview.server.accepted.length === 0} onClick={submitPreview}>
                Submit {preview.server?.accepted.length || 0} for approval
              </button>
              <button type="button" className={btnSecondary} onClick={() => setPreview(null)}>Cancel</button>
            </div>
          </div>
        )}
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
