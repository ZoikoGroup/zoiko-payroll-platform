import { useState, useMemo, useEffect, useRef } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Calendar,
  Clock,
  ChevronDown,
  CheckCircle2,
  AlertTriangle,
  Info,
  RefreshCw,
  Loader2,
  Search,
} from "lucide-react";
import RunsTable from "./RunsTable";
import { withDeductionColumns } from "./reviewDeductions";
import { blockedBannerText } from "./reviewBlocked";
import ApproveRunButton from "./ApproveRunButton";
import AttendanceReadinessPanel from "./AttendanceReadinessPanel";
import ReadinessPanelWithTools from "./ReadinessPanelWithTools";
import { CALCULATION_MODE_LABELS, getContributionColumns } from "../../../service/payrollService";
import CountryTotalsTable from "../../../components/payroll/CountryTotalsTable";
import { getCurrencyForJurisdiction } from "../../../utils/currency";
import CountryFlag from "../../../components/jurisdiction/CountryFlag";

// Pay period end for a non-monthly schedule, from the period start
// ("YYYY-MM-DD"): Weekly 7 days, Bi-Weekly 14, Semi-Monthly the 15th or the
// last day of the month. The backend refuses any other length, because a
// Weekly run pays CTC / 52 for exactly one week. Monthly is left as typed.
const pad2 = (n) => String(n).padStart(2, "0");
const isoDate = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
function scheduleEndFor(schedule, periodStart) {
  if (!periodStart) return null;
  const [y, m, d] = periodStart.split("-").map(Number);
  if (!y || !m || !d) return null;
  if (schedule === "Weekly" || schedule === "Bi-Weekly") {
    return isoDate(new Date(y, m - 1, d + (schedule === "Weekly" ? 6 : 13)));
  }
  if (schedule === "Semi-Monthly") {
    return d <= 15 ? isoDate(new Date(y, m - 1, 15)) : isoDate(new Date(y, m, 0));
  }
  return null;
}
function withScheduleEnd(config) {
  const end = scheduleEndFor(config.schedule, config.periodStart);
  return end ? { ...config, periodEnd: end } : config;
}
const SCHEDULE_HINTS = {
  Weekly: "Pays CTC ÷ 52 for one 7-day period.",
  "Bi-Weekly": "Pays CTC ÷ 26 for one 14-day period.",
  "Semi-Monthly": "Pays CTC ÷ 24 for the 1st–15th or the 16th–month end.",
};

// Per-country preview totals (POST /runs/preview totalsByCountry) for a run
// that pays employees in more than one country — `totals` adds currencies
// together there, so only these per-country figures are shown.
function previewCountryColumns(isSimple) {
  return [
    { key: "count", label: "Employees" },
    { key: "totalGross", label: "Gross", money: true, accent: "text-primary" },
    ...(!isSimple ? [
      { key: "totalTax", label: "Taxes", money: true, accent: "text-error" },
      { key: "totalContributions", label: "Contributions", money: true, accent: "text-category-teal" },
    ] : []),
    { key: "totalNet", label: "Net Pay", money: true, accent: "text-info" },
  ];
}

function MultiCountryTotals({ totalsByCountry, isSimple }) {
  return (
    <div className="space-y-2">
      <p className="text-[12px] text-foreground-muted">
        This run pays employees in {totalsByCountry.length} countries — each total is in that country&apos;s own currency and they are not added together.
      </p>
      <CountryTotalsTable rows={totalsByCountry} columns={previewCountryColumns(isSimple)} />
    </div>
  );
}

// --- Employees the server preview will leave out ---------------------------
// POST /runs/preview only calculates Active employees whose Date of Joining is
// empty or on/before the Pay Period Start (service.preview_payroll_run).
// Singapore is the one exception: its mid-period joiners are pro-rated. The
// server drops anyone else silently, so the wizard says so here instead of
// showing an empty, unexplained preview.
const isoDay = (v) => (v ? String(v).slice(0, 10) : "");
const fmtDay = (v) => {
  const [y, m, d] = isoDay(v).split("-").map(Number);
  if (!y || !m || !d) return isoDay(v);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
};
const employeeCountry = (emp, fallback) =>
  String(emp?.countryCode || emp?.country_code || emp?.country || fallback || "").toUpperCase();

function lateJoiners(employees, selectedIds, periodStart, fallbackCountry) {
  const start = isoDay(periodStart);
  if (!start) return [];
  const selected = new Set(selectedIds.map(String));
  return employees.filter((emp) => {
    if (!selected.has(String(emp.id))) return false;
    if (employeeCountry(emp, fallbackCountry) === "SG") return false;
    const doj = isoDay(emp.dateOfJoining || emp.date_of_joining);
    return Boolean(doj) && doj > start;
  });
}

function ExcludedEmployeesAlert({ title, intro, rows, advice, severity = "warning", testId }) {
  if (!rows.length) return null;
  const isError = severity === "error";
  const tone = isError ? "border-error/30 bg-error/5" : "border-warning/30 bg-warning/5";
  const text = isError ? "text-error" : "text-warning";
  return (
    <div role="alert" data-testid={testId} className={`flex gap-3 rounded-[12px] border p-3 ${tone}`}>
      <AlertTriangle size={16} className={`mt-0.5 flex-shrink-0 ${text}`} />
      <div className="min-w-0 text-[12px] text-foreground">
        <p className={`text-[13px] font-bold ${text}`}>{title}</p>
        {intro && <p className="mt-0.5 text-foreground-secondary">{intro}</p>}
        <ul className="mt-1.5 list-disc space-y-0.5 pl-4">
          {rows.slice(0, 8).map((r) => (
            <li key={r.key}><span className="font-semibold">{r.name}</span>{r.reason ? ` — ${r.reason}` : ""}</li>
          ))}
          {rows.length > 8 && <li>…and {rows.length - 8} more</li>}
        </ul>
        {advice && <p className="mt-1.5 text-foreground-secondary">{advice}</p>}
      </div>
    </div>
  );
}

const JOINER_ADVICE =
  "Set the Pay Period Start on or after their joining date, or pay them in the next pay period.";

// Configure step: which of the org's jurisdictions this run pays. One chip per
// jurisdiction, all ticked by default; at least one must stay ticked.
function JurisdictionPicker({ jurisdiction, employeeFilterMode }) {
  const { options = [], excluded = new Set(), onChange } = jurisdiction || {};
  if (options.length < 2 || !onChange) return null;
  const selectedCount = options.filter((o) => !excluded.has(o.code)).length;
  const toggle = (code) => {
    const next = new Set(excluded);
    if (next.has(code)) next.delete(code);
    else {
      if (selectedCount <= 1) return;
      next.add(code);
    }
    onChange(next, employeeFilterMode);
  };
  return (
    <div className="rounded-[12px] border border-border p-3" data-testid="run-jurisdiction-picker">
      <label className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-2 block">Jurisdictions</label>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => {
          const checked = !excluded.has(o.code);
          const locked = checked && selectedCount <= 1;
          return (
            <label
              key={o.code}
              title={locked ? "At least one jurisdiction must be included" : undefined}
              className={`flex items-center gap-2 rounded-[10px] border px-3 py-1.5 text-[13px] transition-all duration-200 ${
                checked ? "border-primary/40 bg-primary/5 text-foreground" : "border-border bg-background text-foreground-muted"
              } ${locked ? "cursor-not-allowed" : "cursor-pointer hover:border-primary/60"}`}
            >
              <input
                type="checkbox"
                checked={checked}
                disabled={locked}
                onChange={() => toggle(o.code)}
                className="rounded border-border h-3.5 w-3.5 text-primary focus:ring-primary"
              />
              <CountryFlag code={o.code} name={o.name} size="xs" decorative />
              <span className="font-semibold">{o.name}</span>
              <span className="text-[11px] text-foreground-muted">{o.count}</span>
            </label>
          );
        })}
      </div>
      <p className="mt-2 text-[11px] text-foreground-muted">
        Only employees in the ticked jurisdictions are included. There is one run per pay period — adding another
        jurisdiction later for the same period adds its employees to that period&apos;s draft run.
      </p>
    </div>
  );
}

function Step1Configure({ config, setConfig, onNext, calculationMode, employees, jurisdiction, jurisdictionCountry, selectedEmployees, toggleEmployee, setSelectedEmployees }) {
  const isSimple = calculationMode === "simple";
  const joiners = useMemo(
    () => lateJoiners(employees, selectedEmployees, config.periodStart, jurisdictionCountry),
    [employees, selectedEmployees, config.periodStart, jurisdictionCountry],
  );
  const nobodyPayable = selectedEmployees.length > 0 && joiners.length === selectedEmployees.length;
  const allSelected = employees.length > 0 && selectedEmployees.length === employees.length;
  const [employeeFilterMode, setEmployeeFilterMode] = useState(() => (allSelected ? "all" : "individual"));
  const [employeeSearch, setEmployeeSearch] = useState("");

  const handleFilterModeChange = (mode) => {
    setEmployeeFilterMode(mode);
    if (mode === "all") {
      setSelectedEmployees(employees.map((e) => e.id));
    } else {
      setSelectedEmployees([]);
      setEmployeeSearch("");
    }
  };

  const filteredEmployees = useMemo(() => {
    const q = employeeSearch.trim().toLowerCase();
    if (!q) return employees;
    return employees.filter(
      (e) =>
        e.name?.toLowerCase().includes(q) ||
        e.employeeCode?.toLowerCase().includes(q) ||
        e.department?.toLowerCase().includes(q)
    );
  }, [employees, employeeSearch]);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-[15px] font-bold text-foreground">Configure Payroll Run</h2>
        <p className="text-[13px] text-foreground-muted mt-0.5">Set the pay period and verify parameters</p>
      </div>
      <div className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-[11px] font-bold ${
        isSimple ? "bg-warning/10 text-warning" : "bg-primary/10 text-primary"
      }`}>
        <span className={`h-1.5 w-1.5 rounded-full ${isSimple ? "bg-warning" : "bg-primary"}`} />
        Active: {CALCULATION_MODE_LABELS[calculationMode] || "Standard Payroll"}
      </div>
      <div className="grid grid-cols-2 gap-3">
        {[
          { label: "PAY PERIOD START", value: config.periodStart, key: "periodStart", icon: Calendar, type: "date" },
          { label: "PAY PERIOD END", value: config.periodEnd, key: "periodEnd", icon: Calendar, type: "date" },
          { label: "PAY DATE", value: config.payDate, key: "payDate", icon: Calendar, type: "date" },
          { label: "PAY SCHEDULE", value: config.schedule, key: "schedule", icon: Clock, type: "select", options: ["Monthly", "Bi-Weekly", "Weekly", "Semi-Monthly"] },
        ].map((field) => {
          const Icon = field.icon;
          return (
            <div key={field.key}>
              <label className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1 block">{field.label}</label>
              <div className="relative">
                <Icon size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" />
                {field.type === "select" ? (
                  <div className="relative">
                    <select value={field.value} onChange={(e) => setConfig((c) => withScheduleEnd({ ...c, [field.key]: e.target.value }))} className="w-full rounded-[12px] border border-border bg-background pl-9 pr-8 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200 appearance-none cursor-pointer">
                      {field.options.map((opt) => (<option key={opt} value={opt}>{opt}</option>))}
                    </select>
                    <ChevronDown size={13} className="absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none text-foreground-muted" />
                  </div>
                ) : (
                  <input type="date" value={field.value} onChange={(e) => setConfig((c) => (field.key === "periodStart" ? withScheduleEnd({ ...c, periodStart: e.target.value }) : { ...c, [field.key]: e.target.value }))} className="w-full rounded-[12px] border border-border bg-background pl-9 pr-3 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200" />
                )}
              </div>
              {field.key === "schedule" && SCHEDULE_HINTS[field.value] && (
                <p className="mt-1 text-[11px] text-foreground-muted">
                  {SCHEDULE_HINTS[field.value]} Not available for India, Canada and other monthly-only countries.
                </p>
              )}
            </div>
          );
        })}
      </div>
      <JurisdictionPicker jurisdiction={jurisdiction} employeeFilterMode={employeeFilterMode} />
      <div className="rounded-[12px] border border-border p-3">
        <label className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-2 block">Employee Filter</label>
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" />
            <input
              type="text"
              placeholder="Search employees by name, code, or department…"
              value={employeeSearch}
              onChange={(e) => setEmployeeSearch(e.target.value)}
              disabled={employeeFilterMode === "all"}
              className="w-full rounded-[12px] border border-border bg-background pl-9 pr-3 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200 disabled:opacity-50"
            />
          </div>
          <div className="relative sm:w-56">
            <select
              value={employeeFilterMode}
              onChange={(e) => handleFilterModeChange(e.target.value)}
              className="w-full rounded-[12px] border border-border bg-background pl-3 pr-8 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200 appearance-none cursor-pointer"
            >
              <option value="all">All Employees</option>
              <option value="individual">Individual Employees</option>
            </select>
            <ChevronDown size={13} className="absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none text-foreground-muted" />
          </div>
        </div>

        {employeeFilterMode === "individual" && (
          <div className="mt-3 max-h-56 overflow-y-auto rounded-[10px] border border-border divide-y divide-border">
            {filteredEmployees.length === 0 ? (
              <p className="p-3 text-[12px] text-foreground-muted">No employees match your search.</p>
            ) : (
              filteredEmployees.map((emp) => (
                <label key={emp.id} className="flex items-center gap-2.5 px-3 py-2 cursor-pointer hover:bg-background">
                  <input
                    type="checkbox"
                    checked={selectedEmployees.includes(emp.id)}
                    onChange={() => toggleEmployee(emp.id)}
                    className="rounded border-border h-3.5 w-3.5 text-primary focus:ring-primary"
                  />
                  <span className="text-[13px] text-foreground">{emp.name}</span>
                  {emp.department && <span className="text-[11px] text-foreground-muted">· {emp.department}</span>}
                </label>
              ))
            )}
          </div>
        )}
        <p className="mt-2 text-[11px] text-foreground-muted">
          {employeeFilterMode === "all"
            ? `All ${employees.length} active employees will be included.`
            : `${selectedEmployees.length} of ${employees.length} employees selected.`}
        </p>
      </div>
      <ExcludedEmployeesAlert
        testId="run-late-joiners-alert"
        severity={nobodyPayable ? "error" : "warning"}
        title={nobodyPayable
          ? "No selected employee can be paid for this pay period"
          : `${joiners.length} of ${selectedEmployees.length} selected employee${selectedEmployees.length === 1 ? "" : "s"} will be left out of this run`}
        intro={`They joined after the Pay Period Start (${fmtDay(config.periodStart)}). Payroll only includes employees who had joined by the first day of the period.`}
        rows={joiners.map((e) => ({ key: e.id, name: e.name || e.employeeCode, reason: `joined ${fmtDay(e.dateOfJoining || e.date_of_joining)}` }))}
        advice={JOINER_ADVICE}
      />
      <div className="flex items-center justify-between rounded-[12px] border border-warning/20 bg-warning/5 p-3">
        <div className="flex items-center gap-3">
          <Info size={15} className="text-warning" />
          <div>
            <p className="text-xs font-semibold text-warning">Pre-run Validation</p>
            <p className="text-[11px] text-warning/70">
              {isSimple
                ? "Simple mode: Net = Gross minus LOP deductions. No PF/ESI/PT/TDS."
                : "Calculations will use the server-side tax engine (preview = persisted)."}
            </p>
          </div>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full bg-primary/10 px-3 py-0.5 text-[10px] font-bold text-primary">✓ Ready</span>
      </div>
      <div className="flex justify-end">
        <button
          onClick={onNext}
          disabled={selectedEmployees.length === 0 || nobodyPayable}
          title={nobodyPayable ? "Every selected employee joined after the Pay Period Start" : undefined}
          className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50 disabled:pointer-events-none"
        >
          Calculate Payroll <ArrowRight size={14} />
        </button>
      </div>
    </div>
  );
}

function Step2Review({ config, employees, selectedEmployees, toggleEmployee, toggleAllEmployees, previewData, previewError, totals, loading, previewProgress, onNext, onBack, onRecalculate, onLoadPreview, fmtCurrency, calculationMode, jurisdictionCountry, attendance }) {
  const isSimple = calculationMode === "simple";
  // Selected employees the server preview came back without, each with the
  // reason when the wizard can tell (a joining date after the period start).
  const missingFromPreview = useMemo(() => {
    if (!previewData?.employees || loading) return [];
    const returned = new Set(previewData.employees.map((e) => String(e.employeeId)));
    const byId = new Map(employees.map((e) => [String(e.id), e]));
    const start = isoDay(config?.periodStart);
    return selectedEmployees
      .map(String)
      .filter((id) => !returned.has(id))
      .map((id) => {
        const emp = byId.get(id);
        const doj = isoDay(emp?.dateOfJoining || emp?.date_of_joining);
        const reason = doj && start && doj > start
          ? `joined ${fmtDay(doj)}, after the Pay Period Start (${fmtDay(start)})`
          : "not eligible for this period on the server (check the employee is Active and their joining date)";
        return { key: id, name: emp?.name || emp?.employeeCode || `Employee #${id}`, reason };
      });
  }, [previewData, loading, employees, selectedEmployees, config?.periodStart]);
  const noneCalculated = missingFromPreview.length > 0 && (previewData?.employees || []).length === 0;
  const totalsByCountry = useMemo(() => previewData?.totalsByCountry || [], [previewData]);
  const isMultiCountry = totalsByCountry.length > 1;
  // Each preview row is formatted in its employee's own country's currency.
  // Preview rows may not carry a country, so it falls back to the employee
  // record's country; the currency comes from the preview's totalsByCountry.
  const currencyForEmployee = useMemo(() => {
    const currencyByCountry = Object.fromEntries(
      totalsByCountry.filter((r) => r.country && r.currency).map((r) => [String(r.country).toUpperCase(), r.currency]),
    );
    const countryById = Object.fromEntries(
      employees.map((emp) => [String(emp.id), emp.countryCode || emp.country_code || emp.country]),
    );
    return (previewRow) => {
      const country = previewRow.country || previewRow.countryCode || countryById[String(previewRow.employeeId)];
      return country ? currencyByCountry[String(country).toUpperCase()] : undefined;
    };
  }, [employees, totalsByCountry]);
  // Deliberately NOT filtered down to selectedEmployees — every employee the
  // preview was run for stays visible here so unchecking someone doesn't
  // make their row vanish (which would make the checkboxes impossible to
  // use: once unchecked, there'd be no row left to re-check). Totals reflect
  // whatever set the last preview/Recalculate ran for, same as before.
  const enrichedRows = useMemo(() => {
    if (previewData?.employees) {
      return previewData.employees.map((e) => ({
        id: e.employeeId,
        name: e.employeeName,
        country: e.country || e.countryCode || jurisdictionCountry,
        department: e.department,
        attendanceStatus: e.attendanceStatus,
        monthlyGross: e.monthlyGross,
        monthlyTax: e.monthlyTax,
        federalIncomeTax: e.federalIncomeTax,
        stateIncomeTax: e.stateIncomeTax,
        monthlyContributions: e.monthlyContributions,
        monthlyNet: e.monthlyNet,
        taxSlabRate: e.taxSlabRate,
        blocked: Boolean(e.blocked),
        blockedReasonCode: e.blockedReasonCode,
        blockedReasonMessage: e.blockedReasonMessage,
        // Calculated, but with values derived because the employee record had none (e.g. Ireland's
        // emergency week / MyFutureFund status) or a check that could not run.
        warnings: Array.isArray(e.warnings) ? e.warnings : [],
        // Components skipped and set to 0 (employer-only / optional / check), each with its reason.
        skippedComponents: Array.isArray(e.skippedComponents) ? e.skippedComponents : [],
        payableDays: e.payableDays,
        totalWorkingDays: e.totalWorkingDays,
        prorated: e.prorated,
        currency: currencyForEmployee(e),
        raw: e,
        monthlyExtra: 0,
      }));
    }
    return employees.map((emp) => ({
      ...emp,
      country: emp.countryCode || emp.country_code || emp.country || jurisdictionCountry,
      currency: getCurrencyForJurisdiction(emp.countryCode || emp.country_code || emp.country || jurisdictionCountry)?.code,
      // No server preview exists (it failed or has not run): these rows are
      // NOT calculated. Never show a plausible gross = net as "Ready".
      notCalculated: true,
      monthlyGross: null,
      monthlyTax: null,
      monthlyContributions: null,
      monthlyNet: null,
      taxSlabRate: "—",
      monthlyExtra: 0,
    }));
  }, [employees, previewData, jurisdictionCountry, currencyForEmployee]);
  // QA BUG-001: every deduction the preview returns gets a column (see reviewDeductions.js), so
  // Gross - income tax - shown deductions = Net for every country, not only those with a fixed list.
  const enrichedEmployees = useMemo(
    () => withDeductionColumns(enrichedRows, jurisdictionCountry, getContributionColumns),
    [enrichedRows, jurisdictionCountry],
  );

  // Approve & Continue stays off while a SELECTED employee is blocked / not calculated. The screen already lets you
  // untick employees (they are then left out of the run), so a blocked employee can be excluded to continue.
  const selectedBlockedCount = enrichedEmployees.filter(
    (e) => (e.blocked || e.notCalculated) && selectedEmployees.includes(e.id),
  ).length;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-[15px] font-bold text-foreground">Review Calculations</h2>
          <p className="text-[13px] text-foreground-muted mt-0.5">Server-side preview — what you approve is exactly what gets persisted</p>
        </div>
        {loading && <div className="flex items-center gap-2 text-[13px] text-foreground-muted"><Loader2 size={13} className="animate-spin text-info" /> {previewProgress ? `Calculating ${previewProgress.done} of ${previewProgress.total} employees…` : "Loading..."}</div>}
      </div>

      {(() => {
        const testBanner = (previewData?.employees || []).map((e) => e.testPackBanner).find(Boolean);
        return testBanner ? (
          <div role="alert" data-testid="jp-test-pack-banner" className="rounded-[14px] bg-error px-4 py-2.5 text-[13px] font-bold text-white">
            {testBanner}
          </div>
        ) : null;
      })()}

      <ExcludedEmployeesAlert
        testId="run-preview-missing-alert"
        severity={noneCalculated ? "error" : "warning"}
        title={noneCalculated
          ? "Payroll could not be calculated for any selected employee"
          : `${missingFromPreview.length} selected employee${missingFromPreview.length === 1 ? " was" : "s were"} left out of this calculation`}
        intro="The payroll engine skipped these employees, so they are not in the totals below and will not be paid in this run."
        rows={missingFromPreview}
        advice={`${JOINER_ADVICE} Then go Back and calculate again.`}
      />

      {isMultiCountry ? (
        <MultiCountryTotals totalsByCountry={totalsByCountry} isSimple={isSimple} />
      ) : (
      <div className={`grid gap-3 ${isSimple ? "grid-cols-1 sm:grid-cols-3" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-5"}`}>
        {[
          { label: "Employees", value: totals.count, accent: "text-foreground" },
          { label: "Total Gross", value: fmtCurrency(totals.totalGross), accent: "text-primary" },
          ...(!isSimple ? [
            { label: "Total Taxes", value: fmtCurrency(totals.totalTax), accent: "text-error" },
            { label: "Total Contributions", value: fmtCurrency(totals.totalContributions), accent: "text-category-teal" },
          ] : []),
          { label: "Total Net Pay", value: fmtCurrency(totals.totalNet), accent: "text-info" },
        ].map((m) => (
          <div key={m.label} className="bg-surface border border-border rounded-[18px] p-3 text-center shadow-[0_1px_3px_rgba(0,0,0,0.04)] min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-widest text-foreground-muted truncate">{m.label}</p>
            <p className={`mt-1 text-base font-extrabold ${m.accent} min-w-0 whitespace-nowrap overflow-hidden text-ellipsis`}>{m.value}</p>
          </div>
        ))}
      </div>
      )}

      {enrichedEmployees.some((e) => e.blocked) && (
        <div role="alert" data-testid="blocked-banner" className="rounded-[14px] bg-error/10 border border-error/30 px-4 py-3">
          <p className="text-[12px] font-bold text-error">
            {blockedBannerText(previewData?.blockedSummary, enrichedEmployees.filter((e) => e.blocked).length)}
          </p>
          <p className="mt-1 text-[12px] text-error">
            These employees are excluded from the totals above. Fix the cause, or untick them to continue without them.
          </p>
        </div>
      )}

      {enrichedEmployees.some((e) => !e.blocked && e.warnings?.length) && (
        <div role="status" data-testid="warnings-banner" className="rounded-[14px] bg-warning/10 border border-warning/30 px-4 py-3">
          <p className="text-[12px] font-bold text-warning">
            {enrichedEmployees.filter((e) => !e.blocked && e.warnings?.length).length} employee(s) calculated with fallbacks: check before approving.
          </p>
          <p className="mt-1 text-[12px] text-warning">
            Values were derived because the employee record had none (hover over each row&apos;s amber badge to see them). They are included in the totals.
          </p>
          <ul data-testid="warnings-banner-list" className="mt-1 list-disc pl-5 text-[12px] text-warning">
            {enrichedEmployees.filter((e) => !e.blocked && e.warnings?.length).slice(0, 10).map((e) => (
              <li key={e.id}>{e.name || e.employeeName || `Employee ${e.id}`}: {e.warnings[0]}</li>
            ))}
          </ul>
        </div>
      )}

      {!previewData?.employees && !loading && (
        <div role="alert" data-testid="preview-error-banner" className="rounded-[14px] bg-error/10 border border-error/30 px-4 py-3 text-[12px] text-error">
          {previewError
            ? `The payroll calculation did not run: ${previewError.detail}`
            : "The payroll calculation did not return a result, so no figures are shown."}
          {" "}Use Recalculate; do not approve this run.
        </div>
      )}

      <ReadinessPanelWithTools country={jurisdictionCountry} periodStart={config?.periodStart} periodEnd={config?.periodEnd}
        payDate={config?.payDate} employeeIds={selectedEmployees} />

      {attendance && (
        <AttendanceReadinessPanel
          readiness={attendance.readiness}
          loading={attendance.loading}
          error={attendance.error}
          onRefresh={attendance.onRefresh}
          overrideEnabled={attendance.overrideEnabled}
          setOverrideEnabled={attendance.setOverrideEnabled}
          overrideReason={attendance.overrideReason}
          setOverrideReason={attendance.setOverrideReason}
        />
      )}

      {enrichedEmployees.some((e) => e.prorated) && (
        <div className="rounded-[14px] bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800/40 px-4 py-3 flex items-start gap-2">
          <span className="text-amber-500 text-[13px] mt-0.5">⚠</span>
          <p className="text-[12px] text-amber-700 dark:text-amber-400">
            {enrichedEmployees.filter((e) => e.prorated).length} of {enrichedEmployees.length} employees have prorated pay
            this period due to recorded absence or unpaid leave — see the &quot;Payable Days&quot; column below.
          </p>
        </div>
      )}

      <div className="bg-surface border border-border rounded-[18px] overflow-hidden shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
        <RunsTable employees={enrichedEmployees} selectedEmployees={selectedEmployees} toggleEmployee={toggleEmployee} toggleAllEmployees={toggleAllEmployees} isWizardMode={true} fmtCurrency={fmtCurrency} calculationMode={calculationMode} jurisdictionCountry={jurisdictionCountry} />
      </div>

      <div className="flex items-center justify-between pt-1">
        <button onClick={onBack} className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary">
          <ArrowLeft size={14} /> Back
        </button>
        <div className="flex items-center gap-2">
          <button onClick={onRecalculate} disabled={loading} className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary disabled:opacity-50">
            <RefreshCw size={14} /> {loading ? "Refreshing…" : "Recalculate"}
          </button>
          <button onClick={onNext} disabled={loading || totals.count === 0 || selectedBlockedCount > 0 || (attendance && !attendance.canProceed)} title={selectedBlockedCount > 0 ? `${selectedBlockedCount} selected employee(s) are blocked. Untick them (or fix the cause and Recalculate) to continue.` : attendance && !attendance.canProceed ? "Attendance must be complete (or overridden with a reason) before payroll can run" : undefined} className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50">
            Approve & Continue <ArrowRight size={14} />
          </button>
        </div>
      </div>
    </div>
  );
}

function Step3Approve({ config, totals, totalsByCountry = [], onBack, onNext, fmtCurrency, runId, calculationMode }) {
  const [confirmed, setConfirmed] = useState(false);
  const isSimple = calculationMode === "simple";
  const isMultiCountry = totalsByCountry.length > 1;
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-[15px] font-bold text-foreground">Final Approval</h2>
        <p className="text-[13px] text-foreground-muted mt-0.5">Authorize the payroll run for processing</p>
      </div>
      <div className="bg-surface border border-border rounded-[18px] divide-y divide-border/50 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
        {[
          { label: "Pay Period", value: config.periodStart && config.periodEnd ? `${config.periodStart} – ${config.periodEnd}` : "—" },
          { label: "Pay Date", value: config.payDate || "—" },
          { label: "Calculation Mode", value: CALCULATION_MODE_LABELS[calculationMode] || "Standard Payroll" },
          { label: "Total Employees", value: String(totals.count) },
          // Mixed-country run: money totals are listed per country below.
          ...(!isMultiCountry ? [
            { label: "Total Gross Pay", value: fmtCurrency(totals.totalGross), accent: "text-primary" },
            ...(!isSimple ? [
              { label: "Total Taxes", value: fmtCurrency(totals.totalTax), accent: "text-error" },
              { label: "Total Contributions", value: fmtCurrency(totals.totalContributions), accent: "text-category-teal" },
            ] : []),
            { label: "Total Net Pay", value: fmtCurrency(totals.totalNet), accent: "text-info" },
          ] : []),
        ].map((row) => (
          <div key={row.label} className="flex items-center justify-between px-5 py-3">
            <span className="text-[13px] text-foreground-muted">{row.label}</span>
            <span className={`text-[13px] font-bold ${row.accent || "text-foreground"}`}>{row.value}</span>
          </div>
        ))}
      </div>
      {isMultiCountry && <MultiCountryTotals totalsByCountry={totalsByCountry} isSimple={isSimple} />}
      <div className="rounded-[12px] border border-warning/20 bg-warning/5 p-4">
        <div className="flex items-start gap-3">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0 text-warning" />
          <div>
            <p className="text-xs font-bold text-warning">Irreversible Action</p>
            <p className="text-[11px] text-warning/70 mt-0.5">Once submitted, this payroll run cannot be cancelled. Funds will be transferred to employee bank accounts on the scheduled pay date.</p>
          </div>
        </div>
      </div>
      <label className="flex items-start gap-3 cursor-pointer group">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-primary" />
        <span className="text-[13px] font-medium text-foreground-muted">I confirm all payroll calculations are accurate and authorize this disbursement</span>
      </label>
      <div className="flex items-center justify-between pt-1">
        <button onClick={onBack} className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary">
          <ArrowLeft size={14} /> Back
        </button>
        <ApproveRunButton runId={runId} onApproved={() => onNext()} disabled={!confirmed || !runId} className={!confirmed ? "pointer-events-none" : ""} />
      </div>
    </div>
  );
}

export default function RunDetailPage({ step, config, setConfig, employees, jurisdiction, selectedEmployees, toggleEmployee, toggleAllEmployees, setSelectedEmployees, previewData, previewError, totals, loading, previewProgress, onNext, onBack, onRecalculate, onLoadPreview, fmtCurrency, runId, calculationMode = "standard", jurisdictionCountry = "IN", attendance }) {
  const previewAttemptedRef = useRef(false);
  const readinessAttemptedRef = useRef(false);
  // Attendance check runs once when the Calculate step opens (Re-check /
  // Recalculate refresh it after that).
  const loadAttendance = attendance?.onLoad;
  const hasReadiness = Boolean(attendance?.readiness);
  useEffect(() => {
    if (step === 2 && selectedEmployees.length > 0 && loadAttendance && !hasReadiness && !readinessAttemptedRef.current) {
      readinessAttemptedRef.current = true;
      loadAttendance(selectedEmployees);
    }
    if (step !== 2) readinessAttemptedRef.current = false;
  }, [step, selectedEmployees, loadAttendance, hasReadiness]);
  useEffect(() => {
    if (step === 2 && selectedEmployees.length > 0 && !previewData && !loading && !previewAttemptedRef.current) {
      previewAttemptedRef.current = true;
      onLoadPreview(selectedEmployees);
    }
    if (step !== 2 || !selectedEmployees.length) previewAttemptedRef.current = false;
  }, [step, selectedEmployees, previewData, loading, onLoadPreview]);

  return (
    <div className="bg-surface border border-border rounded-[18px] p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
      {step === 1 && (
        <Step1Configure
          config={config}
          setConfig={setConfig}
          onNext={onNext}
          calculationMode={calculationMode}
          employees={employees}
          jurisdiction={jurisdiction}
          jurisdictionCountry={jurisdictionCountry}
          selectedEmployees={selectedEmployees}
          toggleEmployee={toggleEmployee}
          setSelectedEmployees={setSelectedEmployees}
        />
      )}
      {step === 2 && <Step2Review config={config} employees={employees} selectedEmployees={selectedEmployees} toggleEmployee={toggleEmployee} toggleAllEmployees={toggleAllEmployees} previewData={previewData} previewError={previewError} totals={totals} loading={loading} previewProgress={previewProgress} onNext={onNext} onBack={onBack} onRecalculate={onRecalculate} onLoadPreview={onLoadPreview} fmtCurrency={fmtCurrency} calculationMode={calculationMode} jurisdictionCountry={jurisdictionCountry} attendance={attendance} />}
      {step === 3 && <Step3Approve config={config} totals={totals} totalsByCountry={previewData?.totalsByCountry || []} onBack={onBack} onNext={onNext} fmtCurrency={fmtCurrency} runId={runId} calculationMode={calculationMode} />}
      {step === 4 && (
        <div className="flex flex-col items-center justify-center py-12 text-center">
          <div className="flex h-14 w-14 items-center justify-center rounded-full bg-primary/10 mb-3">
            <CheckCircle2 size={28} className="text-primary" />
          </div>
          <h2 className="text-[15px] font-bold text-foreground">Payroll Run Complete</h2>
          <p className="text-[13px] text-foreground-muted mt-1">{totals.count} employees have been processed. Funds will be transferred on the scheduled pay date.</p>
        </div>
      )}
    </div>
  );
}