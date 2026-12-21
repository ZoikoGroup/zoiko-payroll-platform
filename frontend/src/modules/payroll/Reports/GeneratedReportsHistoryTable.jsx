import { useState, useEffect, useCallback, useMemo } from "react";
import { Download, Eye, CheckCircle2, AlertTriangle, FileArchive, FileText } from "lucide-react";
import { getGeneratedReports, downloadReportCertificatesZip } from "../../../service/payrollService";
import { downloadFormPdf, downloadGeneratedReportAs, formPdfRegion } from "./templateReportRenderer";
import { useToast } from "../ToastContext";
import { getCountryNameFromCode } from "../../../utils/currency";

// Every row's "Template Version" is read verbatim from the stored
// GeneratedReport record — never re-resolved against whatever template
// version is currently Active. A report generated against v1.2 keeps
// showing v1.2 forever, even after Super Admin publishes v1.3 (historical
// immutability — see backend generate_report_from_template's snapshot).
// country (ISO code) narrows the history to one payroll country; omitted =
// every country, with a Country column. onDownloaded(report) feeds the
// Reports page's download counter.
export default function GeneratedReportsHistoryTable({ refreshKey, onView, country, onDownloaded }) {
  const { addToast } = useToast();
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(true);
  const [downloadingId, setDownloadingId] = useState(null);
  // Client-side filters over the loaded history: form type, status, year, period, employee.
  const [filters, setFilters] = useState({ type: "", status: "", year: "", period: "", employee: "" });
  const setFilter = (key) => (e) => setFilters((f) => ({ ...f, [key]: e.target.value }));
  const employeeNameOf = (r) => r.renderedData?.employees?.length === 1 ? r.renderedData.employees[0].employeeName : "";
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

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getGeneratedReports(country ? { country } : {});
      setReports(Array.isArray(data) ? data : []);
    } finally {
      setLoading(false);
    }
  }, [country]);

  useEffect(() => { load(); }, [load, refreshKey]);

  async function handleDownload(report, format) {
    setDownloadingId(`${report.id}-${format}`);
    try {
      downloadGeneratedReportAs(report, format);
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

  if (loading) {
    return <p className="py-8 text-center text-[13px] text-foreground-disabled">Loading generated reports…</p>;
  }

  if (reports.length === 0) {
    return (
      <div className="py-12 text-center">
        <p className="text-[15px] font-bold text-foreground">
          No reports generated yet{country ? ` for ${getCountryNameFromCode(country) || country}` : ""}
        </p>
        <p className="text-[13px] text-foreground-muted mt-1">Generate a statutory form from its tab above to produce your first report.</p>
      </div>
    );
  }

  const filterClass = "rounded-[10px] border border-border bg-background px-2.5 py-1.5 text-[12px] text-foreground";
  return (
    <div className="overflow-x-auto">
      <div className="mb-3 flex flex-wrap gap-2" data-testid="report-history-filters">
        {[["type", "All forms"], ["status", "All statuses"], ["year", "All years"], ["period", "All periods"]].map(([key, label]) => (
          <select key={key} className={filterClass} value={filters[key]} onChange={setFilter(key)}>
            <option value="">{label}</option>
            {options[key].map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
        ))}
        <input className={filterClass} placeholder="Employee name" value={filters.employee} onChange={setFilter("employee")} />
      </div>
      {shown.length === 0 && <p className="py-6 text-center text-[13px] text-foreground-muted">No reports match these filters.</p>}
      <table className="w-full text-[13px]">
        <thead>
          <tr className="border-b border-border">
            <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Report</th>
            {!country && <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Country</th>}
            <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Year</th>
            <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Period</th>
            <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Template Version</th>
            <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Status</th>
            <th className="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Reconciliation</th>
            <th className="px-4 py-3" />
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {shown.map((r) => {
            const reconciled = r.reconciliation?.status === "MATCH";
            return (
              <tr key={r.id} className="hover:bg-background dark:hover:bg-surface-muted transition-colors duration-150">
                <td className="px-4 py-3 font-semibold text-foreground">
                  {r.reportType}
                  {employeeNameOf(r) && <span className="block text-[11px] font-normal text-foreground-muted">{employeeNameOf(r)}</span>}
                </td>
                {!country && (
                  <td className="px-4 py-3 text-foreground-muted">{getCountryNameFromCode(r.jurisdictionCountry) || r.jurisdictionCountry || "—"}</td>
                )}
                <td className="px-4 py-3 text-foreground-muted">{r.reportingYear || "—"}</td>
                <td className="px-4 py-3 text-foreground-muted">{r.reportingPeriod || "—"}</td>
                <td className="px-4 py-3 text-foreground-muted">v{r.templateVersion}</td>
                <td className="px-4 py-3">
                  <span className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-[11px] font-bold ${
                    r.status === "Generated" ? "bg-info/10 text-info" : r.status === "Void" ? "bg-error/10 text-error" : "bg-surface-muted text-foreground-muted"
                  }`}>
                    {r.status}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <span className={`flex items-center gap-1 text-[12px] font-semibold ${reconciled ? "text-success" : "text-warning"}`}>
                    {reconciled ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
                    {r.reconciliation?.status || "N/A"}
                  </span>
                </td>
                <td className="px-4 py-3">
                  <div className="flex items-center justify-end gap-1.5">
                    <button onClick={() => onView?.(r)} title="View" className="rounded-[10px] border border-border p-2 text-foreground-secondary hover:bg-surface-muted">
                      <Eye size={13} />
                    </button>
                    {formPdfRegion(r) ? (
                      <button
                        onClick={() => handleDownloadFormPdf(r)} disabled={downloadingId === `${r.id}-form`}
                        title="Download the form PDF" data-testid="history-form-pdf"
                        className="rounded-[10px] border border-border p-2 text-foreground-secondary hover:bg-surface-muted disabled:opacity-50"
                      >
                        <FileText size={13} />
                      </button>
                    ) : r.documentScope === "PER_EMPLOYEE" ? (
                      <button
                        onClick={() => handleDownloadCertificates(r)} disabled={downloadingId === `${r.id}-zip`}
                        title="Download all employee certificates (ZIP)" className="rounded-[10px] border border-border p-2 text-foreground-secondary hover:bg-surface-muted disabled:opacity-50"
                      >
                        <FileArchive size={13} />
                      </button>
                    ) : (
                      <button
                        onClick={() => handleDownload(r, "pdf")} disabled={downloadingId === `${r.id}-pdf`}
                        title="Download PDF" className="rounded-[10px] border border-border p-2 text-foreground-secondary hover:bg-surface-muted disabled:opacity-50"
                      >
                        <Download size={13} />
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
  );
}
