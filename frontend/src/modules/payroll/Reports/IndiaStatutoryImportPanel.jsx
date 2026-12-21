import { useEffect, useState } from "react";
import * as XLSX from "xlsx";
import { Check, ChevronDown, ChevronRight, Download, Loader2, Upload } from "lucide-react";
import { approveIndiaStatutoryRecords, getEmployees, importIndiaStatutoryRecords } from "../../../service/payrollService";
import { csvToAoa } from "../EmployerStatutory/pasImport";
import { IN_IMPORT_SHEETS, acceptedOnly, indiaImportTemplate, parseIndiaImportBook } from "./indiaStatutoryImport";

// India Forms 122 / 124 / 123 for many employees at once: download the workbook, fill it, upload it. The server checks every row
// first (nothing saved), then "Save as Draft" or "Save and approve" stores only the rows it accepted. The rules are the same as the
// per-employee window (Employees → Gratuity & Statutory Forms); a refused row names its row and reason and never stops the others.

const btnPrimary = "inline-flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-[13px] font-medium text-white hover:bg-primary-hover disabled:opacity-50";
const btnSecondary = "inline-flex items-center gap-1.5 rounded-lg border border-border bg-background px-3.5 py-2 text-[13px] font-medium text-foreground hover:bg-surface disabled:opacity-50";
const KINDS = Object.keys(IN_IMPORT_SHEETS);

function SheetResult({ kind, result }) {
  const r = result?.[kind];
  if (!r || (!r.accepted.length && !r.refused.length)) return null;
  const warnings = r.accepted.flatMap((a) => (a.warnings || []).map((w) => `Row ${a.row}: ${w}`));
  return (
    <div className="mt-2" data-testid={`in-import-result-${kind}`}>
      <p className="font-semibold text-foreground">
        {IN_IMPORT_SHEETS[kind].label}: {r.accepted.length} row(s) OK{r.refused.length ? `, ${r.refused.length} refused` : ""}
      </p>
      {r.accepted.length > 0 && (
        <p className="text-foreground-secondary">{r.accepted.map((a) => `${a.employeeName} (${a.employeeCode})`).join(", ")}</p>
      )}
      {r.refused.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-error">{r.refused.map((x) => <li key={`r-${x.row}`}>Row {x.row}{x.employeeCode ? ` (${x.employeeCode})` : ""}: {x.reason}</li>)}</ul>
      )}
      {warnings.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-warning">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
    </div>
  );
}

export default function IndiaStatutoryImportPanel() {
  const [open, setOpen] = useState(false);
  const [employees, setEmployees] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(null);         // { payload, parseErrors, result }
  const [confirming, setConfirming] = useState(false);
  const [checked, setChecked] = useState(false);
  const [done, setDone] = useState(null);               // { saved, approval }

  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    getEmployees({ limit: 1000 })
      .then((list) => { if (!cancelled) setEmployees(list.filter((e) => (e.countryCode || "").toUpperCase() === "IN")); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [open]);

  function downloadTemplate() {
    const wb = XLSX.utils.book_new();
    for (const [name, aoa] of Object.entries(indiaImportTemplate(employees))) {
      XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(aoa), name);
    }
    XLSX.writeFile(wb, "india_forms_122_124_123_import.xlsx");
  }

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError(""); setDone(null); setPreview(null); setConfirming(false); setChecked(false);
    let book;
    try {
      if (/\.csv$/i.test(file.name)) book = { [file.name]: csvToAoa(await file.text()) };
      else {
        const wb = XLSX.read(new Uint8Array(await file.arrayBuffer()), { type: "array", cellDates: true });
        book = Object.fromEntries(wb.SheetNames.map((n) => [n, XLSX.utils.sheet_to_json(wb.Sheets[n], { header: 1, defval: "", raw: true })]));
      }
    } catch {
      setError("Could not read this file. Use the template (Excel or CSV).");
      return;
    }
    const parsed = parseIndiaImportBook(book);
    const count = KINDS.reduce((n, k) => n + parsed.payload[k].length, 0);
    if (!count) { setPreview({ payload: parsed.payload, parseErrors: parsed.errors.length ? parsed.errors : ["No filled rows found."], result: null }); return; }
    setBusy(true);
    try {
      const result = await importIndiaStatutoryRecords(parsed.payload, true);
      setPreview({ payload: parsed.payload, parseErrors: parsed.errors, result });
    } catch (err) {
      setError(err.message || "Could not check this file.");
    } finally {
      setBusy(false);
    }
  }

  const okCount = preview?.result ? KINDS.reduce((n, k) => n + preview.result[k].accepted.length, 0) : 0;

  async function save(approve) {
    setBusy(true);
    setError("");
    try {
      const saved = await importIndiaStatutoryRecords(acceptedOnly(preview.payload, preview.result), false);
      const ids = (k) => saved[k].accepted.map((a) => a.id).filter(Boolean);
      const approval = approve
        ? await approveIndiaStatutoryRecords({ declarationIds: ids("declarations"), claimIds: ids("claims"), benefitIds: ids("benefits") })
        : null;
      setDone({ saved, approval });
      setPreview(null);
      setConfirming(false);
      setChecked(false);
    } catch (err) {
      setError(err.message || "Could not save these rows.");
    } finally {
      setBusy(false);
    }
  }

  const savedCount = done ? KINDS.reduce((n, k) => n + done.saved[k].accepted.length, 0) : 0;

  return (
    <div className="rounded-[12px] border border-border bg-background p-4" data-testid="in-statutory-import">
      <button type="button" className="flex w-full items-center gap-2 text-left text-[13px] font-semibold text-foreground" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        Import Forms 122 / 124 / 123 for many employees (Excel)
      </button>
      {open && (
        <div className="mt-3 space-y-3 text-[12px]">
          <p className="text-foreground-secondary">
            1. Download the workbook. It has one sheet per form, a list of your India employees and a &quot;How to fill&quot; sheet.
            2. Fill only the sheets you need, with real figures from the employees&apos; documents. 3. Upload it: every row is checked
            first and nothing is saved until you choose. Records are saved as Draft and change payroll only once approved (122 / 124) or
            issued (123). Only the current tax year can be imported.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={btnSecondary} onClick={downloadTemplate}><Download size={13} aria-hidden="true" /> Template (Excel)</button>
            <label className={`${btnPrimary} cursor-pointer`}>
              {busy ? <Loader2 size={13} className="animate-spin" aria-hidden="true" /> : <Upload size={13} aria-hidden="true" />} Upload filled workbook
              <input type="file" accept=".xlsx,.xls,.csv,text/csv" className="sr-only" onChange={onFile} disabled={busy} aria-label="Upload Forms 122 / 124 / 123 workbook" />
            </label>
          </div>

          {error && <p className="rounded-[12px] bg-error/10 px-3.5 py-2.5 text-error" role="alert">{error}</p>}

          {preview && (
            <div className="rounded-[12px] border border-border p-3" role="status" data-testid="in-import-preview">
              <p className="font-semibold text-foreground">Check before saving{preview.result ? ` — tax year ${preview.result.taxYear}` : ""}</p>
              {preview.parseErrors.length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-error">{preview.parseErrors.map((m) => <li key={m}>{m}</li>)}</ul>
              )}
              {KINDS.map((k) => <SheetResult key={k} kind={k} result={preview.result} />)}
              {preview.result && (
                <div className="mt-3 flex flex-wrap gap-2">
                  <button type="button" className={btnSecondary} disabled={busy || !okCount} onClick={() => save(false)}>
                    Save {okCount} as Draft
                  </button>
                  <button type="button" className={btnPrimary} disabled={busy || !okCount} onClick={() => setConfirming(true)}>
                    <Check size={13} aria-hidden="true" /> Save and approve {okCount}
                  </button>
                  <button type="button" className={btnSecondary} disabled={busy} onClick={() => setPreview(null)}>Cancel</button>
                </div>
              )}
              {confirming && (
                <div className="mt-3 rounded-[12px] border border-warning/40 bg-warning/10 p-3" data-testid="in-import-confirm">
                  <p className="text-foreground">
                    Saving and approving submits and approves every Form 122 declaration and Form 124 claim above (each claim for its
                    whole claimed amount) and issues every Form 123 benefit. The next payroll run you calculate uses them; approved
                    payslips do not change. To approve a smaller amount for a claim, save as Draft and approve it in the employee&apos;s window.
                  </p>
                  <label className="mt-2 flex items-center gap-2 text-foreground">
                    <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
                    I have checked these figures against the employees&apos; documents.
                  </label>
                  <div className="mt-2 flex gap-2">
                    <button type="button" className={btnPrimary} disabled={busy || !checked} onClick={() => save(true)}>
                      {busy && <Loader2 size={13} className="animate-spin" aria-hidden="true" />} Approve {okCount}
                    </button>
                    <button type="button" className={btnSecondary} disabled={busy} onClick={() => { setConfirming(false); setChecked(false); }}>Back</button>
                  </div>
                </div>
              )}
            </div>
          )}

          {done && (
            <div className="rounded-[12px] border border-border p-3" role="status" data-testid="in-import-done">
              <p className="font-semibold text-success">
                {savedCount} record(s) saved{done.approval ? `, ${done.approval.approved.length} approved / issued` : " as Draft"}.
              </p>
              {KINDS.map((k) => done.saved[k].refused.length > 0 && <SheetResult key={k} kind={k} result={done.saved} />)}
              {done.approval?.refused.length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-error">
                  {done.approval.refused.map((r) => <li key={`${r.kind}-${r.id}`}>{r.kind} #{r.id}: {r.reason}</li>)}
                </ul>
              )}
              <p className="mt-1 text-foreground-secondary">
                {done.approval ? "Generate each employee's form above." : "Review and approve them in each employee's window (Employees → Gratuity & Statutory Forms)."}
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
