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
import { blockedBannerText, calculationStatusOf, totalsWithoutAttendanceGaps, withAttendanceGate } from "./reviewBlocked";
import ApproveRunButton from "./ApproveRunButton";
import AttendanceReadinessPanel from "./AttendanceReadinessPanel";
import ReadinessPanelWithTools from "./ReadinessPanelWithTools";
import { CALCULATION_MODE_LABELS, getContributionColumns } from "../../../service/payrollService";
import CountryTotalsTable from "../../../components/payroll/CountryTotalsTable";
import { getCurrencyForJurisdiction } from "../../../utils/currency";
import CountryFlag from "../../../components/jurisdiction/CountryFlag";
import { PERIOD_NOT_ENDED, addDays, lastCompletedPeriod, payDateRange, periodFrom, periodOptions, startsOnAnyDay } from "./payPeriods";
import { employeeSearchFields, matchesSearch } from "../../../utils/search";
import { useSearchInput } from "../../../utils/useSearchInput";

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

// Selected employees who join AFTER the period ends: they are left out (paid in the period that contains their joining date).
function lateJoiners(employees, selectedIds, periodEnd) {
  const end = isoDay(periodEnd);
  if (!end) return [];
  const selected = new Set(selectedIds.map(String));
  return employees.filter((emp) => {
    if (!selected.has(String(emp.id))) return false;
    const doj = isoDay(emp.dateOfJoining || emp.date_of_joining);
    return Boolean(doj) && doj > end;
  });
}

const dayNumber = (iso) => {
  const [y, m, d] = String(iso).split("-").map(Number);
  return Date.UTC(y, m - 1, d) / 86400000;
};

// Selected employees who join during the period (2026-12-29): they are paid from their joining date to the period end.
function midJoiners(employees, selectedIds, periodStart, periodEnd) {
  const start = isoDay(periodStart);
  const end = isoDay(periodEnd);
  if (!start || !end) return [];
  const selected = new Set(selectedIds.map(String));
  return employees
    .filter((emp) => {
      if (!selected.has(String(emp.id))) return false;
      const doj = isoDay(emp.dateOfJoining || emp.date_of_joining);
      return Boolean(doj) && doj > start && doj <= end;
    })
    .map((emp) => {
      const doj = isoDay(emp.dateOfJoining || emp.date_of_joining);
      return { ...emp, joinedOn: doj, paidDays: dayNumber(end) - dayNumber(doj) + 1 };
    });
}

function MidJoinersNote({ joiners }) {
  if (!joiners.length) return null;
  return (
    <div data-testid="run-mid-joiners-note" className="flex gap-3 rounded-[12px] border border-primary/20 bg-primary/5 p-3">
      <Info size={16} className="mt-0.5 flex-shrink-0 text-primary" />
      <ul className="min-w-0 space-y-0.5 text-[12px] text-foreground">
        {joiners.slice(0, 8).map((e) => (
          <li key={e.id}>
            <span className="font-semibold">{e.name || e.employeeCode}</span>
            {` joined ${fmtDay(e.joinedOn)}: will be paid for ${e.paidDays} day${e.paidDays === 1 ? "" : "s"}.`}
          </li>
        ))}
        {joiners.length > 8 && <li>…and {joiners.length - 8} more joiners, each paid from their joining date.</li>}
      </ul>
    </div>
  );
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
  "Pay them in the pay period that contains their joining date.";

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

const SCHEDULES = ["Monthly", "Bi-Weekly", "Weekly", "Semi-Monthly"];
const FIELD_LABEL = "text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1 block";
const FIELD_INPUT = "w-full rounded-[12px] border border-border bg-background pl-9 pr-3 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200";

function FieldIcon({ icon: Icon }) {
  return <Icon size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" aria-hidden="true" />;
}

function SelectField({ id, label, icon, value, onChange, children, hint }) {
  return (
    <div>
      <label htmlFor={id} className={FIELD_LABEL}>{label}</label>
      <div className="relative">
        <FieldIcon icon={icon} />
        <select id={id} value={value} onChange={onChange} className={`${FIELD_INPUT} appearance-none pr-8`}>{children}</select>
        <ChevronDown size={13} className="absolute right-3 top-1/2 -translate-y-1/2 pointer-events-none text-foreground-muted" aria-hidden="true" />
      </div>
      {hint && <p className="mt-1 text-[11px] text-foreground-muted">{hint}</p>}
    </div>
  );
}

// Schedule + ONE pay period. Both dates always come from the selected period
// (payPeriods.js); periods that have not ended can be seen but not chosen.
function PayPeriodFields({ config, onConfigChange, period }) {
  const { today, error, allowUnfinished, halves } = period;
  const anyDay = startsOnAnyDay(config.schedule);
  const options = useMemo(
    () => (anyDay ? [] : periodOptions(config.schedule, today, { halves })),
    [anyDay, config.schedule, today, halves],
  );
  const periodDays = config.schedule === "Weekly" ? 7 : 14;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <SelectField id="run-schedule" label="Pay schedule" icon={Clock} value={config.schedule}
          onChange={(e) => onConfigChange({ schedule: e.target.value, ...lastCompletedPeriod(e.target.value, today) })}
          hint={SCHEDULE_HINTS[config.schedule] && `${SCHEDULE_HINTS[config.schedule]} Not available for India, Canada and other monthly-only countries.`}>
          {SCHEDULES.map((s) => <option key={s} value={s}>{s}</option>)}
        </SelectField>
        {anyDay ? (
          <div>
            <label htmlFor="run-period-start" className={FIELD_LABEL}>Pay period start</label>
            <div className="relative">
              <FieldIcon icon={Calendar} />
              <input id="run-period-start" type="date" value={config.periodStart} max={allowUnfinished ? today : addDays(today, -periodDays)}
                onChange={(e) => onConfigChange(periodFrom(config.schedule, e.target.value))}
                aria-invalid={Boolean(error)} aria-describedby={error ? "run-period-error" : undefined} className={FIELD_INPUT} />
            </div>
          </div>
        ) : (
          <SelectField id="run-period" label="Pay period" icon={Calendar} value={`${config.periodStart}|${config.periodEnd}`}
            onChange={(e) => {
              const [periodStart, periodEnd] = e.target.value.split("|");
              onConfigChange({ periodStart, periodEnd });
            }}>
            {options.map((o) => {
              const disabled = !o.ended && !(allowUnfinished && o.periodStart <= today);
              return (
                <option key={`${o.periodStart}|${o.periodEnd}`} value={`${o.periodStart}|${o.periodEnd}`} disabled={disabled}
                  title={disabled ? PERIOD_NOT_ENDED : undefined}>
                  {o.label}{disabled ? ` — ${PERIOD_NOT_ENDED.toLowerCase()}` : ""}
                </option>
              );
            })}
          </SelectField>
        )}
        <div>
          <label htmlFor="run-pay-date" className={FIELD_LABEL}>Pay date</label>
          <div className="relative">
            <FieldIcon icon={Calendar} />
            <input id="run-pay-date" type="date" value={config.payDate} onChange={(e) => onConfigChange({ payDate: e.target.value })} className={FIELD_INPUT}
              min={payDateRange(config.periodStart, config.periodEnd).min || undefined}
              max={payDateRange(config.periodStart, config.periodEnd).max || undefined} />
          </div>
        </div>
        <div>
          <p className={FIELD_LABEL}>Period dates</p>
          <p className="py-2.5 text-[13px] font-semibold text-foreground" data-testid="run-period-dates">
            {config.periodStart && config.periodEnd ? `${fmtDay(config.periodStart)} – ${fmtDay(config.periodEnd)}` : "—"}
          </p>
        </div>
      </div>
      {error && (
        <p id="run-period-error" role="alert" data-testid="run-period-error" className="flex items-center gap-2 rounded-[12px] border border-error/30 bg-error/5 px-3 py-2 text-[12px] font-semibold text-error">
          <AlertTriangle size={14} className="flex-shrink-0" aria-hidden="true" /> {error}
        </p>
      )}
    </div>
  );
}

function Step1Configure({ config, onConfigChange, period, onNext, calculationMode, employees, jurisdiction, selectedEmployees, toggleEmployee, setSelectedEmployees }) {
  const isSimple = calculationMode === "simple";
  const joiners = useMemo(
    () => lateJoiners(employees, selectedEmployees, config.periodEnd),
    [employees, selectedEmployees, config.periodEnd],
  );
  const newJoiners = useMemo(
    () => midJoiners(employees, selectedEmployees, config.periodStart, config.periodEnd),
    [employees, selectedEmployees, config.periodStart, config.periodEnd],
  );
  const nobodyPayable = selectedEmployees.length > 0 && joiners.length === selectedEmployees.length;
  const allSelected = employees.length > 0 && selectedEmployees.length === employees.length;
  const [employeeFilterMode, setEmployeeFilterMode] = useState(() => (allSelected ? "all" : "individual"));
  const [employeeSearch, setEmployeeSearch, employeeQuery] = useSearchInput();

  const handleFilterModeChange = (mode) => {
    setEmployeeFilterMode(mode);
    if (mode === "all") {
      setSelectedEmployees(employees.map((e) => e.id));
    } else {
      setSelectedEmployees([]);
      setEmployeeSearch("");
    }
  };

  const filteredEmployees = useMemo(
    () => employees.filter((e) => matchesSearch(employeeQuery, employeeSearchFields(e))),
    [employees, employeeQuery],
  );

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
      <PayPeriodFields config={config} onConfigChange={onConfigChange} period={period} />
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
        intro={`They join after this pay period ends (${fmtDay(config.periodEnd)}), so there is nothing to pay them for in it.`}
        rows={joiners.map((e) => ({ key: e.id, name: e.name || e.employeeCode, reason: `joined ${fmtDay(e.dateOfJoining || e.date_of_joining)}` }))}
        advice={JOINER_ADVICE}
      />
      <MidJoinersNote joiners={newJoiners} />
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
        <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-0.5 text-[10px] font-bold ${period.error ? "bg-error/10 text-error" : "bg-primary/10 text-primary"}`}>{period.error ? "Not ready" : "✓ Ready"}</span>
      </div>
      <div className="flex justify-end">
        <button
          onClick={onNext}
          disabled={Boolean(period.error) || selectedEmployees.length === 0 || nobodyPayable}
          title={period.error || (nobodyPayable ? "Every selected employee joins after this pay period ends" : undefined)}
          className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50 disabled:pointer-events-none"
        >
          Calculate Payroll <ArrowRight size={14} />
        </button>
      </div>
    </div>
  );
}

function Step2Review({ config, periodError, employees, selectedEmployees, toggleEmployee, toggleAllEmployees, previewData, previewError, totals, loading, previewProgress, creatingRun = false, onNext, onBack, onRecalculate, onLoadPreview, fmtCurrency, calculationMode, jurisdictionCountry, attendance }) {
  const isSimple = calculationMode === "simple";
  // The figures are shown only when both checks for this period actually ran:
  // totals next to a failed check look approved when they are not.
  const [readinessStatus, setReadinessStatus] = useState("checking");
  const checksFailed = Boolean(periodError) || readinessStatus === "error" || Boolean(attendance?.error);
  const checksDone = !checksFailed && readinessStatus === "ready" && (!attendance || Boolean(attendance.readiness));
  // Selected employees the server preview came back without, each with the
  // reason when the wizard can tell (a joining date after the period start).
  // Pending / Calculating / Failed per row while (or after) the batched preview runs.
  const calcStatusOf = useMemo(() => calculationStatusOf({
    loading,
    progress: previewProgress,
    failedBatches: previewData?.failedBatches,
    previewFailed: !previewData && Boolean(previewError),
    failedMessage: previewError?.detail,
    selectedIds: selectedEmployees,
  }), [loading, previewProgress, previewData, previewError, selectedEmployees]);
  const missingFromPreview = useMemo(() => {
    if (!previewData?.employees || loading) return [];
    // Employees of a failed batch are shown as Failed rows (with the reason), not as "skipped by the engine".
    const returned = new Set([
      ...previewData.employees.map((e) => String(e.employeeId)),
      ...(previewData.failedBatches || []).flatMap((b) => b.ids.map(String)),
    ]);
    const byId = new Map(employees.map((e) => [String(e.id), e]));
    const end = isoDay(config?.periodEnd);
    return selectedEmployees
      .map(String)
      .filter((id) => !returned.has(id))
      .map((id) => {
        const emp = byId.get(id);
        const doj = isoDay(emp?.dateOfJoining || emp?.date_of_joining);
        const reason = doj && end && doj > end
          ? `joins ${fmtDay(doj)}, after this pay period ends (${fmtDay(end)})`
          : "not eligible for this period on the server (check the employee is Active and their joining date)";
        return { key: id, name: emp?.name || emp?.employeeCode || `Employee #${id}`, reason };
      });
  }, [previewData, loading, employees, selectedEmployees, config?.periodEnd]);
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
    // A row without figures: waiting for its batch (Pending / Calculating), lost by a failed request (Failed), or not
    // part of the calculation at all (an unticked employee: Not calculated).
    const withoutFigures = (emp) => {
      const calc = calcStatusOf(emp.id);
      return {
        ...emp,
        country: emp.countryCode || emp.country_code || emp.country || jurisdictionCountry,
        currency: getCurrencyForJurisdiction(emp.countryCode || emp.country_code || emp.country || jurisdictionCountry)?.code,
        // No server figures for this row: NOT calculated (never a plausible gross = net shown as "Ready").
        notCalculated: true,
        calcStatus: calc?.status || null,
        calcMessage: calc?.message || null,
        monthlyGross: null,
        monthlyTax: null,
        monthlyContributions: null,
        monthlyNet: null,
        taxSlabRate: "—",
        monthlyExtra: 0,
      };
    };
    if (previewData?.employees) {
      const returned = new Set(previewData.employees.map((e) => String(e.employeeId)));
      // Rows still waiting for their batch, or whose batch failed, stay listed below the calculated ones.
      const waiting = employees.filter((emp) => !returned.has(String(emp.id)) && calcStatusOf(emp.id)).map(withoutFigures);
      return [...previewData.employees.map((e) => ({
        id: e.employeeId,
        name: e.employeeName,
        country: e.country || e.countryCode || jurisdictionCountry,
        department: e.department,
        attendanceStatus: e.attendanceStatus,
        monthlyGross: e.monthlyGross,
        overtime: e.overtime,
        overtimeLabel: e.overtimeLabel,
        // Bug 48: why overtime worked in the period was not paid (no rate / waiting for approval / switched off), with where to fix it.
        overtimeNote: e.overtimeNote || null,
        // Half-day rule: how many half days and days under the half-day hours were deducted from the hours worked.
        shortDaysNote: e.shortDaysNote || null,
        monthlyTax: e.monthlyTax,
        federalIncomeTax: e.federalIncomeTax,
        stateIncomeTax: e.stateIncomeTax,
        monthlyContributions: e.monthlyContributions,
        monthlyNet: e.monthlyNet,
        taxSlabRate: e.taxSlabRate,
        blocked: Boolean(e.blocked),
        // 2026-12-29: payroll for this period is already generated for this employee (in run alreadyGeneratedRunId).
        alreadyGenerated: Boolean(e.alreadyGenerated),
        alreadyGeneratedRunId: e.alreadyGeneratedRunId,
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
        // Overtime is extra pay on top of the monthly gross: shown in Extra / Benefits (the server's monthlyGross includes it).
        monthlyExtra: Number(e.overtime) || 0,
      })), ...waiting];
    }
    // No server preview yet (still running, failed, or not started).
    return employees.map(withoutFigures);
  }, [employees, previewData, jurisdictionCountry, currencyForEmployee, calcStatusOf]);
  // QA BUG-001: every deduction the preview returns gets a column (see reviewDeductions.js), so
  // Gross - income tax - shown deductions = Net for every country, not only those with a fixed list.
  // Bug 16: employees with missing attendance (and no override) show no pay and are not in the totals.
  const attendanceMissingById = attendance?.missingById;
  const attendanceOverrideActive = Boolean(attendance?.overrideActive);
  const enrichedEmployees = useMemo(
    () => withAttendanceGate(
      withDeductionColumns(enrichedRows, jurisdictionCountry, getContributionColumns),
      attendanceMissingById, attendanceOverrideActive, selectedEmployees,
    ),
    [enrichedRows, jurisdictionCountry, attendanceMissingById, attendanceOverrideActive, selectedEmployees],
  );
  const shownTotals = useMemo(() => totalsWithoutAttendanceGaps(totals, enrichedEmployees), [totals, enrichedEmployees]);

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
      </div>

      {loading && (
        <div role="status" aria-live="polite" data-testid="calculating-banner"
             className="flex items-center gap-3 rounded-[14px] border border-info/30 bg-info/10 px-4 py-3">
          <Loader2 size={16} className="flex-shrink-0 animate-spin text-info" />
          <div className="min-w-0">
            <p className="text-[13px] font-semibold text-foreground">Calculating payroll for employees. Please wait…</p>
            <p className="text-[12px] text-foreground-muted">
              {previewProgress
                ? `${previewProgress.done} of ${previewProgress.total} employees calculated. Rows fill in as each group is ready.`
                : "Loading employees…"}
            </p>
          </div>
        </div>
      )}

      {periodError && (
        <p role="alert" className="rounded-[14px] border border-error/30 bg-error/10 px-4 py-3 text-[13px] font-semibold text-error">{periodError}</p>
      )}

      {checksDone && (<>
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

      {loading ? (
        // The totals wait for every employee: a half-finished total is never shown as the run's total.
        <div data-testid="totals-skeleton" aria-hidden="true"
             className={`grid gap-3 ${isSimple ? "grid-cols-1 sm:grid-cols-3" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-5"}`}>
          {Array.from({ length: isSimple ? 3 : 5 }, (_, i) => (
            <div key={i} className="bg-surface border border-border rounded-[18px] p-3 flex flex-col items-center gap-2">
              <span className="h-2.5 w-20 animate-pulse rounded bg-border" />
              <span className="h-4 w-24 animate-pulse rounded bg-border" />
            </div>
          ))}
        </div>
      ) : isMultiCountry ? (
        <MultiCountryTotals totalsByCountry={totalsByCountry} isSimple={isSimple} />
      ) : (
      <div className={`grid gap-3 ${isSimple ? "grid-cols-1 sm:grid-cols-3" : "grid-cols-2 sm:grid-cols-3 lg:grid-cols-5"}`}>
        {[
          { label: "Employees", value: shownTotals.count, accent: "text-foreground" },
          { label: "Total Gross", value: fmtCurrency(shownTotals.totalGross), accent: "text-primary" },
          ...(!isSimple ? [
            { label: "Total Taxes", value: fmtCurrency(shownTotals.totalTax), accent: "text-error" },
            { label: "Total Contributions", value: fmtCurrency(shownTotals.totalContributions), accent: "text-category-teal" },
          ] : []),
          { label: "Total Net Pay", value: fmtCurrency(shownTotals.totalNet), accent: "text-info" },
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

      {/* Owner decision 2026-12-09: no fallback-values banner. Each row's derived values stay in its
          calculation record (warnings are still carried in the preview data), they are just not shown as a warning. */}

      {!previewData?.employees && !loading && (
        <div role="alert" data-testid="preview-error-banner" className="rounded-[14px] bg-error/10 border border-error/30 px-4 py-3 text-[12px] text-error">
          {previewError
            ? `The payroll calculation did not run: ${previewError.detail}`
            : "The payroll calculation did not return a result, so no figures are shown."}
          {" "}Use Recalculate; do not approve this run.
        </div>
      )}
      </>)}

      <ReadinessPanelWithTools country={jurisdictionCountry} periodStart={config?.periodStart} periodEnd={config?.periodEnd}
        payDate={config?.payDate} employeeIds={selectedEmployees} onStatus={setReadinessStatus} />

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

      {checksFailed && (
        <p role="alert" data-testid="results-held-back" className="rounded-[14px] border border-error/30 bg-error/10 px-4 py-3 text-[13px] text-error">
          No payroll figures are shown because the checks for this pay period did not complete. Fix the problem above or try the check again.
        </p>
      )}

      {checksDone && (<>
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
      </>)}

      <div className="flex items-center justify-between pt-1">
        <button onClick={onBack} disabled={creatingRun} className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary disabled:opacity-50 disabled:cursor-not-allowed">
          <ArrowLeft size={14} /> Back
        </button>
        <div className="flex items-center gap-2">
          <button onClick={onRecalculate} disabled={loading || creatingRun} aria-busy={loading} data-testid="recalculate" className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary disabled:opacity-50 disabled:cursor-not-allowed">
            {loading ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />} {loading ? "Recalculating…" : "Recalculate"}
          </button>
          <button onClick={onNext} disabled={loading || creatingRun || totals.count === 0 || selectedBlockedCount > 0 || !checksDone || (attendance && !attendance.canProceed)} aria-busy={creatingRun} data-testid="approve-continue" title={loading ? "Wait until every employee is calculated" : selectedBlockedCount > 0 ? `${selectedBlockedCount} selected employee(s) are blocked or not calculated. Untick them (or fix the cause and Recalculate) to continue.` : attendance && !attendance.canProceed ? "Attendance must be complete (or overridden with a reason) before payroll can run" : undefined} className="flex items-center gap-2 bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-50 disabled:cursor-not-allowed disabled:hover:translate-y-0">
            {creatingRun ? <><Loader2 size={14} className="animate-spin" /> Approving…</> : <>Approve & Continue <ArrowRight size={14} /></>}
          </button>
        </div>
      </div>
    </div>
  );
}

function Step3Approve({ config, totals, totalsByCountry = [], onBack, onNext, fmtCurrency, runId, calculationMode }) {
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const isSimple = calculationMode === "simple";
  const isMultiCountry = totalsByCountry.length > 1;
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-[15px] font-bold text-foreground">Final Approval</h2>
        <p className="text-[13px] text-foreground-muted mt-0.5">Check the totals, then submit the run for review and approval</p>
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
            <p className="text-xs font-bold text-warning">Submit for review</p>
            <p className="text-[11px] text-warning/70 mt-0.5">Submitting sends this run from Draft to Review. No money is paid at this step: payment happens only after the run is approved, authorized and marked Paid.</p>
          </div>
        </div>
      </div>
      <label className="flex items-start gap-3 cursor-pointer group">
        <input type="checkbox" checked={confirmed} disabled={submitting} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5 h-4 w-4 rounded border-border text-primary focus:ring-primary" />
        <span className="text-[13px] font-medium text-foreground-muted">I confirm all payroll calculations are accurate and submit this run for review</span>
      </label>
      <div className="flex items-center justify-between pt-1">
        <button onClick={onBack} disabled={submitting} className="flex items-center gap-2 border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary disabled:opacity-50 disabled:cursor-not-allowed">
          <ArrowLeft size={14} /> Back
        </button>
        {/* The wizard's run is always a new Draft: the server refuses a second submit once it is in Review. */}
        <ApproveRunButton runId={runId} expectedStatus="Draft" onApproved={() => onNext()} onAlreadyMoved={() => onNext()}
          onBusyChange={setSubmitting} disabled={!confirmed || !runId} className={!confirmed ? "pointer-events-none" : ""} />
      </div>
    </div>
  );
}

export default function RunDetailPage({ step, config, onConfigChange, period, employees, jurisdiction, selectedEmployees, toggleEmployee, toggleAllEmployees, setSelectedEmployees, previewData, previewError, totals, loading, previewProgress, creatingRun = false, onNext, onBack, onRecalculate, onLoadPreview, fmtCurrency, runId, calculationMode = "standard", jurisdictionCountry = "IN", attendance }) {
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
          onConfigChange={onConfigChange}
          period={period}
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
      {step === 2 && <Step2Review config={config} periodError={period.error} employees={employees} selectedEmployees={selectedEmployees} toggleEmployee={toggleEmployee} toggleAllEmployees={toggleAllEmployees} previewData={previewData} previewError={previewError} totals={totals} loading={loading} previewProgress={previewProgress} creatingRun={creatingRun} onNext={onNext} onBack={onBack} onRecalculate={onRecalculate} onLoadPreview={onLoadPreview} fmtCurrency={fmtCurrency} calculationMode={calculationMode} jurisdictionCountry={jurisdictionCountry} attendance={attendance} />}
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