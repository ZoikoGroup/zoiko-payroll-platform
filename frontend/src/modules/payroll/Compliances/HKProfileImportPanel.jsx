import { useState } from "react";
import * as XLSX from "xlsx";
import { Download, Upload } from "lucide-react";
import { createEmployeeStatutoryProfile, updateEmployee } from "../../../service/payrollService";
import { csvToAoa } from "../EmployerStatutory/pasImport";
import { hkTemplateAoa, hongKongEmployees, parseHkProfileAoa } from "./hkStatutoryProfileImport";

const btn = "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[12px] font-semibold text-foreground disabled:opacity-60";

// Hong Kong statutory profiles in bulk. Every row is checked and shown BEFORE anything is saved; each valid row is then recorded as a NEW effective-dated
// version through the same endpoint as the employee's own Hong Kong statutory profile panel (earlier versions are never edited). `employees` is the
// organisation's employee list already loaded by the Compliance Centre, so the template is pre-filled with every Hong Kong employee.
export default function HKProfileImportPanel({ employees }) {
  const hk = hongKongEmployees(employees || []);
  const [preview, setPreview] = useState(null);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);

  function downloadTemplate(kind) {
    const aoa = hkTemplateAoa(hk);
    if (kind === "csv") {
      const csv = aoa.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
      const url = URL.createObjectURL(new Blob([`${String.fromCharCode(0xfeff)}${csv}`], { type: "text/csv;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url; a.download = "hong_kong_statutory_profiles_template.csv"; a.click();
      URL.revokeObjectURL(url);
    } else {
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(aoa), "HK statutory profiles");
      XLSX.writeFile(wb, "hong_kong_statutory_profiles_template.xlsx");
    }
  }

  async function onFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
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
    setPreview(parseHkProfileAoa(aoa, hk));
  }

  async function save() {
    setBusy(true);
    let saved = 0;
    const failed = [];
    for (const row of preview.rows) {
      try {
        if (row.payload) await createEmployeeStatutoryProfile(row.employeeId, row.payload);
        // The date of birth is the employee's own column (not part of the profile): set only where the employee has none.
        if (row.dateOfBirth) await updateEmployee(row.employeeId, { dateOfBirth: row.dateOfBirth });
        saved += 1;
      } catch (err) {
        failed.push(`Row ${row.rowNumber} (${row.code}): ${err?.message || "refused"}`);
      }
    }
    setBusy(false);
    setReport({ saved, failed });
    setPreview(null);
  }

  return (
    <section className="mt-4 rounded-xl border border-border p-4" data-testid="hk-profile-import">
      <h3 className="text-[14px] font-semibold text-foreground">Statutory profiles: import</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        Employment relationship, pay basis, contractual hours and overtime rate, residency and MPF exemption for many employees at once. Dates are
        YYYY-MM-DD. Facts only: no MPF, tax or pay amount is entered. Every row is checked below before anything is saved; each valid row becomes a new
        effective-dated version and earlier versions stay unchanged. Empty cells are left as they are. The optional Date of birth column (needed for the MPF age check) is saved only for an employee who has none.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={btn} disabled={!hk.length} onClick={() => downloadTemplate("xlsx")}><Download size={13} aria-hidden="true" /> Template (Excel)</button>
        <button type="button" className={btn} disabled={!hk.length} onClick={() => downloadTemplate("csv")}><Download size={13} aria-hidden="true" /> Template (CSV)</button>
        <label className={`${btn} cursor-pointer`}>
          <Upload size={13} aria-hidden="true" /> Upload file
          <input type="file" accept=".csv,.xlsx,.xls,text/csv" className="sr-only" onChange={onFile} aria-label="Upload Hong Kong statutory profiles file" />
        </label>
      </div>
      <p className="mt-2 text-[12px] text-foreground-muted" data-testid="hk-template-count">The template lists {hk.length} Hong Kong employee(s).</p>
      {preview && (
        <div className="mt-3 text-[12px]" role="status" data-testid="hk-profile-preview">
          <p className="font-semibold text-foreground">{preview.rows.length} row(s) ready, {preview.errors.length} problem(s)</p>
          {preview.errors.length > 0 && <ul className="mt-1 list-disc pl-5 text-error" data-testid="hk-profile-errors">{preview.errors.map((m) => <li key={m}>{m}</li>)}</ul>}
          {(preview.notes || []).length > 0 && <ul className="mt-1 list-disc pl-5 text-foreground-muted" data-testid="hk-profile-notes">{preview.notes.map((m) => <li key={m}>{m}</li>)}</ul>}
          {preview.rows.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-foreground">
              {preview.rows.map((r) => <li key={r.rowNumber}>{r.name} ({r.code}): {r.payload ? `new version from ${r.payload.effectiveFrom}` : "no profile change"}{r.dateOfBirth ? `${r.payload ? ", " : ""}date of birth ${r.dateOfBirth}` : ""}</li>)}
            </ul>
          )}
          <div className="mt-2 flex gap-2">
            <button type="button" className={btn} disabled={busy || preview.rows.length === 0} onClick={save}>Record {preview.rows.length} valid row(s) as new versions</button>
            <button type="button" className={btn} onClick={() => setPreview(null)}>Cancel</button>
          </div>
        </div>
      )}
      {report && (
        <div className="mt-3 text-[12px]" role="status" data-testid="hk-profile-report">
          <p className="font-semibold text-foreground">{report.saved} row(s) saved (statutory profile versions and / or dates of birth).</p>
          {report.failed.length > 0 && <ul className="mt-1 list-disc pl-5 text-error">{report.failed.map((m) => <li key={m}>{m}</li>)}</ul>}
        </div>
      )}
    </section>
  );
}
