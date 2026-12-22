import { useMemo, useState } from "react";
import * as XLSX from "xlsx";
import { AlertTriangle, Check, CheckCircle2, Download, FileSpreadsheet, Loader2, Search, Upload, XCircle } from "lucide-react";
import { approveIndiaStatutoryRecords, importIndiaStatutoryRecords } from "../../../service/payrollService";
import { csvToAoa } from "../EmployerStatutory/pasImport";
import {
  IN_IMPORT_KINDS, IN_IMPORT_SHEETS, acceptedOnly, columnWidths, employeesForScope, indiaImportTemplate, parseIndiaImportBook,
  refusedRowsWorkbook, reviewCounts, reviewRows,
} from "./indiaStatutoryImport";

// India Forms 122 / 124 / 123 for many employees at once, in four steps: download a workbook pre-filled from the
// Employees module (all, selected or one employee), fill it, upload it (every row is checked, nothing saved), then
// Save as Draft or Save and approve the rows the server accepted. Same checks as the per-employee window; a refused row
// names its row and reason and never stops the others.

const btnPrimary = "inline-flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-[13px] font-medium text-white hover:bg-primary-hover disabled:opacity-50";
const btnSecondary = "inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3.5 py-2 text-[13px] font-medium text-foreground hover:bg-background disabled:opacity-50";
const STEPS = ["Download", "Fill in Excel", "Upload", "Review & save"];
const RESULT_BADGE = {
  ok: ["text-success", CheckCircle2, "OK"],
  warning: ["text-warning", AlertTriangle, "Warning"],
  refused: ["text-error", XCircle, "Refused"],
  pending: ["text-foreground-muted", Loader2, "Not checked"],
};

function writeBook(book, filename) {
  const wb = XLSX.utils.book_new();
  for (const [name, aoa] of Object.entries(book)) {
    const ws = XLSX.utils.aoa_to_sheet(aoa);
    ws["!cols"] = columnWidths(aoa);
    XLSX.utils.book_append_sheet(wb, ws, name.slice(0, 31));
  }
  XLSX.writeFile(wb, filename);
}

function Steps({ current }) {
  return (
    <ol className="flex flex-wrap items-center gap-2 text-[11px] font-semibold" aria-label="Import steps">
      {STEPS.map((label, i) => {
        const n = i + 1;
        const state = n < current ? "done" : n === current ? "now" : "next";
        return (
          <li key={label} className="flex items-center gap-2" aria-current={state === "now" ? "step" : undefined}>
            <span className={`inline-flex h-5 w-5 items-center justify-center rounded-full ${state === "next" ? "bg-border text-foreground-muted" : "bg-primary text-white"}`}>
              {state === "done" ? <Check size={11} aria-hidden="true" /> : n}
            </span>
            <span className={state === "next" ? "text-foreground-muted" : "text-foreground"}>{label}</span>
            {n < STEPS.length && <span className="h-px w-6 bg-border" aria-hidden="true" />}
          </li>
        );
      })}
    </ol>
  );
}

function EmployeePicker({ employees, picked, setPicked }) {
  const [q, setQ] = useState("");
  const shown = employees.filter((e) => `${e.employeeCode} ${e.name}`.toLowerCase().includes(q.trim().toLowerCase()));
  const toggle = (id) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  return (
    <div className="mt-2 rounded-[10px] border border-border p-2" data-testid="in-import-picker">
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative flex-1 min-w-[180px]">
          <Search size={13} className="absolute left-2.5 top-2.5 text-foreground-muted" aria-hidden="true" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name or ID"
            className="w-full rounded-lg border border-border bg-background py-1.5 pl-7 pr-2 text-[12px]" aria-label="Search employees" />
        </label>
        <button type="button" className="text-[12px] font-semibold text-primary" onClick={() => setPicked(employees.map((e) => e.id))}>Select all</button>
        <button type="button" className="text-[12px] font-semibold text-primary" onClick={() => setPicked([])}>Clear</button>
        <span className="text-[12px] text-foreground-muted">{picked.length} selected</span>
      </div>
      <div className="mt-2 grid max-h-40 grid-cols-1 gap-1 overflow-auto sm:grid-cols-2">
        {shown.map((e) => (
          <label key={e.id} className="flex items-center gap-2 rounded px-1.5 py-1 text-[12px] hover:bg-background">
            <input type="checkbox" checked={picked.includes(e.id)} onChange={() => toggle(e.id)} />
            <span className="font-medium text-foreground">{e.employeeCode}</span>
            <span className="truncate text-foreground-secondary">{e.name}</span>
          </label>
        ))}
        {!shown.length && <p className="text-[12px] text-foreground-muted">No employee matches.</p>}
      </div>
    </div>
  );
}

function ReviewTable({ rows }) {
  if (!rows.length) return <p className="py-3 text-center text-[12px] text-foreground-muted">No rows to show.</p>;
  return (
    <div className="max-h-[40vh] overflow-auto rounded-[10px] border border-border">
      <table className="w-full text-[12px]" aria-label="Rows read from the file">
        <thead className="sticky top-0 bg-surface">
          <tr className="text-left text-[11px] font-bold uppercase tracking-wider text-foreground-muted">
            <th className="px-2 py-1.5">Row</th><th className="px-2 py-1.5">Employee</th><th className="px-2 py-1.5">Type</th>
            <th className="px-2 py-1.5 text-right">Amount ₹</th><th className="px-2 py-1.5">Result</th><th className="px-2 py-1.5">Note</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const [cls, Icon, label] = RESULT_BADGE[r.result];
            return (
              <tr key={`${r.row}-${r.result}`} className="border-t border-border align-top">
                <td className="px-2 py-1.5">{r.row}</td>
                <td className="px-2 py-1.5"><span className="font-medium">{r.employeeCode}</span> {r.name}</td>
                <td className="px-2 py-1.5">{r.type}</td>
                <td className="px-2 py-1.5 text-right tabular-nums">{r.amount}</td>
                <td className={`px-2 py-1.5 ${cls}`}><span className="inline-flex items-center gap-1"><Icon size={12} aria-hidden="true" />{label}</span></td>
                <td className="px-2 py-1.5 text-foreground-secondary">{r.notes.join(" ")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function IndiaStatutoryImportPanel({ overview, loading, selectedEmployeeId, onSaved, onManage }) {
  const employees = overview?.employees || [];
  const oneEmployee = employees.find((e) => String(e.id) === String(selectedEmployeeId)) || null;
  const [scope, setScope] = useState("all");
  const [picked, setPicked] = useState([]);
  const [includeExisting, setIncludeExisting] = useState(true);
  const [downloaded, setDownloaded] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(null);   // { fileName, book, payload, parseErrors, rejected, result }
  const [tab, setTab] = useState("claims");
  const [problemsOnly, setProblemsOnly] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [checked, setChecked] = useState(false);
  const [done, setDone] = useState(null);         // { saved, approval }

  const effectiveScope = scope === "one" && !oneEmployee ? "all" : scope;
  const chosen = employeesForScope(overview, effectiveScope, picked, oneEmployee?.id);
  const step = done ? 4 : preview?.result ? 4 : preview ? 3 : downloaded ? 2 : 1;
  const notCurrentYear = overview && overview.taxYear !== overview.currentTaxYear;

  const rowsByKind = useMemo(() => Object.fromEntries(IN_IMPORT_KINDS.map((k) => [k,
    preview ? reviewRows(k, preview.payload, preview.result, preview.rejected, overview) : []])), [preview, overview]);
  const okCount = preview?.result ? IN_IMPORT_KINDS.reduce((n, k) => n + preview.result[k].accepted.length, 0) : 0;
  const refusedCount = IN_IMPORT_KINDS.reduce((n, k) => n + reviewCounts(rowsByKind[k]).refused, 0);

  if (loading && !overview) {
    return <div className="rounded-[12px] border border-border bg-background p-4 text-[12px] text-foreground-muted"><Loader2 size={13} className="mr-1 inline animate-spin" />Loading India employees…</div>;
  }
  if (!overview) return null;

  function downloadTemplate() {
    writeBook(indiaImportTemplate(overview, chosen, { includeExisting }),
      effectiveScope === "one" ? `india_forms_${oneEmployee.employeeCode}.xlsx` : "india_forms_122_124_123_import.xlsx");
    setDownloaded(true);
  }

  async function readFile(file) {
    if (!file) return;
    setError(""); setDone(null); setPreview(null); setConfirming(false); setChecked(false); setProblemsOnly(false);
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
    const base = { fileName: file.name, book, payload: parsed.payload, parseErrors: parsed.errors, rejected: parsed.rejected, result: null };
    const count = IN_IMPORT_KINDS.reduce((n, k) => n + parsed.payload[k].length, 0);
    if (!count) {
      setPreview({ ...base, parseErrors: parsed.errors.length ? parsed.errors : ["No filled rows found: fill the form columns of at least one row."] });
      return;
    }
    setPreview(base);
    setTab(IN_IMPORT_KINDS.find((k) => parsed.payload[k].length || parsed.rejected[k].length) || "claims");
    setBusy(true);
    try {
      const result = await importIndiaStatutoryRecords(parsed.payload, true);
      setPreview({ ...base, result });
    } catch (err) {
      setError(err.message || "Could not check this file.");
    } finally {
      setBusy(false);
    }
  }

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
      onSaved?.();
    } catch (err) {
      setError(err.message || "Could not save these rows.");
    } finally {
      setBusy(false);
    }
  }

  const savedCount = done ? IN_IMPORT_KINDS.reduce((n, k) => n + done.saved[k].accepted.length, 0) : 0;
  const savedPeople = done ? [...new Map(IN_IMPORT_KINDS.flatMap((k) => done.saved[k].accepted)
    .map((a) => [a.employeeCode, a])).values()] : [];
  const tabRows = (rowsByKind[tab] || []).filter((r) => !problemsOnly || r.result === "refused" || r.result === "warning");

  return (
    <section className="rounded-[12px] border border-border bg-background p-4 space-y-4 text-[12px]" data-testid="in-statutory-import" aria-labelledby="in-import-title">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h4 id="in-import-title" className="flex items-center gap-2 text-[13px] font-bold text-foreground">
            <FileSpreadsheet size={15} className="text-primary" aria-hidden="true" /> Import Forms 122 / 124 / 123 for many employees
          </h4>
          <p className="mt-0.5 text-foreground-secondary">
            Pre-filled from the Employees module. Every row is checked before anything is saved; records change payroll only once approved (122 / 124) or issued (123).
          </p>
        </div>
        <Steps current={step} />
      </div>

      {notCurrentYear && (
        <p className="rounded-[10px] bg-warning/10 px-3 py-2 text-foreground" role="note">
          Import works for the current tax year ({overview.currentTaxYear}) only. The template lists the employees; their figures are saved for {overview.currentTaxYear}.
        </p>
      )}

      {!employees.length ? (
        <p className="text-foreground-muted">No India employees yet — add them under Employees first.</p>
      ) : (
        <>
          {/* ① Download */}
          <fieldset className="space-y-1.5">
            <legend className="mb-1 text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Template for</legend>
            <label className="flex items-center gap-2"><input type="radio" name="in-import-scope" checked={effectiveScope === "all"} onChange={() => setScope("all")} /> All India employees ({employees.length})</label>
            <label className="flex items-center gap-2"><input type="radio" name="in-import-scope" checked={effectiveScope === "selected"} onChange={() => setScope("selected")} /> Selected employees</label>
            {effectiveScope === "selected" && <EmployeePicker employees={employees} picked={picked} setPicked={setPicked} />}
            {oneEmployee && (
              <label className="flex items-center gap-2"><input type="radio" name="in-import-scope" checked={effectiveScope === "one"} onChange={() => setScope("one")} /> Only {oneEmployee.name} ({oneEmployee.employeeCode})</label>
            )}
            <label className="flex items-center gap-2 pt-1"><input type="checkbox" checked={includeExisting} onChange={(e) => setIncludeExisting(e.target.checked)} /> Add an &quot;Already recorded&quot; sheet (what is saved for {overview.taxYear})</label>
            <div className="pt-1.5">
              <button type="button" className={btnSecondary} onClick={downloadTemplate} disabled={!chosen.length}>
                <Download size={13} aria-hidden="true" /> Download template ({chosen.length} employee{chosen.length === 1 ? "" : "s"})
              </button>
              {!chosen.length && <span className="ml-2 text-foreground-muted">Tick at least one employee.</span>}
            </div>
          </fieldset>

          {/* ③ Upload */}
          <label
            className={`flex cursor-pointer flex-col items-center justify-center gap-1 rounded-[12px] border-2 border-dashed px-4 py-5 text-center transition-colors ${dragging ? "border-primary bg-primary/5" : "border-border hover:border-primary/60"}`}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => { e.preventDefault(); setDragging(false); readFile(e.dataTransfer.files?.[0]); }}
            data-testid="in-import-dropzone"
          >
            {busy ? <Loader2 size={18} className="animate-spin text-primary" aria-hidden="true" /> : <Upload size={18} className="text-primary" aria-hidden="true" />}
            <span className="font-semibold text-foreground">{busy ? "Checking…" : "Drop the filled workbook here, or click to browse"}</span>
            <span className="text-foreground-muted">{preview?.fileName || ".xlsx, .xls or .csv"}</span>
            <input type="file" accept=".xlsx,.xls,.csv,text/csv" className="sr-only" disabled={busy}
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; readFile(f); }} aria-label="Upload Forms 122 / 124 / 123 workbook" />
          </label>
        </>
      )}

      {error && <p className="rounded-[12px] bg-error/10 px-3.5 py-2.5 text-error" role="alert">{error}</p>}

      {/* ④ Review & save */}
      {preview && (
        <div className="space-y-2" role="status" data-testid="in-import-preview">
          <p className="font-semibold text-foreground">Review — {preview.fileName}{preview.result ? ` · tax year ${preview.result.taxYear}` : ""}</p>
          {preview.parseErrors.length > 0 && !preview.result && (
            <ul className="list-disc pl-5 text-error">{preview.parseErrors.map((m) => <li key={m}>{m}</li>)}</ul>
          )}
          {(preview.result || IN_IMPORT_KINDS.some((k) => rowsByKind[k].length)) && (
            <>
              <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Forms in the file">
                {IN_IMPORT_KINDS.map((k) => {
                  const c = reviewCounts(rowsByKind[k]);
                  return (
                    <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                      className={`rounded-lg border px-2.5 py-1 font-semibold ${tab === k ? "border-primary bg-primary/10 text-primary" : "border-border text-foreground-secondary"}`}>
                      {IN_IMPORT_SHEETS[k].label}
                      <span className="ml-1.5 text-success">✔ {c.ok}</span>
                      {c.warning > 0 && <span className="ml-1 text-warning">⚠ {c.warning}</span>}
                      {c.refused > 0 && <span className="ml-1 text-error">✖ {c.refused}</span>}
                    </button>
                  );
                })}
                <label className="ml-auto flex items-center gap-1.5"><input type="checkbox" checked={problemsOnly} onChange={(e) => setProblemsOnly(e.target.checked)} /> Problems only</label>
              </div>
              <ReviewTable rows={tabRows} />
            </>
          )}
          {preview.result && (
            <div className="flex flex-wrap gap-2 pt-1">
              <button type="button" className={btnSecondary} disabled={busy || !refusedCount}
                onClick={() => writeBook(refusedRowsWorkbook(preview.book, preview.result, preview.rejected), "india_forms_refused_rows.xlsx")}>
                <Download size={13} aria-hidden="true" /> Download refused rows ({refusedCount})
              </button>
              <span className="flex-1" />
              <button type="button" className={btnSecondary} disabled={busy || !okCount} onClick={() => save(false)}>Save {okCount} as Draft</button>
              <button type="button" className={btnPrimary} disabled={busy || !okCount} onClick={() => setConfirming(true)}>
                <Check size={13} aria-hidden="true" /> Save and approve {okCount}
              </button>
              <button type="button" className={btnSecondary} disabled={busy} onClick={() => setPreview(null)}>Cancel</button>
            </div>
          )}
          {confirming && (
            <div className="rounded-[12px] border border-warning/40 bg-warning/10 p-3" data-testid="in-import-confirm">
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
        <div className="rounded-[12px] border border-success/40 bg-success/5 p-3" role="status" data-testid="in-import-done">
          <p className="font-semibold text-success">
            {savedCount} record(s) saved{done.approval ? `, ${done.approval.approved.length} approved / issued` : " as Draft"}.
          </p>
          {IN_IMPORT_KINDS.flatMap((k) => done.saved[k].refused.map((r) => (
            <p key={`${k}-${r.row}`} className="text-error">{IN_IMPORT_SHEETS[k].label}, row {r.row}: {r.reason}</p>
          )))}
          {(done.approval?.refused || []).map((r) => <p key={`${r.kind}-${r.id}`} className="text-error">{r.kind} #{r.id}: {r.reason}</p>)}
          {savedPeople.length > 0 && onManage && (
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-foreground-secondary">
              {done.approval ? "Check them:" : "Review and approve them:"}
              {savedPeople.map((a) => (
                <button key={a.employeeCode} type="button" className="font-semibold text-primary hover:underline" onClick={() => onManage(a.employeeCode)}>
                  {a.employeeName} ({a.employeeCode})
                </button>
              ))}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
