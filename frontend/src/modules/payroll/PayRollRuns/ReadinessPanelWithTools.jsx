import { useState } from "react";
import { useNavigate } from "react-router-dom";
import * as XLSX from "xlsx";
import { Upload } from "lucide-react";
import PayrollReadinessPanel from "./PayrollReadinessPanel";
import ReadinessBulkEditDialog from "../Payroll_Employees/ReadinessBulkEditDialog";
import EmployeeBulkImportModal from "../Payroll_Employees/EmployeeBulkImportModal";
import { applyTextFormat } from "../Payroll_Employees/employeeImportFile";
import { FILLIN_ID_HEADING, FILLIN_NAME_HEADING, FILLIN_SHEET_NAME, buildFillInAoa, buildFillInHelp, fieldHeading } from "../Payroll_Employees/fillInSheet";
import { getEmployees } from "../../../service/payrollService";

// The readiness panel plus the tools its cards open: bulk edit (a dialog), the fill-in sheet (download here, upload through the existing
// import) and the PAS import (a link). Saving refreshes the panel; recalculating the run is left to the admin (Recalculate).

function downloadFillInSheet(country, task) {
  const fields = task.fields || [];
  const aoa = buildFillInAoa(country, task.employees || [], fields);
  const ws = XLSX.utils.aoa_to_sheet(aoa);
  const headers = aoa[0];
  applyTextFormat(XLSX, ws, headers, [FILLIN_ID_HEADING, FILLIN_NAME_HEADING, ...fields.map((f) => fieldHeading(country, f))], (task.employees || []).length + 50);
  const help = XLSX.utils.json_to_sheet(buildFillInHelp(country, fields));
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, FILLIN_SHEET_NAME);
  XLSX.utils.book_append_sheet(wb, help, "Instructions");
  XLSX.writeFile(wb, `fill_in_sheet_${country}_${(task.key || "facts").replace(/[^a-z0-9]+/gi, "_")}.xlsx`);
}

export default function ReadinessPanelWithTools({ country, periodStart, periodEnd, payDate, employeeIds, onChanged, onStatus }) {
  const navigate = useNavigate();
  const [bulkTask, setBulkTask] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [downloaded, setDownloaded] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [existing, setExisting] = useState([]);

  function onAction(task, action) {
    if (action.kind === "bulk_edit") setBulkTask(task);
    else if (action.kind === "fill_sheet") { downloadFillInSheet(country, task); setDownloaded(true); }
    else if (action.path) navigate(action.path);
  }

  async function openUpload() {
    try {
      const data = await getEmployees({}, { throwOnError: true });
      setExisting(data?.items || data || []);
    } catch { setExisting([]); }
    setImportOpen(true);
  }

  function changed() {
    setRefreshKey((k) => k + 1);
    onChanged?.();
  }

  return (
    <div className="space-y-2">
      <PayrollReadinessPanel country={country} periodStart={periodStart} periodEnd={periodEnd} payDate={payDate}
        employeeIds={employeeIds} onAction={onAction} refreshKey={refreshKey} onStatus={onStatus} />
      {downloaded && (
        <div className="flex flex-wrap items-center gap-2 rounded-[12px] border border-border bg-surface-muted px-3 py-2 text-[12px]" data-testid="fillin-next-step">
          <span>Fill in the downloaded sheet, then upload it here. Only the columns in the sheet change, only for the employees it names.</span>
          <button type="button" onClick={openUpload} className="flex items-center gap-1 rounded-[10px] border border-primary/40 px-2.5 py-1 font-bold text-primary">
            <Upload size={12} aria-hidden="true" /> Upload the filled sheet
          </button>
        </div>
      )}
      {bulkTask && <ReadinessBulkEditDialog task={bulkTask} country={country} onClose={() => setBulkTask(null)} onSaved={changed} />}
      {importOpen && (
        <EmployeeBulkImportModal defaultCountryCode={country} existingEmployees={existing} onClose={() => setImportOpen(false)}
          onImported={changed} onFillInApplied={changed} />
      )}
    </div>
  );
}
