import { useState } from "react";
import * as XLSX from "xlsx";
import { Download, Upload } from "lucide-react";
import { approveJpTaxProfile, createJpTaxProfile, getEmployees } from "../../../service/payrollService";
import { card, useLoad } from "../../../components/jurisdiction/japan/jpFormat";
import Modal from "../../../components/Modal";
import { btn } from "../../../components/jurisdiction/japan/JPRecordSection";
import { csvToAoa } from "../EmployerStatutory/pasImport";
import { japanEmployees, jpTemplateAoa, parseJpTaxProfileAoa } from "./jpTaxProfileImport";

const loadJapanEmployees = async () => japanEmployees(await getEmployees({}, { throwOnError: true }));

// Japan worker tax profiles in bulk (declaration class, residency, dependants). Every row is checked and shown BEFORE anything is saved; rows are
// then saved as DRAFT profiles, and a second person approves each one (the existing Employee records section) before payroll reads it.
export default function JPTaxProfileImportPanel() {
  // useLoad returns [data, error, loading, reload] (an array): destructuring it as an object left `employees` undefined and the template empty.
  const [employees, employeesError, employeesLoading] = useLoad(loadJapanEmployees);
  const [preview, setPreview] = useState(null);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState(false);
  const [checked, setChecked] = useState(false);

  function downloadTemplate(kind) {
    if (employeesLoading || employeesError || !employees) return;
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
    const ids = [];
    const failed = [];
    for (const row of preview.rows) {
      try {
        const res = await createJpTaxProfile(row.employeeId, row.payload);
        const id = res?.data?.id ?? res?.id;
        if (id != null) ids.push({ id, label: `${row.name} (${row.code})` });
        saved.push(row.rowNumber);
      } catch (err) {
        failed.push(`Row ${row.rowNumber} (${row.code}): ${err?.message || "refused"}`);
      }
    }
    setBusy(false);
    setReport({ saved: saved.length, failed, ids });
    setPreview(null);
  }

  // "Approve all N": after the row-by-row check and save. The person importing may be approving their own rows: the confirmation is required and
  // the server records SELF_APPROVED for each (a different approver is recorded as SECOND_USER).
  async function approveAll() {
    setBusy(true);
    const failed = [];
    let approved = 0;
    for (const item of report.ids) {
      try {
        await approveJpTaxProfile(item.id, true);
        approved += 1;
      } catch (err) {
        failed.push(`${item.label}: ${err?.response?.data?.detail || err?.message || "refused"}`);
      }
    }
    setBusy(false);
    setDialog(false);
    setReport({ ...report, ids: [], approved, approveFailed: failed });
  }

  return (
    <section className={card} data-testid="jp-tax-profile-import">
      <h3 className="text-[14px] font-semibold text-foreground">Worker tax profiles: import</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        Declaration class (PRIMARY 甲 / SECONDARY 乙), residency and dependants for many employees at once. Dates are YYYY-MM-DD. Every row is
        checked below before anything is saved; saved rows are drafts. You can approve them all right after saving (you confirm first), or approve them one by one under Employee records.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={btn} disabled={employeesLoading || !employees} onClick={() => downloadTemplate("xlsx")}><Download size={13} aria-hidden="true" /> Template (Excel)</button>
        <button type="button" className={btn} disabled={employeesLoading || !employees} onClick={() => downloadTemplate("csv")}><Download size={13} aria-hidden="true" /> Template (CSV)</button>
        <label className={`${btn} cursor-pointer`}>
          <Upload size={13} aria-hidden="true" /> Upload file
          <input type="file" accept=".csv,.xlsx,.xls,text/csv" className="sr-only" onChange={onFile} aria-label="Upload Japan worker tax profiles file" />
        </label>
      </div>
      {employeesError && <p role="alert" className="mt-2 text-[12px] text-error">Could not load your employees, so the template cannot be pre-filled: {employeesError}</p>}
      {employees && !employeesLoading && <p className="mt-2 text-[12px] text-foreground-muted" data-testid="jp-template-count">The template lists {employees.length} Japan employee(s).</p>}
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
          <p className="font-semibold text-foreground">{report.saved} profile(s) saved as drafts. They count for payroll once approved.</p>
          {report.failed.length > 0 && <ul className="mt-1 list-disc pl-5 text-danger">{report.failed.map((m) => <li key={m}>{m}</li>)}</ul>}
          {report.ids?.length > 0 && (
            <button type="button" className={`${btn} mt-2`} disabled={busy} data-testid="jp-approve-all" onClick={() => { setChecked(false); setDialog(true); }}>
              Approve all {report.ids.length}
            </button>
          )}
          {report.approved != null && <p className="mt-1 font-semibold text-foreground">{report.approved} profile(s) approved (recorded as self-approved where you entered them).</p>}
          {report.approveFailed?.length > 0 && <ul className="mt-1 list-disc pl-5 text-danger">{report.approveFailed.map((m) => <li key={m}>{m}</li>)}</ul>}
        </div>
      )}
      {dialog && (
        <Modal title={`Approve all ${report?.ids?.length} profiles?`} onClose={() => setDialog(false)}>
          <div className="space-y-3" data-testid="jp-approve-all-dialog">
            <p className="text-[13px] text-foreground">
              You created these profiles. Approve them yourself? Each approval is recorded in the audit trail with your name, the time and SELF-APPROVED.
            </p>
            <label className="flex items-start gap-2 text-[13px] text-foreground">
              <input type="checkbox" className="mt-0.5" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
              <span>I have checked these profiles against the employees&apos; declarations.</span>
            </label>
            <div className="flex justify-end gap-2">
              <button type="button" className={btn} onClick={() => setDialog(false)}>Cancel</button>
              <button type="button" className={btn} disabled={!checked || busy} onClick={approveAll}>Approve all</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}
