import { useState } from "react";
import * as XLSX from "xlsx";
import { Download, Upload } from "lucide-react";
import { createEmployeeStatutoryProfile, updateEmployee } from "../../../service/payrollService";
import { card } from "../../../components/jurisdiction/southAfrica/zaFormat";
import { csvToAoa } from "../EmployerStatutory/pasImport";
import { parseZaProfileAoa, southAfricaEmployees, zaTemplateAoa } from "./zaStatutoryProfileImport";

const btn = "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[12px] font-semibold text-foreground disabled:opacity-40";

// South Africa statutory profiles in bulk. Every row is checked and shown BEFORE anything is saved; each valid row is then recorded as a NEW
// effective-dated version through the same endpoint as the employee's own South Africa statutory profile panel (earlier versions are never edited).
// `employees` is the [data, error, loading] triple of the Compliance Centre's single employee load: the template is pre-filled with every South Africa
// employee, and is disabled until they have loaded (an error is shown if they could not).
export default function ZAProfileImportPanel({ employees, employeesError, employeesLoading }) {
  const za = employees ? southAfricaEmployees(employees) : null;
  const [preview, setPreview] = useState(null);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const ready = Boolean(za) && !employeesLoading && !employeesError;

  function downloadTemplate(kind) {
    if (!ready) return;
    const aoa = zaTemplateAoa(za);
    if (kind === "csv") {
      const csv = aoa.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
      const url = URL.createObjectURL(new Blob([`${String.fromCharCode(0xfeff)}${csv}`], { type: "text/csv;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url; a.download = "south_africa_statutory_profiles_template.csv"; a.click();
      URL.revokeObjectURL(url);
    } else {
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(aoa), "ZA statutory profiles");
      XLSX.writeFile(wb, "south_africa_statutory_profiles_template.xlsx");
    }
  }

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !ready) return;
    setReport(null);
    let aoa;
    try {
      if (/\.csv$/i.test(file.name)) aoa = csvToAoa(await file.text());
      else {
        const wb = XLSX.read(new Uint8Array(await file.arrayBuffer()), { type: "array", cellDates: true });
        aoa = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]], { header: 1, defval: "", raw: true });
      }
    } catch {
      setPreview({ rows: [], errors: ["Could not read this file. Use the template (CSV or Excel)."] });
      return;
    }
    setPreview(parseZaProfileAoa(aoa, za));
  }

  async function save() {
    setBusy(true);
    let saved = 0;
    const failed = [];
    for (const row of preview.rows) {
      try {
        await createEmployeeStatutoryProfile(row.employeeId, row.payload);
        saved += 1;
        if (row.dateOfBirth) await updateEmployee(row.employeeId, { dateOfBirth: row.dateOfBirth });
      } catch (err) {
        failed.push(`Row ${row.rowNumber} (${row.code}): ${err?.message || "refused"}`);
      }
    }
    setBusy(false);
    setReport({ saved, failed });
    setPreview(null);
  }

  return (
    <section className={card} data-testid="za-profile-import">
      <h3 className="text-[14px] font-semibold text-foreground">Statutory profiles: import</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        Employment type, tax residency, director, medical scheme, UIF, ETI and SEZ facts for many employees at once. Dates are YYYY-MM-DD. YES / NO / blank:
        a blank cell is &quot;not recorded&quot; and is never turned into No. Date of birth is applied only where the employee has none. Every row is checked below
        before anything is saved; each valid row becomes a new effective-dated version and earlier versions stay unchanged.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={btn} disabled={!ready} onClick={() => downloadTemplate("xlsx")}><Download size={13} aria-hidden="true" /> Template (Excel)</button>
        <button type="button" className={btn} disabled={!ready} onClick={() => downloadTemplate("csv")}><Download size={13} aria-hidden="true" /> Template (CSV)</button>
        <label className={`${btn} ${ready ? "cursor-pointer" : "opacity-40"}`}>
          <Upload size={13} aria-hidden="true" /> Upload file
          <input type="file" accept=".csv,.xlsx,.xls,text/csv" className="sr-only" disabled={!ready} onChange={onFile} aria-label="Upload South Africa statutory profiles file" />
        </label>
      </div>
      {employeesError && <p role="alert" className="mt-2 text-[12px] text-error">Could not load your employees, so the template cannot be pre-filled: {String(employeesError)}</p>}
      {ready && <p className="mt-2 text-[12px] text-foreground-muted" data-testid="za-template-count">The template lists {za.length} South Africa employee(s).</p>}
      {preview && (
        <div className="mt-3 text-[12px]" role="status" data-testid="za-profile-preview">
          <p className="font-semibold text-foreground">{preview.rows.length} row(s) ready, {preview.errors.length} problem(s)</p>
          {preview.errors.length > 0 && <ul className="mt-1 list-disc pl-5 text-error" data-testid="za-profile-errors">{preview.errors.map((m) => <li key={m}>{m}</li>)}</ul>}
          {preview.rows.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-foreground">
              {preview.rows.map((r) => <li key={r.rowNumber}>{r.name} ({r.code}): new version from {r.payload.effectiveFrom}{r.dateOfBirth ? `, date of birth ${r.dateOfBirth}` : ""}</li>)}
            </ul>
          )}
          <div className="mt-2 flex gap-2">
            <button type="button" className={btn} disabled={busy || preview.rows.length === 0} onClick={save}>Record {preview.rows.length} valid row(s) as new versions</button>
            <button type="button" className={btn} onClick={() => setPreview(null)}>Cancel</button>
          </div>
        </div>
      )}
      {report && (
        <div className="mt-3 text-[12px]" role="status" data-testid="za-profile-report">
          <p className="font-semibold text-foreground">{report.saved} statutory profile version(s) recorded.</p>
          {report.failed.length > 0 && <ul className="mt-1 list-disc pl-5 text-error">{report.failed.map((m) => <li key={m}>{m}</li>)}</ul>}
        </div>
      )}
    </section>
  );
}
