import { useEffect, useState } from "react";
import {
  Download, FileSpreadsheet, FileText,
} from "lucide-react";
import { REPORT_SUBS } from "./payslipTabs";
import PayslipReportsPanel from "./PayslipReportsPanel";
import RevisionHistoryPanel from "./RevisionHistoryPanel";
import { AuditLogPanel, GeneralSettingsPanel, GenerationSettingsPanel, SecurityAccessPanel } from "./PayslipSettingsPanels";
import { downloadReport, getPayrollReports, listPayslips } from "../../../../service/payrollService";
import { exportToCsv, exportToExcel, exportToPdf } from "../../../../utils/exportTable";
import { useToast } from "../../ToastContext";
import { btnGhost, cardCls, EmptyRow, SectionHeader, selectCls, SubTabs } from "../PayslipsUi";

// Reports, history & settings. Reports here come from data that exists
// today (payroll runs' payroll register, the payslip list); settings are shown
// as they really are, with a link to where each is changed.
export default function ReportsSettingsTab({ sub, onSub, data, onView }) {
  return (
    <div className="space-y-4">
      <SubTabs tabs={REPORT_SUBS} active={sub} onChange={onSub} label="Reports, history and settings sections" />
      {sub === "reports" && (
        <>
          <PayslipReportsPanel data={data} />
          <ReportsPanel data={data} />
        </>
      )}
      {sub === "revisions" && <RevisionHistoryPanel onView={onView} />}
      {sub === "audit" && <AuditLogPanel />}
      {sub === "general" && <GeneralSettingsPanel sample={data.sampleNumber} />}
      {sub === "generation" && <GenerationSettingsPanel />}
      {sub === "security" && <SecurityAccessPanel />}
    </div>
  );
}

const REGISTER_COLUMNS = (currencyOf) => [
  { key: "payslipNumber", label: "Payslip ID", accessor: (p) => p.payslipNumber || p.id },
  { key: "employeeId", label: "Employee ID" },
  { key: "employee", label: "Employee" },
  { key: "department", label: "Department" },
  { key: "country", label: "Jurisdiction" },
  { key: "period", label: "Pay period" },
  { key: "payDate", label: "Pay date" },
  { key: "salary", label: "Gross", accessor: (p) => Number(p.salary || 0).toFixed(2) },
  { key: "totalDeductions", label: "Deductions", accessor: (p) => Number(p.totalDeductions || 0).toFixed(2) },
  { key: "netPay", label: "Net pay", accessor: (p) => Number(p.netPay || 0).toFixed(2) },
  { key: "currency", label: "Currency", accessor: (p) => currencyOf(p) },
  { key: "lifecycleStatus", label: "Status", accessor: (p) => p.lifecycleStatus || p.status },
];

function ReportsPanel({ data }) {
  const { addToast } = useToast();
  const [runReports, setRunReports] = useState(null);
  const [period, setPeriod] = useState("");
  const [exporting, setExporting] = useState(null);
  const { currencyOf, facets = {} } = data;

  useEffect(() => { getPayrollReports().then(setRunReports).catch(() => setRunReports([])); }, []);

  const periods = facets.periods || [];
  const name = `payslip-register${period ? `-${period.replace(/\s+/g, "-")}` : ""}`;
  const columns = REGISTER_COLUMNS(currencyOf);

  // The register is built from the server's payslips for the chosen period
  // at the moment of export (status included), never from a stale copy.
  async function exportRegister(kind) {
    setExporting(kind);
    try {
      const rows = await listPayslips(period ? { period } : {});
      if (!rows.length) { addToast?.("No payslips for this period.", "info"); return; }
      if (kind === "csv") exportToCsv(columns, rows, `${name}.csv`);
      if (kind === "xlsx") await exportToExcel(columns, rows, `${name}.xlsx`, "Payslips");
      if (kind === "pdf") await exportToPdf("Payslip register", columns, rows, `${name}.pdf`);
    } catch (err) {
      addToast?.(err.message || "The register could not be exported.", "error");
    } finally {
      setExporting(null);
    }
  }

  async function download(id, format) {
    try { await downloadReport(id, format); } catch (err) { addToast?.(err.message || "Download failed.", "error"); }
  }

  return (
    <div className="space-y-4">
      <div className={`${cardCls} p-5 space-y-3`}>
        <SectionHeader icon={FileSpreadsheet} title="Payslip register"
          description="Every payslip with gross, deductions and net in its own currency. Choose a pay period for the monthly register, or export all.">
          <select aria-label="Pay period" value={period} onChange={(e) => setPeriod(e.target.value)} className={selectCls}>
            <option value="">All periods</option>
            {periods.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </SectionHeader>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={btnGhost} disabled={!!exporting} onClick={() => exportRegister("csv")}><Download size={12} /> {exporting === "csv" ? "Exporting…" : "CSV"}</button>
          <button type="button" className={btnGhost} disabled={!!exporting} onClick={() => exportRegister("xlsx")}><Download size={12} /> {exporting === "xlsx" ? "Exporting…" : "Excel"}</button>
          <button type="button" className={btnGhost} disabled={!!exporting} onClick={() => exportRegister("pdf")}><Download size={12} /> {exporting === "pdf" ? "Exporting…" : "PDF"}</button>
        </div>
      </div>

      <div className={`${cardCls} p-5 space-y-3`}>
        <SectionHeader icon={FileText} title="Payroll register by run"
          description="The existing per-run payroll register (all non-Draft runs), with totals per country." />
        {runReports === null ? <EmptyRow title="Loading…" /> : runReports.length === 0 ? (
          <EmptyRow icon={FileText} title="No payroll registers yet" text="A register appears once a run leaves Draft." />
        ) : (
          <div className="divide-y divide-border/50 rounded-[12px] border border-border">
            {runReports.map((r) => (
              <div key={r.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[12px]">
                <span className="font-semibold text-foreground">{r.name || r.title || `Report ${r.id}`}</span>
                <span className="flex gap-2">
                  <button type="button" className={btnGhost} onClick={() => download(r.id, "pdf")}><Download size={12} /> PDF</button>
                  <button type="button" className={btnGhost} onClick={() => download(r.id, "csv")}><Download size={12} /> CSV</button>
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="rounded-[12px] border border-dashed border-border p-4 text-[12px] text-foreground-muted">
        <p className="font-semibold text-foreground">Planned report set (phase 7)</p>
        Employee-wise, department-wise, annual salary statement, gross-to-net, distribution, failed distribution, revision and
        jurisdiction-wise reports, plus a ZIP of selected payslips. Statutory reports per country stay under Reports.
      </div>
    </div>
  );
}
