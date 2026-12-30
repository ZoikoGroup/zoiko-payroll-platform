import { useState, useMemo } from "react";
import { Download, Eye, CheckCircle2, AlertTriangle, FileArchive, FileText, Ban } from "lucide-react";
import { downloadReportCertificatesZip, voidGeneratedReport } from "../../../service/payrollService";
import { downloadFormPdf, downloadGeneratedReportAs, formPdfRegion } from "./templateReportRenderer";
import { useToast } from "../ToastContext";
import { useAuth } from "../../../context/AuthContext";
import { canOperatePayroll } from "../PayRollRuns/runWorkflow";
import ConfirmDialog from "../../../components/ConfirmDialog";
import StatusPill from "../../../components/StatusPill";
import { getCountryNameFromCode } from "../../../utils/currency";
import { toEmployeeCountryCode } from "../EntitledCountriesContext";
import { EmptyLine, LoadGate, formatDateTimeShort } from "./reportsUi";

// Every row's "Template Version" is read verbatim from the stored
// GeneratedReport record — never re-resolved against whatever template
// version is currently Active. A report generated against v1.2 keeps
// showing v1.2 forever, even after Super Admin publishes v1.3 (historical
// immutability — see backend generate_report_from_template's snapshot).
// `reports` is already narrowed to the page's country scope; `state` is the
// page's load state (loading / error / reload) for the same list.
// onDownloaded(report) feeds the Reports page's download counter.
export default function GeneratedReportsHistoryTable({ state, reports, showCountry, countryName, formNames = {}, onView, onDownloaded }) {
  const { addToast } = useToast();
  const { role } = useAuth();
  const canVoid = canOperatePayroll(role);
  const [downloadingId, setDownloadingId] = useState(null);
  const [voiding, setVoiding] = useState(null);
  const [voidBusy, setVoidBusy] = useState(false);
  // Client-side filters over the loaded history: form type, status, year, period, employee.
  const [filters, setFilters] = useState({ type: "", status: "", year: "", period: "", employee: "" });
  const setFilter = (key) => (e) => setFilters((f) => ({ ...f, [key]: e.target.value }));
  const employeeNameOf = (r) => r.renderedData?.employees?.length === 1 ? r.renderedData.employees[0].employeeName : "";
  const formName = (r) => formNames[`${toEmployeeCountryCode(r.jurisdictionCountry)}|${r.reportType}`] || r.reportType;
  const options = useMemo(() => {
    const uniq = (pick) => [...new Set(reports.map(pick).filter(Boolean))].sort();
    return {
      type: uniq((r) => r.reportType), status: uniq((r) => r.status),
      year: uniq((r) => r.reportingYear), period: uniq((r) => r.reportingPeriod),
    };
  }, [reports]);
  const shown = useMemo(() => reports.filter((r) =>
    (!filters.type || r.reportType === filters.type)
    && (!filters.status || r.status === filters.status)
    && (!filters.year || r.reportingYear === filters.year)
    && (!filters.period || r.reportingPeriod === filters.period)
    && (!filters.employee || (employeeNameOf(r) || "").toLowerCase().includes(filters.employee.toLowerCase()))
  ), [reports, filters]);

  async function handleDownload(report, format) {
    setDownloadingId(`${report.id}-${format}`);
    try {
      await downloadGeneratedReportAs(report, format);   // PDF / Excel load on demand: a failure must reach the toast
      onDownloaded?.(report);
    } catch (err) {
      addToast?.(err?.message || "Failed to download report.", "error");
    } finally {
      setDownloadingId(null);
    }
  }

  // India / UK / Canada forms: the backend's form-style PDF (one employee
  // per report for the per-employee forms, so never a ZIP).
  async function handleDownloadFormPdf(report) {
    setDownloadingId(`${report.id}-form`);
    try {
      await downloadFormPdf(report);
      onDownloaded?.(report);
    } catch (err) {
      addToast?.(err?.message || "Failed to download the form PDF.", "error");
    } finally {
      setDownloadingId(null);
    }
  }

  // PER_EMPLOYEE reports (Form 130/P60-style certificates) have no
  // meaningful single-file table export — each employee gets their own
  // document, so "download" means every employee's certificate as one ZIP.
  async function handleDownloadCertificates(report) {
    setDownloadingId(`${report.id}-zip`);
    try {
      await downloadReportCertificatesZip(report.id);
      onDownloaded?.(report);
    } catch {
      addToast?.("Failed to download certificates.", "error");
    } finally {
      setDownloadingId(null);
    }
  }

  async function handleVoid(reason) {
    setVoidBusy(true);
    try {
      await voidGeneratedReport(voiding.id, reason);
      addToast?.(`${formName(voiding)} voided. It stays in the history.`, "success");
      setVoiding(null);
      state.reload();
    } catch (err) {
      addToast?.(err?.message || "The report could not be voided.", "error");
    } finally {
      setVoidBusy(false);
    }
  }

  const filterClass = "rounded-[10px] border border-border bg-background px-2.5 py-1.5 text-[12px] text-foreground";
  const filterLabels = { type: "Form", status: "Status", year: "Year", period: "Period" };
  const iconButton = "rounded-[10px] border border-border p-2 text-foreground-secondary hover:bg-surface-muted disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40";
  return (
    <LoadGate state={state} loadingText="Loading generated reports…">
      {reports.length === 0 ? (
        <div className="py-10 text-center">
          <p className="text-[15px] font-bold text-foreground">No reports generated yet for {countryName}</p>
          <p className="text-[13px] text-foreground-muted mt-1">Open a statutory form from the list to generate your first report.</p>
        </div>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap gap-2" data-testid="report-history-filters">
            {Object.entries(filterLabels).map(([key, label]) => (
              <select key={key} aria-label={`Filter by ${label.toLowerCase()}`} className={filterClass} value={filters[key]} onChange={setFilter(key)}>
                <option value="">All {label === "Status" ? "statuses" : `${label.toLowerCase()}s`}</option>
                {options[key].map((v) => <option key={v} value={v}>{key === "type" ? (formNames[`${toEmployeeCountryCode(reports.find((r) => r.reportType === v)?.jurisdictionCountry)}|${v}`] || v) : v}</option>)}
              </select>
            ))}
            <input type="search" aria-label="Filter by employee name" className={filterClass} placeholder="Employee name" value={filters.employee} onChange={setFilter("employee")} />
          </div>
          {shown.length === 0 ? <EmptyLine>No reports match these filters.</EmptyLine> : (
            <div className="overflow-x-auto">
              <table className="w-full text-[13px]">
                <thead>
                  <tr className="border-b border-border">
                    {["Report", ...(showCountry ? ["Country"] : []), "Year", "Period", "Generated", "Template", "Status", "Reconciliation"].map((h) => (
                      <th key={h} scope="col" className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted whitespace-nowrap">{h}</th>
                    ))}
                    <th scope="col" className="px-4 py-3"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {shown.map((r) => {
                    const reconciled = r.reconciliation?.status === "MATCH";
                    const hasReconciliation = Boolean(r.reconciliation?.status);
                    const name = formName(r);
                    return (
                      <tr key={r.id} className="hover:bg-background dark:hover:bg-surface-muted transition-colors duration-150">
                        <td className="px-4 py-3 font-semibold text-foreground">
                          {name}
                          {employeeNameOf(r) && <span className="block text-[11px] font-normal text-foreground-muted">{employeeNameOf(r)}</span>}
                        </td>
                        {showCountry && (
                          <td className="px-4 py-3 text-foreground-muted">{getCountryNameFromCode(r.jurisdictionCountry) || r.jurisdictionCountry || "—"}</td>
                        )}
                        <td className="px-4 py-3 text-foreground-muted">{r.reportingYear || "—"}</td>
                        <td className="px-4 py-3 text-foreground-muted">{r.reportingPeriod || "—"}</td>
                        <td className="px-4 py-3 text-foreground-muted whitespace-nowrap">{formatDateTimeShort(r.generatedAt)}</td>
                        <td className="px-4 py-3 text-foreground-muted">v{r.templateVersion}</td>
                        <td className="px-4 py-3">
                          <StatusPill status={r.status === "Void" ? "rejected" : "active"} label={r.status} />
                        </td>
                        <td className="px-4 py-3">
                          <span className={`flex items-center gap-1 text-[12px] font-semibold ${!hasReconciliation ? "text-foreground-muted" : reconciled ? "text-success" : "text-warning"}`}>
                            {hasReconciliation && (reconciled ? <CheckCircle2 size={12} aria-hidden="true" /> : <AlertTriangle size={12} aria-hidden="true" />)}
                            {hasReconciliation ? (reconciled ? "Matches payroll" : "Needs attention") : "Not applicable"}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1.5">
                            <button type="button" onClick={() => onView?.(r)} aria-label={`View ${name}`} title="View" className={iconButton}>
                              <Eye size={13} aria-hidden="true" />
                            </button>
                            {formPdfRegion(r) ? (
                              <button
                                type="button" onClick={() => handleDownloadFormPdf(r)} disabled={downloadingId === `${r.id}-form`}
                                aria-label={`Download the ${name} form PDF`} title="Download the form PDF" data-testid="history-form-pdf" className={iconButton}
                              >
                                <FileText size={13} aria-hidden="true" />
                              </button>
                            ) : r.documentScope === "PER_EMPLOYEE" ? (
                              <button
                                type="button" onClick={() => handleDownloadCertificates(r)} disabled={downloadingId === `${r.id}-zip`}
                                aria-label={`Download all ${name} certificates (ZIP)`} title="Download all employee certificates (ZIP)" className={iconButton}
                              >
                                <FileArchive size={13} aria-hidden="true" />
                              </button>
                            ) : (
                              <button
                                type="button" onClick={() => handleDownload(r, "pdf")} disabled={downloadingId === `${r.id}-pdf`}
                                aria-label={`Download ${name} as PDF`} title="Download PDF" className={iconButton}
                              >
                                <Download size={13} aria-hidden="true" />
                              </button>
                            )}
                            {canVoid && r.status !== "Void" && (
                              <button type="button" onClick={() => setVoiding(r)} aria-label={`Void ${name}`} title="Void"
                                className={`${iconButton} hover:text-error`}>
                                <Ban size={13} aria-hidden="true" />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {voiding && (
        <ConfirmDialog
          title={`Void ${formName(voiding)}?`}
          message="The report stays in the history marked Void, with your reason. Generate it again if it is still needed."
          confirmLabel="Void report"
          reason
          reasonLabel="Why is it being voided?"
          busy={voidBusy}
          onConfirm={handleVoid}
          onClose={() => setVoiding(null)}
        />
      )}
    </LoadGate>
  );
}
