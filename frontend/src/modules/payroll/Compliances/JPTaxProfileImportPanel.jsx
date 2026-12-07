import { useState } from "react";
import * as XLSX from "xlsx";
import { Download, Upload } from "lucide-react";
import { createJpTaxProfile, getEmployees } from "../../../service/payrollService";
import { card, useLoad } from "../../../components/jurisdiction/japan/jpFormat";
import { btn } from "../../../components/jurisdiction/japan/JPRecordSection";
import { csvToAoa } from "../EmployerStatutory/pasImport";
import { jpTemplateAoa, parseJpTaxProfileAoa } from "./jpTaxProfileImport";

const loadJapanEmployees = async () => (await getEmployees({})).filter((e) => (e.countryCode || e.country) === "JP");

// Japan worker tax profiles in bulk (declaration class, residency, dependants). Every row is checked and shown BEFORE anything is saved; rows are
// then saved as DRAFT profiles, and a second person approves each one (the existing Employee records section) before payroll reads it.
export default function JPTaxProfileImportPanel() {
  const { data: employees } = useLoad(loadJapanEmployees);
  const [preview, setPreview] = useState(null);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);

  function downloadTemplate(kind) {
    const aoa = jpTemplateAoa(employees || []);
    if (kind === "csv") {
      const csv = aoa.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(",")).join("\n");
      const url = URL.createObjectURL(new Blob([`${String.fromCharCode(0xfeff)}${csv}`], { type: "text/csv;charset=utf-8" }));
      const a = document.createElement("a");
      a.href = url; a.download = "japan_worker_tax_profiles_template.csv"; a.click();
      URL.revokeObjectURL(url);
    } else {
      const wb = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(aoa), "Worker tax profiles");
      XLSX.writeFile(wb, "japan_worker_tax_profiles_template.xlsx");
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
    setPreview(parseJpTaxProfileAoa(aoa, employees || []));
  }

  async function save() {
    setBusy(true);
    const saved = [];
    const failed = [];
    for (const row of preview.rows) {
      try {
        await createJpTaxProfile(row.employeeId, row.payload);
        saved.push(row.rowNumber);
      } catch (err) {
        failed.push(`Row ${row.rowNumber} (${row.code}): ${err?.message || "refused"}`);
      }
    }
    setBusy(false);
    setReport({ saved: saved.length, failed });
    setPreview(null);
  }

  return (
    <section className={card} data-testid="jp-tax-profile-import">
      <h3 className="text-[14px] font-semibold text-foreground">Worker tax profiles: import</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        Declaration class (PRIMARY 甲 / SECONDARY 乙), residency and dependants for many employees at once. Dates are YYYY-MM-DD. Every row is
        checked below before anything is saved; saved rows are drafts that a second person approves under Employee records.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={btn} onClick={() => downloadTemplate("xlsx")}><Download size={13} aria-hidden="true" /> Template (Excel)</button>
        <button type="button" className={btn} onClick={() => downloadTemplate("csv")}><Download size={13} aria-hidden="true" /> Template (CSV)</button>
        <label className={`${btn} cursor-pointer`}>
          <Upload size={13} aria-hidden="true" /> Upload file
          <input type="file" accept=".csv,.xlsx,.xls,text/csv" className="sr-only" onChange={onFile} aria-label="Upload Japan worker tax profiles file" />
        </label>
      </div>
      {preview && (
        <div className="mt-3 text-[12px]" role="status" data-testid="jp-tax-profile-preview">
          <p className="font-semibold text-foreground">{preview.rows.length} row(s) ready, {preview.errors.length} problem(s)</p>
          {preview.errors.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-danger" data-testid="jp-tax-profile-errors">{preview.errors.map((m) => <li key={m}>{m}</li>)}</ul>
          )}
          {preview.rows.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-foreground">
              {preview.rows.map((r) => (
                <li key={r.rowNumber}>{r.name} ({r.code}): {r.payload.declaration_class}, {r.payload.residency_status}, {r.payload.dependants_count} dependant(s), from {r.payload.effective_from}</li>
              ))}
            </ul>
          )}
          <div className="mt-2 flex gap-2">
            <button type="button" className={btn} disabled={busy || preview.rows.length === 0} onClick={save}>
              Save {preview.rows.length} valid row(s) as drafts
            </button>
            <button type="button" className={btn} onClick={() => setPreview(null)}>Cancel</button>
          </div>
        </div>
      )}
      {report && (
        <div className="mt-3 text-[12px]" role="status" data-testid="jp-tax-profile-report">
          <p className="font-semibold text-foreground">{report.saved} profile(s) saved as drafts. A second person must approve them before payroll uses them.</p>
          {report.failed.length > 0 && <ul className="mt-1 list-disc pl-5 text-danger">{report.failed.map((m) => <li key={m}>{m}</li>)}</ul>}
        </div>
      )}
    </section>
  );
}
