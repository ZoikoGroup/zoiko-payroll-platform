import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import * as XLSX from "xlsx";
import { Check, Download, Plus, Upload, X } from "lucide-react";
import { decideFrancePasRate, describeError, enterFrancePasRate, importFrancePasRates, listFrancePasRates } from "./employerStatutoryApi";
import { getEmployees } from "../../../service/payrollService";
import { useAction, useLoad } from "./hooks";
import {
  btnDanger, btnPrimary, btnSecondary, cardCls, DataTable, EmptyState, ErrorState, Field, FormActions, inputCls,
  LoadingState, Messages, SectionHeader, StatusBadge,
} from "./ui";
import { opt } from "./format";
import { csvToAoa, parsePasAoa, pasTemplateAoa } from "./pasImport";
import { formatLongDate } from "./pasDates";
import PasDateInput from "./PasDateInput";
import PasApprovalDialog from "./PasApprovalDialog";

// France PAS (prelevement a la source) rates. The source document is the DGFiP rate return / CRM message. An Org Admin / Payroll Admin
// approves each rate before payroll uses it, after a confirmation ("I have checked this against the DGFiP rate return"); the approver may be
// the person who entered it. Every entry and approval (with its mode, SELF_APPROVED or SECOND_USER) is audited server side.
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
  const [review, setReview] = useState(null);     // { payload, items, warnings } while the confirmation dialog is open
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
    // Ask the server to check the rate first (provenance, window, the legal range from the France pack); nothing is stored by this call.
    const check = await run(() => importFrancePasRates([payload], true));
    if (!check.ok) return;
    if (check.data.refused.length) return setError(check.data.refused[0].reason);
    const emp = employees.find((x) => String(x.id) === String(form.employeeId));
    setReview({
      payload, warnings: check.data.accepted[0]?.warnings || [],
      items: [{ key: "new", employee: emp ? `${emp.name} (${emp.employeeCode})` : `Employee ${form.employeeId}`, ratePct: payload.ratePct,
        effectiveFrom: payload.effectiveFrom, dgfipRateId: payload.dgfipRateId, warnings: check.data.accepted[0]?.warnings || [] }],
    });
  }

  // Confirmed: store the rate, then approve it with the confirmation. If only the second step fails the rate stays in the list awaiting approval.
  async function saveAndApprove(confirmed) {
    const res = await run(async () => {
      const row = await enterFrancePasRate(review.payload);
      try { await decideFrancePasRate(row.id, "approve", null, confirmed); } catch (err) {
        throw new Error(`The rate was saved but not approved yet (it is in the list, awaiting approval): ${describeError(err)}`);
      }
    });
    setReview(null);
    if (res.ok) onSaved("PAS rate saved and approved. Payroll now uses it from its start date.");
  }

  return (
    <form onSubmit={submit} className="mb-4 grid grid-cols-1 gap-3 rounded-[14px] border border-border p-4 md:grid-cols-3" aria-label="PAS rate">
      <Messages error={error} />
      {review && <PasApprovalDialog items={review.items} title="Save and approve this PAS rate" confirmLabel="Save & approve" busy={busy}
        onConfirm={saveAndApprove} onClose={() => setReview(null)} />}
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
        <PasDateInput id="pas-from" value={form.effectiveFrom} onChange={(v) => setForm((f) => ({ ...f, effectiveFrom: v }))} required />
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
            <PasDateInput id="pas-recv" value={form.receivedDate} onChange={(v) => setForm((f) => ({ ...f, receivedDate: v }))} />
          </Field>
        </>
      )}
      <Field id="pas-to" label="Applies until (optional)">
        <PasDateInput id="pas-to" value={form.effectiveTo} onChange={(v) => setForm((f) => ({ ...f, effectiveTo: v }))} />
      </Field>
      {priors.length > 0 && (
        <Field id="pas-corr" label="Corrects an earlier rate (optional)" hint="Use this when the earlier entry was wrong; it is replaced when you approve the new one">
          <select id="pas-corr" className={inputCls} value={form.correctionOfId} onChange={set("correctionOfId")}>
            <option value="">No, this is a new rate</option>
            {priors.map((r) => <option key={r.id} value={r.id}>{r.ratePct ?? "neutral"}% from {formatLongDate(r.effectiveFrom)}</option>)}
          </select>
        </Field>
      )}
      <FormActions busy={busy} submitLabel="Save & approve" onCancel={onCancel} />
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
  const [dialog, setDialog] = useState(null);         // { items, ids, title, confirmLabel, send } while the approval confirmation is open

  if (initialLoading) return <LoadingState text="Loading PAS rates…" />;
  if (error) return <ErrorState message={error} onRetry={reload} />;
  const rates = data?.rates || [];
  const employees = data?.employees || [];
  const nameOf = (id) => employees.find((e) => e.id === id)?.name || `Employee ${id}`;
  const awaiting = rates.filter((r) => r.status === "AWAITING_APPROVAL");

  async function reject(rate) {
    const reason = window.prompt("Why is this PAS rate rejected?");
    if (!reason) return;
    const res = await act.run(() => decideFrancePasRate(rate.id, "reject", reason));
    if (res.ok) { setNotice("PAS rate rejected."); reload(); }
  }

  const itemOf = (r) => ({ key: r.id, employee: nameOf(r.employeeId), ratePct: r.ratePct, effectiveFrom: r.effectiveFrom, dgfipRateId: r.dgfipRateId });

  // Approve one rate or all that wait: every rate is approved with the confirmation the person just ticked, one request each, so a refused one
  // does not stop the others and each has its own audit record.
  async function approveIds(ids, confirmed) {
    const res = await act.run(async () => {
      const failed = [];
      for (const id of ids) {
        try { await decideFrancePasRate(id, "approve", null, confirmed); } catch (err) { failed.push(`Rate ${id}: ${describeError(err)}`); }
      }
      return failed;
    });
    setDialog(null);
    reload();
    if (!res.ok) return;
    const done = ids.length - res.data.length;
    setNotice(`${done} PAS rate(s) approved. Payroll uses them from their start dates.`);
    if (res.data.length) act.setError(res.data.join(" "));
  }
  const askApproval = (list, extra = {}) => setDialog({
    items: list.map(itemOf), ids: list.map((r) => r.id), title: list.length === 1 ? "Approve this PAS rate" : `Approve all ${list.length} PAS rates`,
    confirmLabel: list.length === 1 ? "Approve" : `Approve all ${list.length} rates`, ...extra,
  });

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

  // Submit the rows the server accepted in the dry run. They are stored AWAITING APPROVAL; an Org Admin approves them below.
  // "Approve all N rates" straight from the preview: store the rows the server accepted, then approve those exact rows (after the confirmation).
  async function approvePreview(confirmed) {
    const refusedRows = new Set((preview.server?.refused || []).map((r) => r.row));
    const toSend = preview.rows.filter((_, idx) => !refusedRows.has(idx + 1));
    const stored = await act.run(() => importFrancePasRates(toSend.map((r) => r.payload), false));
    if (!stored.ok) { setDialog(null); return; }
    const ids = stored.data.accepted.map((a) => a.id);
    setImportReport({ accepted: ids.length, refused: stored.data.refused.map((r) => `Row ${r.row}: ${r.reason}`) });
    setPreview(null);
    await approveIds(ids, confirmed);
  }

  const previewAccepted = () => {
    const refusedRows = new Set((preview?.server?.refused || []).map((r) => r.row));
    const warn = new Map((preview?.server?.accepted || []).map((a) => [a.row, a.warnings || []]));
    return (preview?.rows || []).map((r, idx) => ({ r, n: idx + 1 })).filter(({ n }) => !refusedRows.has(n)).map(({ r, n }) => ({
      key: `row-${n}`, employee: `${r.name} (${r.code})`, ratePct: r.payload.ratePct, effectiveFrom: r.payload.effectiveFrom,
      dgfipRateId: r.payload.dgfipRateId, warnings: warn.get(n) || [],
    }));
  };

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
          description="Enter the rate from each employee's DGFiP rate return (CRM). An Org Admin approves each rate before payroll uses it. Entries and approvals are recorded in the audit trail.">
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
              DGFiP reference, CRM reference and the date you received it, 3. upload it. You see a check of every row before anything is stored, and an
              Org Admin approves the rates before payroll uses them. Write dates as YYYY-MM-DD or with the month name (1 Dec 2026): a date like 12/01/2026 is refused because it can be read two ways.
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
            {preview.rows.length > 0 && (
              <div className="mt-2 max-h-[30vh] overflow-auto rounded-[10px] border border-border">
                <table className="w-full" aria-label="Rows read from the file">
                  <thead><tr className="text-left text-[11px] font-bold uppercase tracking-wider text-foreground-muted">
                    <th className="px-2 py-1">Row</th><th className="px-2 py-1">Employee</th><th className="px-2 py-1">Rate</th><th className="px-2 py-1">Applies from</th><th className="px-2 py-1">Received</th>
                  </tr></thead>
                  <tbody>{preview.rows.map((r) => (
                    <tr key={r.rowNumber} className="border-t border-border">
                      <td className="px-2 py-1">{r.rowNumber}</td><td className="px-2 py-1">{r.name}</td>
                      <td className="px-2 py-1">{r.payload.ratePct == null ? "Neutral grid" : `${r.payload.ratePct}%`}</td>
                      <td className="px-2 py-1">{formatLongDate(r.payload.effectiveFrom)}</td>
                      <td className="px-2 py-1">{r.payload.receivedDate ? formatLongDate(r.payload.receivedDate) : "—"}</td>
                    </tr>))}
                  </tbody>
                </table>
              </div>
            )}
            {(preview.server?.accepted || []).some((a) => (a.warnings || []).length) && (
              <ul className="mt-1 list-disc pl-5 text-warning">
                {[...new Set(preview.server.accepted.flatMap((a) => a.warnings || []))].map((w) => <li key={w}>{w}</li>)}
              </ul>
            )}
            <div className="mt-2 flex flex-wrap gap-2">
              <button type="button" className={btnPrimary} disabled={act.busy || !preview.server || preview.server.accepted.length === 0}
                onClick={() => setDialog({ items: previewAccepted(), title: `Approve all ${preview.server.accepted.length} PAS rates`,
                  confirmLabel: `Approve all ${preview.server.accepted.length} rates`, send: approvePreview })}>
                <Check size={13} aria-hidden="true" /> Approve all {preview.server?.accepted.length || 0} rates
              </button>
              <button type="button" className={btnSecondary} disabled={act.busy || !preview.server || preview.server.accepted.length === 0} onClick={submitPreview}>
                Save {preview.server?.accepted.length || 0} without approving
              </button>
              <button type="button" className={btnSecondary} onClick={() => setPreview(null)}>Cancel</button>
            </div>
          </div>
        )}
        {importReport && (
          <div className="mb-3 rounded-[12px] border border-border p-3 text-[12px]" role="status">
            <p className="font-semibold">{importReport.accepted} row(s) entered.</p>
            {importReport.refused.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-error">{importReport.refused.map((r) => <li key={r}>{r}</li>)}</ul>
            )}
          </div>
        )}
        {adding && (
          <EntryForm employees={employees} rates={rates} onCancel={() => setAdding(false)}
            onSaved={(m) => { setAdding(false); setNotice(m); reload(); }} />
        )}
        {dialog && (
          <PasApprovalDialog items={dialog.items} title={dialog.title} confirmLabel={dialog.confirmLabel} busy={act.busy}
            onConfirm={(confirmed) => (dialog.send ? dialog.send(confirmed) : approveIds(dialog.ids, confirmed))} onClose={() => setDialog(null)} />
        )}
        {!readOnly && awaiting.length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-2 rounded-[12px] border border-border p-3 text-[12px]" data-testid="pas-awaiting">
            <span>{awaiting.length} rate(s) are waiting for approval and are not used by payroll yet.</span>
            <button type="button" className={btnPrimary} disabled={act.busy} onClick={() => askApproval(awaiting)}>
              <Check size={13} aria-hidden="true" /> Approve all {awaiting.length}
            </button>
          </div>
        )}
        {rates.length === 0 ? (
          <EmptyState title="No PAS rates yet" text="Until a rate covers the pay date, the employee is calculated on the statutory neutral (default) grid and the payslip says so." />
        ) : (
          <DataTable label="France PAS rates" rows={rates} columns={[
            { key: "employeeId", label: "Employee", render: (r) => nameOf(r.employeeId) },
            { key: "rateType", label: "Type" },
            { key: "ratePct", label: "Rate", render: (r) => (r.ratePct == null ? "Neutral grid" : `${r.ratePct}%`) },
            { key: "crmReference", label: "CRM reference", render: (r) => r.crmReference || "—" },
            { key: "effectiveFrom", label: "From", render: (r) => formatLongDate(r.effectiveFrom) },
            { key: "effectiveTo", label: "Until", render: (r) => (r.effectiveTo ? formatLongDate(r.effectiveTo) : "—") },
            { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
            {
              key: "approvalMode", label: "Approval",
              render: (r) => (r.approvalMode === "SELF_APPROVED" ? <StatusBadge status="Self-approved" tone="warn" />
                : r.approvalMode === "SECOND_USER" ? <StatusBadge status="Second user" tone="info" /> : "—"),
            },
            {
              key: "actions", label: "",
              render: (r) => {
                if (r.status !== "AWAITING_APPROVAL" || readOnly) return null;
                return (
                  <span className="flex gap-2">
                    <button type="button" className={btnSecondary} disabled={act.busy} onClick={() => askApproval([r])}>
                      <Check size={12} aria-hidden="true" /> Approve
                    </button>
                    <button type="button" className={btnDanger} disabled={act.busy} onClick={() => reject(r)}>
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
