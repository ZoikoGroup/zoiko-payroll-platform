import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Activity, Download, FileSpreadsheet, FileText, GitCompare, Lock, Settings2, SlidersHorizontal,
} from "lucide-react";
import { REPORT_SUBS } from "./payslipTabs";
import { downloadReport, getPayrollReports, getRecentActivity, listPayslips } from "../../../../service/payrollService";
import { exportToCsv, exportToExcel, exportToPdf } from "../../../../utils/exportTable";
import { useToast } from "../../ToastContext";
import { btnGhost, cardCls, EmptyRow, NotYetAvailable, SectionHeader, selectCls, SubTabs } from "../PayslipsUi";

// Reports, history & settings. Reports here come from data that exists
// today (payroll runs' payroll register, the payslip list); settings are shown
// as they really are, with a link to where each is changed.
export default function ReportsSettingsTab({ sub, onSub, data }) {
  return (
    <div className="space-y-4">
      <SubTabs tabs={REPORT_SUBS} active={sub} onChange={onSub} label="Reports, history and settings sections" />
      {sub === "reports" && <ReportsPanel data={data} />}
      {sub === "revisions" && (
        <NotYetAvailable icon={GitCompare} title="Revision history" phase={6}>
          Original and revised payslips with revision number, previous and revised salary, difference, reason, creator,
          approver and date. Published payslips are never overwritten — a correction will always be a new, linked payslip.
        </NotYetAvailable>
      )}
      {sub === "audit" && <AuditPanel />}
      {sub === "general" && <GeneralSettings data={data} />}
      {sub === "generation" && <GenerationSettings />}
      {sub === "security" && <SecurityPanel />}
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
      if (kind === "xlsx") exportToExcel(columns, rows, `${name}.xlsx`, "Payslips");
      if (kind === "pdf") exportToPdf("Payslip register", columns, rows, `${name}.pdf`);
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

function AuditPanel() {
  const [rows, setRows] = useState(null);
  useEffect(() => { getRecentActivity().then(setRows).catch(() => setRows([])); }, []);
  return (
    <div className={`${cardCls} p-5 space-y-3`}>
      <SectionHeader icon={Activity} title="Audit logs"
        description="Payroll activity recorded today (runs created and advanced, blocked or partial payslips). A per-payslip audit of viewing, downloading, emailing, approval, revisions, template and settings changes arrives in phase 8." />
      {rows === null ? <EmptyRow title="Loading…" /> : rows.length === 0 ? (
        <EmptyRow icon={Activity} title="No activity recorded yet" />
      ) : (
        <div className="divide-y divide-border/50 rounded-[12px] border border-border">
          {rows.map((a, i) => (
            <div key={a.id || i} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[12px]">
              <span className="text-foreground">{a.description || a.message || a.action}</span>
              <span className="text-foreground-muted">{a.user || a.actor || ""} {a.time || a.createdAt || a.timestamp || ""}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function SettingRow({ label, value, where }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2 px-4 py-3 text-[12px]">
      <span className="font-semibold text-foreground">{label}</span>
      <span className="max-w-lg text-right text-foreground-muted">{value}{where && <span className="block text-[11px]">{where}</span>}</span>
    </div>
  );
}

function GeneralSettings({ data }) {
  const navigate = useNavigate();
  const sample = data.sampleNumber;
  return (
    <div className={`${cardCls} p-5 space-y-3`}>
      <SectionHeader icon={Settings2} title="General settings"
        description="How payslips are numbered, formatted and issued today. Editable payslip settings (date format, document options, automatic publishing) arrive in phase 8.">
        <button type="button" className={btnGhost} onClick={() => navigate("/payroll/policy")}><Settings2 size={12} /> Policy</button>
      </SectionHeader>
      <div className="divide-y divide-border/50 rounded-[12px] border border-border">
        <SettingRow label="Default template" value="Per country under Templates & Compliance › Jurisdiction mapping; otherwise the standard statutory payslip." />
        <SettingRow label="Payslip numbering" value={`Organisation code + PSL + year-month + 5-digit sequence${sample ? ` (e.g. ${sample})` : ""}`} where="Fixed format, unique per organisation." />
        <SettingRow label="Currency formatting" value="Each payslip in its own country's currency." />
        <SettingRow label="Document format" value="PDF (A4)." />
        <SettingRow label="Automatic generation" value="Payslips are generated from a payroll run (Payroll Runs)." />
        <SettingRow label="Automatic publishing" value="A payslip is published when its run is marked Paid." />
      </div>
    </div>
  );
}

function GenerationSettings() {
  return (
    <div className={`${cardCls} p-5 space-y-3`}>
      <SectionHeader icon={SlidersHorizontal} title="Generation & distribution settings" description="Rules that apply today, enforced by the server." />
      <div className="divide-y divide-border/50 rounded-[12px] border border-border">
        <SettingRow label="Duplicate prevention" value="Always on: one payslip per employee per run; re-generation skips existing payslips." />
        <SettingRow label="Payroll finalisation" value="Payslips come only from a payroll run's own calculation; they are never recalculated in Payslips." />
        <SettingRow label="Attendance requirement" value="Policy › Attendance (runs are blocked until attendance is complete, unless overridden with a reason)." />
        <SettingRow label="Approval" value="Run workflow Draft → Review → Approved → Authorized → Paid." where="Return-to-Draft with reason and approval history: phase 3." />
        <SettingRow label="Email" value="Policy › Email settings (sender, custom SMTP, notify on payslip ready)." />
        <SettingRow label="Retry policy" value="Each email is attempted up to 3 times automatically." where="Manual retry of failed emails: phase 4." />
        <SettingRow label="Secure download link expiry" value="Not applicable yet — employee links arrive in phase 5." />
      </div>
    </div>
  );
}

function SecurityPanel() {
  return (
    <div className={`${cardCls} p-5 space-y-3`}>
      <SectionHeader icon={Lock} title="Security & access" description="Who can do what with payslips, as enforced by the server's access policy." />
      <div className="divide-y divide-border/50 rounded-[12px] border border-border">
        <SettingRow label="View payslips" value="Organization admin, payroll admin; a temporary support user with a live grant (read only)." />
        <SettingRow label="Download PDFs" value="Organization admin, payroll admin." />
        <SettingRow label="Delete" value="Organization admin, payroll admin — Draft runs only." />
        <SettingRow label="Templates" value="Organization admin, payroll admin; read-only workspaces cannot change them." />
        <SettingRow label="Tenant isolation" value="Every request is limited to your organisation (from your sign-in), enforced again by the database (row-level security)." />
        <SettingRow label="Employee-level access" value="Employees have no login; employee links (one employee, own payslips only) arrive in phase 5." />
        <SettingRow label="Audit" value="Download audit exists for countries with a retention module (Hong Kong); all-country audit arrives in phase 8." />
        <SettingRow label="Document retention" value="Per-country retention policies where the country requires them." />
      </div>
    </div>
  );
}
