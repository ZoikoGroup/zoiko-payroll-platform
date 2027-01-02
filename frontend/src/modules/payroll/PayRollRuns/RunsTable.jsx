import { useState } from "react";
import { Eye, CheckCircle2, Trash2, Loader2 } from "lucide-react";
import { deletePayRun } from "../../../service/payrollService";
import { nextStatus as nextStatusLabel } from "./runWorkflow";
import { formatCurrency, createCurrencyFormatterForCode, getCountryNameFromCode, getCurrencyForJurisdiction } from "../../../utils/currency";
import RunCurrencyAmount from "../../../components/payroll/RunCurrencyAmount";
import { shortBlockedReason } from "./reviewBlocked";
import { auBreakdownLines } from "./auBreakdown";
import { getPayrollLabels } from "../../../utils/jurisdictionLabels";
import { rowExtra, rowTotalDeductions, deductionParts, breakdownToggleLabel } from "./reviewDeductions";

// F5: the review table opens in a simple view (Total deductions only); the per-component columns sit behind a
// "Show breakdown" toggle, and the choice is remembered in this browser. 2026-12-22: the toggle sits in every country's
// header and names the columns it reveals; Total deductions stays visible beside the breakdown; Extra / Benefits appears
// only when a row has extra pay; hovering Total deductions lists its parts.
// Bug 24 (2026-12-24): the breakdown is shown by default, so each tax and contribution is visible without a click;
// someone who hides it keeps that choice in this browser.
const BREAKDOWN_KEY = "zoiko.runReview.showBreakdown";
function readBreakdownPref() {
  try { return window.localStorage.getItem(BREAKDOWN_KEY) !== "0"; } catch { return true; }
}

function fmtCurrencyLocal(n, fmtCurrency) {
  // A missing figure is "not calculated", never 0.
  if (n == null) return "\u2014";
  if (fmtCurrency) return fmtCurrency(n);
  return formatCurrency(n);
}

function getInitials(name) {
  if (!name) return "??";
  return name.split(" ").filter(Boolean).map((w) => w[0]).join("").toUpperCase().slice(0, 2);
}

const DEPT_COLORS = {
  Engineering: { bg: "bg-primary/10", text: "text-primary" },
  Marketing:   { bg: "bg-info/10", text: "text-info" },
  Sales:       { bg: "bg-warning/10", text: "text-warning" },
  Finance:     { bg: "bg-category-teal/10", text: "text-category-teal" },
  HR:          { bg: "bg-info/10", text: "text-info" },
  Operations:  { bg: "bg-warning/10", text: "text-warning" },
};

function Avatar({ name }) {
  return (
    <div className="flex h-8 w-8 items-center justify-center rounded-full bg-surface-muted text-[10px] font-bold text-foreground-muted flex-shrink-0">
      {getInitials(name)}
    </div>
  );
}

// A money cell of a row still waiting for its calculation (2026-12-31): a placeholder bar, never "—" or 0.
function CellSkeleton({ width = "w-16" }) {
  return <span aria-hidden="true" data-testid="cell-skeleton" className={`inline-block h-3 ${width} animate-pulse rounded bg-border align-middle`} />;
}

function EmptyState() {
  return (
    <div className="px-6 py-16 text-center">
      <p className="text-[15px] font-bold text-foreground mb-1">No payroll runs found</p>
      <p className="text-[13px] text-foreground-muted">Create your first run to get started.</p>
    </div>
  );
}

function StatusBadge({ status }) {
  const map = {
    Draft:       "bg-info/10 text-info",
    Processing:  "bg-warning/10 text-warning",
    Review:      "bg-warning/10 text-warning",
    Approved:    "bg-primary/10 text-primary",
    Paid:        "bg-primary/10 text-primary",
    Rejected:    "bg-error/10 text-error",
    Failed:      "bg-error/10 text-error",
  };
  const cls = map[status] || "bg-info/10 text-info";
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-bold ${cls}`}>
      {status}
    </span>
  );
}

function ConfirmDialog({ message, onConfirm, onCancel }) {
  return (
    <div className="fixed inset-0 z-[9998] flex items-center justify-center bg-background/40 backdrop-blur-sm" onClick={onCancel}>
      <div className="bg-surface rounded-[18px] shadow-[0_24px_48px_rgba(0,0,0,0.15)] p-6 w-full max-w-sm" onClick={(e) => e.stopPropagation()}>
        <p className="text-[14px] font-bold text-foreground mb-4">{message}</p>
        <div className="flex justify-end gap-3">
          <button onClick={onCancel} className="rounded-[10px] px-4 py-2 text-[13px] font-semibold text-foreground-muted hover:bg-surface-muted transition-colors">
            Cancel
          </button>
          <button onClick={onConfirm} className="rounded-[10px] px-4 py-2 text-[13px] font-bold text-white bg-error hover:bg-error transition-colors">
            Delete
          </button>
        </div>
      </div>
    </div>
  );
}

export default function RunsTable({
  runs = [],
  employees = [],
  selectedEmployees = [],
  toggleEmployee,
  toggleAllEmployees,
  onSelect,
  // List mode: clicking a row selects it for the "Run progress" panel (the
  // eye icon still opens View). Falls back to onSelect when not provided.
  onRowClick,
  selectedRunId = null,
  // Lights up this run's Advance (✓) button: the panel's current step / Next
  // action is hovered, or the run was just created.
  highlightRunId = null,
  // The shared advance action (useRunAdvance) - same dialogs/permissions as
  // the progress panel and the run detail view.
  onAdvance,
  advancingId = null,
  onDelete,
  isWizardMode = false,
  fmtCurrency,
  calculationMode = "standard",
  jurisdictionCountry = "IN",
}) {
  const [deletingId, setDeletingId] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const [showBreakdown, setShowBreakdown] = useState(readBreakdownPref);
  const toggleBreakdown = () => setShowBreakdown((prev) => {
    const next = !prev;
    try { window.localStorage.setItem(BREAKDOWN_KEY, next ? "1" : "0"); } catch { /* storage blocked: still works for this visit */ }
    return next;
  });

  if (!isWizardMode && runs.length === 0) return <EmptyState />;
  if (isWizardMode && employees.length === 0) return <EmptyState />;

  const handleApproveClick = (e, run) => {
    e.stopPropagation();
    onAdvance?.(run);
  };

  const handleDelete = async (runId) => {
    setConfirmDelete(null);
    setDeletingId(runId);
    try {
      await deletePayRun(runId);
      onDelete?.(runId);
    } catch {
      // handled by service toast
    } finally {
      setDeletingId(null);
    }
  };

  if (isWizardMode) {
    const isSimple = calculationMode === "simple";
    const employeesByCountry = employees.reduce((groups, emp) => {
      const country = String(emp.country || emp.countryCode || emp.country_code || jurisdictionCountry || "Other").toUpperCase();
      if (!groups.has(country)) groups.set(country, []);
      groups.get(country).push(emp);
      return groups;
    }, new Map());

    return (
      <div className="space-y-5">
        {[...employeesByCountry.entries()].map(([country, countryEmployees]) => {
          const contributionColumns = countryEmployees[0]?.contribComponents || [];
          const countryLabels = getPayrollLabels(country);
          const incomeTaxLabel = countryLabels.incomeTax;
          // A country with no payroll income tax (Cayman, Bahamas, HK, SA, UAE) gets no tax column - never a
          // column of $0.00 under another country's name. Kept if any row somehow carries a tax figure.
          const showIncomeTax = !isSimple && !(countryLabels.noPayrollIncomeTax
            && countryEmployees.every((emp) => !(Number(emp.monthlyTax) > 0)));
          const selectedIds = countryEmployees.map((emp) => emp.id);
          const allCountrySelected = selectedIds.every((id) => selectedEmployees.includes(id));
          const currency = countryEmployees.find((emp) => emp.currency)?.currency
            || getCurrencyForJurisdiction(country)?.code;
          const countryLabel = getCountryNameFromCode(country) || country;
          // Extra / Benefits only when a row in this country has extra pay (overtime, bonus ...).
          // Also when overtime was worked but not paid (Bug 48), so the 0 sits beside its reason.
          const showExtra = !isSimple && countryEmployees.some((emp) => rowExtra(emp) > 0 || emp.overtimeNote);
          const toggleLabel = breakdownToggleLabel(
            [...contributionColumns.map((c) => c.label), ...(showIncomeTax ? [incomeTaxLabel] : [])], showBreakdown);

          return (
            <section key={country} className="overflow-hidden rounded-[16px] border border-border bg-surface">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface-muted px-4 py-3">
                <div>
                  <h3 className="text-sm font-bold text-foreground">{countryLabel}</h3>
                  <p className="text-[11px] text-foreground-muted">
                    {countryEmployees.length} {countryEmployees.length === 1 ? "employee" : "employees"}
                    {currency ? ` · ${currency}` : ""}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {!isSimple && (
                    <button type="button" onClick={toggleBreakdown} aria-pressed={showBreakdown} data-testid="toggle-breakdown"
                      title="Show or hide each deduction as its own column (remembered in this browser)"
                      className={`rounded-[10px] border px-2.5 py-1 text-[11px] font-semibold ${showBreakdown
                        ? "border-primary/40 bg-primary/10 text-primary" : "border-border text-foreground-muted hover:bg-surface"}`}>
                      {toggleLabel}
                    </button>
                  )}
                  <span className="rounded-full bg-primary/10 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-primary">
                    Country payroll
                  </span>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="bg-surface-muted/60 border-b border-border">
                      <th className="px-3 py-2.5 w-8">
                        <input
                          type="checkbox"
                          aria-label={`Select all ${countryLabel} employees`}
                          checked={allCountrySelected}
                          onChange={() => toggleAllEmployees?.(selectedIds)}
                          className="rounded border-border h-3.5 w-3.5 text-primary focus:ring-primary"
                        />
                      </th>
                      <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Employee</th>
                      <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Department</th>
                      <th className="px-3 py-2.5 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Payable Days</th>
                      <th className="px-3 py-2.5 text-right text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Gross Pay</th>
                      {!isSimple && showBreakdown && contributionColumns.map((col) => (
                        <th key={col.id} className="px-3 py-2.5 text-right text-[10px] font-bold uppercase tracking-widest text-foreground-muted">{col.label}</th>
                      ))}
                      {showIncomeTax && showBreakdown && <th className="px-3 py-2.5 text-right text-[10px] font-bold uppercase tracking-widest text-foreground-muted">{incomeTaxLabel}</th>}
                      <th className="px-3 py-2.5 text-right text-[10px] font-bold uppercase tracking-widest text-foreground-muted">{isSimple ? "LOP Deduction" : "Total Deductions"}</th>
                      {showExtra && <th className="px-3 py-2.5 text-right text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Extra / Benefits</th>}
                      <th className="px-3 py-2.5 text-right text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Net Pay</th>
                      <th className="px-3 py-2.5 text-center text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {countryEmployees.map((emp) => {
                      const dept = DEPT_COLORS[emp.department] || { bg: "bg-surface-muted", text: "text-foreground-muted" };
                      const isSelected = selectedEmployees.includes(emp.id);
                      const extraBenefits = rowExtra(emp);
                      const totalDeductions = rowTotalDeductions(emp);
                      const parts = deductionParts(emp, incomeTaxLabel, showIncomeTax);
                      // Standard: Gross Pay is the regular monthly gross and overtime sits in Extra / Benefits, so Gross + Extra - deductions = Net.
                      const grossShown = emp.monthlyGross == null || isSimple ? emp.monthlyGross : Number(emp.monthlyGross) - (Number(emp.overtime) || 0);
                      const empContribs = Object.fromEntries((emp.contribComponents || []).map((c) => [c.id, c.value]));
                      const empFmt = emp.currency ? createCurrencyFormatterForCode(emp.currency, emp.country) : fmtCurrency;
                      // Pending / Calculating: the row's batch has not come back yet (the figures are still on their way).
                      const waiting = emp.calcStatus === "pending" || emp.calcStatus === "calculating";
                      return (
                        <tr key={emp.id} className={`transition-colors ${isSelected ? "bg-primary/5 dark:bg-primary/10" : "hover:bg-background dark:hover:bg-surface-muted"}`}>
                          <td className="px-3 py-2.5">
                            <input type="checkbox" checked={isSelected} onChange={() => toggleEmployee(emp.id)} className="rounded border-border h-3.5 w-3.5 text-primary focus:ring-primary" />
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-2">
                              <Avatar name={emp.name} />
                              <div className="flex flex-col">
                                <span className="font-semibold text-foreground text-xs whitespace-nowrap">{emp.name}</span>
                                {Number(emp.overtime) > 0 && (
                                  <span className="text-[9px] font-semibold text-foreground-muted whitespace-nowrap" data-testid="overtime-line">
                                    {emp.overtimeLabel || "Overtime"}: {Number(emp.overtime).toFixed(2)}
                                  </span>
                                )}
                                {emp.overtimeNote && (
                                  <span className="max-w-[260px] text-[9px] font-semibold leading-snug text-warning" data-testid="overtime-note"
                                        title={emp.overtimeNote}>
                                    {"⚠"} {emp.overtimeNote}
                                  </span>
                                )}
                                {emp.shortDaysNote && (
                                  <span className="max-w-[260px] text-[9px] font-semibold leading-snug text-warning" data-testid="short-days-note"
                                        title={emp.shortDaysNote}>
                                    {"⚠"} {emp.shortDaysNote}
                                  </span>
                                )}
                                {emp.attendanceStatus && emp.attendanceStatus !== "unknown" && (
                                  <span className={`text-[9px] font-bold ${
                                    emp.attendanceStatus === "present" ? "text-primary" :
                                    emp.attendanceStatus === "absent" ? "text-error" :
                                    emp.attendanceStatus === "leave" ? "text-warning" :
                                    "text-foreground-muted"
                                  }`}>
                                    {emp.attendanceStatus === "present" ? "\u25cf Present" :
                                     emp.attendanceStatus === "absent" ? "\u25cf Absent" :
                                     emp.attendanceStatus === "leave" ? "\u25cf On Leave" : ""}
                                  </span>
                                )}
                              </div>
                            </div>
                          </td>
                          <td className="px-3 py-2.5">
                            <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-bold ${dept.bg} ${dept.text}`}>
                              {emp.department || "\u2014"}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 text-center whitespace-nowrap">
                            {waiting ? <CellSkeleton width="w-10" /> : emp.attendanceMissing ? (
                              <span className="text-xs font-semibold text-error" data-testid="attendance-missing-days"
                                    title="Days with attendance recorded / working days expected in this pay period">
                                {emp.attendanceMissing.recordedDays}/{emp.attendanceMissing.expectedDays} recorded
                              </span>
                            ) : emp.payableDays != null && emp.totalWorkingDays != null ? (
                              <span className={`text-xs font-semibold ${emp.prorated ? "text-amber-500" : "text-foreground-muted"}`}>
                                {emp.payableDays}/{emp.totalWorkingDays}{emp.prorated ? " \u26a0" : ""}
                              </span>
                            ) : <span className="text-xs text-foreground-muted">{"\u2014"}</span>}
                          </td>
                          <td className="px-3 py-2.5 text-right text-xs font-semibold text-foreground whitespace-nowrap">
                            {waiting ? <CellSkeleton /> : fmtCurrencyLocal(grossShown, empFmt)}
                          </td>
                          {!isSimple && showBreakdown && contributionColumns.map((col) => (
                            <td key={col.id} className="px-3 py-2.5 text-right text-xs font-semibold text-category-teal whitespace-nowrap">
                              {waiting ? <CellSkeleton width="w-12" /> : fmtCurrencyLocal(emp.blocked || emp.notCalculated || emp.attendanceMissing ? null : (empContribs[col.id] ?? 0), empFmt)}
                            </td>
                          ))}
                          {showIncomeTax && showBreakdown && (
                            <td className="px-3 py-2.5 text-right whitespace-nowrap">
                              {waiting ? <CellSkeleton width="w-12" /> : emp.monthlyTax != null && Number(emp.monthlyTax) === 0 ? (
                                <span className="text-xs font-semibold text-foreground-muted" title="Taxable income is below the tax threshold">
                                  {fmtCurrencyLocal(emp.monthlyTax, empFmt)} <span className="text-[9px] font-normal">below threshold</span>
                                </span>
                              ) : (
                                <span className="text-xs font-semibold text-error">{fmtCurrencyLocal(emp.monthlyTax, empFmt)}</span>
                              )}
                              {String(emp.country || jurisdictionCountry).toUpperCase() === "CA" && Number(emp.monthlyTax) > 0 && (emp.federalIncomeTax != null || emp.stateIncomeTax != null) && (
                                <span className="block text-[9px] text-foreground-muted">
                                  Fed {fmtCurrencyLocal(emp.federalIncomeTax, empFmt)} · Prov {fmtCurrencyLocal(emp.stateIncomeTax, empFmt)}
                                </span>
                              )}
                              {!emp.attendanceMissing && auBreakdownLines(emp, (v) => fmtCurrencyLocal(v, empFmt)).length > 0 && (
                                <details className="mt-0.5 text-left" data-testid="au-breakdown">
                                  <summary className="cursor-pointer text-[9px] font-bold text-primary">Breakdown</summary>
                                  <ul className="mt-1 min-w-[220px] space-y-0.5 rounded border border-border bg-surface p-1.5 text-[10px] font-normal text-foreground">
                                    {auBreakdownLines(emp, (v) => fmtCurrencyLocal(v, empFmt)).map((l) => (
                                      <li key={l.key} title={l.basis} className="flex justify-between gap-3">
                                        <span>{l.label}</span><span className="font-semibold">{l.value}</span>
                                      </li>
                                    ))}
                                  </ul>
                                </details>
                              )}
                              {emp.taxSlabRate && emp.taxSlabRate !== "\u2014" && emp.taxSlabRate !== "Nil" && (
                                <span className={`ml-1 text-[9px] font-bold rounded px-1 py-px ${
                                  emp.taxSlabRate.includes("87A rebate") ? "text-primary bg-primary/10" : "text-foreground-muted bg-surface-muted"
                                }`}>{emp.taxSlabRate}</span>
                              )}
                            </td>
                          )}
                          <td className="px-3 py-2.5 text-right text-xs font-semibold text-category-teal whitespace-nowrap"
                            data-testid="total-deductions"
                            title={!isSimple && totalDeductions != null && parts.length
                              ? parts.map((pt) => `${pt.label} ${fmtCurrencyLocal(pt.value, empFmt)}`).join(" · ") : undefined}>
                            {waiting ? <CellSkeleton width="w-14" /> : emp.blocked || emp.notCalculated || emp.attendanceMissing
                              ? "—"
                              : isSimple
                                ? fmtCurrencyLocal((emp.monthlyGross || 0) - (emp.monthlyNet || 0), empFmt)
                                : fmtCurrencyLocal(totalDeductions, empFmt)}
                          </td>
                          {showExtra && (
                            <td className="px-3 py-2.5 text-right text-xs font-semibold text-foreground whitespace-nowrap" data-testid="extra-benefits">
                              <span title={emp.overtimeNote || (Number(emp.overtime) > 0 ? emp.overtimeLabel : undefined) || undefined}>
                                {waiting ? <CellSkeleton width="w-12" /> : emp.blocked || emp.notCalculated || emp.attendanceMissing ? "—" : fmtCurrencyLocal(extraBenefits, empFmt)}
                                {emp.overtimeNote && <span className="ml-1 text-warning" aria-label="Overtime not paid">{"⚠"}</span>}
                              </span>
                            </td>
                          )}
                          <td className="px-3 py-2.5 text-right text-xs font-bold text-info whitespace-nowrap">
                            {waiting ? <CellSkeleton /> : fmtCurrencyLocal(emp.monthlyNet, empFmt)}
                          </td>
                          <td className="px-3 py-2.5 text-center">
                            {emp.calcStatus === "pending" ? (
                              <span title="Waiting for its turn: employees are calculated in groups"
                                    data-testid="calc-pending"
                                    className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-surface-muted text-foreground-muted whitespace-nowrap">
                                <span className="h-1.5 w-1.5 rounded-full bg-foreground-muted" />
                                Pending
                              </span>
                            ) : emp.calcStatus === "calculating" ? (
                              <span title="The server is calculating this employee's pay"
                                    data-testid="calc-calculating"
                                    className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-info/10 text-info whitespace-nowrap">
                                <Loader2 size={10} className="animate-spin" />
                                Calculating
                              </span>
                            ) : emp.calcStatus === "failed" ? (
                              <span title={emp.calcMessage ? `${emp.calcMessage} Use Recalculate to try again.` : "The calculation request failed. Use Recalculate to try again."}
                                    data-testid="calc-failed"
                                    className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-error/10 text-error cursor-help whitespace-nowrap">
                                <span className="h-1.5 w-1.5 rounded-full bg-error" />
                                Failed
                              </span>
                            ) : emp.alreadyGenerated ? (
                              <span title={emp.blockedReasonMessage || "Payroll for this period is already generated"}
                                    data-testid="already-generated"
                                    className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-info/10 text-info cursor-help whitespace-nowrap">
                                <span className="h-1.5 w-1.5 rounded-full bg-info" />
                                Already generated
                              </span>
                            ) : emp.blocked || emp.notCalculated ? (
                              <span
                                title={emp.blocked ? shortBlockedReason(emp) : (emp.blockedReasonMessage || emp.blockedReasonCode || "No calculation result")}
                                className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-error/10 text-error cursor-help"
                              >
                                <span className="h-1.5 w-1.5 rounded-full bg-error" />
                                {emp.blocked ? "Blocked" : "Not calculated"}
                              </span>
                            ) : emp.attendanceMissing ? (
                              <span
                                title="Attendance is not recorded for every working day. Record it, untick the employee, or give the admin override above."
                                data-testid="attendance-missing"
                                className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-error/10 text-error cursor-help whitespace-nowrap"
                              >
                                <span className="h-1.5 w-1.5 rounded-full bg-error" />
                                Attendance missing
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-bold bg-primary/10 text-primary whitespace-nowrap"
                                    title={emp.attendanceOverridden ? "Attendance is incomplete: paid as present under the admin override" : undefined}>
                                <span className="h-1.5 w-1.5 rounded-full bg-primary" />
                                {emp.attendanceOverridden ? "Ready (override)" : "Ready"}
                              </span>
                            )}
                            {/* Owner decision 2026-12-09: a calculated row shows Ready - no amber warning text and no
                                "Not calculated" list (both stay in the row's data / payslip record). */}
                            {emp.blocked && (emp.blockedReasonMessage || emp.blockedReasonCode) && (
                              <p className="mt-1 max-w-[240px] text-[10px] leading-tight text-error" title={shortBlockedReason(emp)}
                                 data-testid="blocked-reason">
                                {shortBlockedReason(emp)}
                              </p>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          );
        })}
      </div>
    );
  }

  const listColumns = ["Period", "Employees", "Gross", "Deductions", "Net", "Status", "Pay Date", "Actions"];

  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-surface-muted border-b border-border">
              {listColumns.map((col) => (
                <th key={col} className={`px-3 py-3.5 text-[10px] font-bold uppercase tracking-widest text-foreground-muted ${col === "Gross" || col === "Deductions" || col === "Net" || col === "Pay Date" ? "text-right" : col === "Actions" ? "text-center" : "text-left"}`}>
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {runs.map((run) => (
              <tr
                key={run.id}
                aria-selected={selectedRunId === run.id}
                className={`cursor-pointer transition-colors ${
                  highlightRunId === run.id
                    ? "bg-primary/10 shadow-[inset_3px_0_0_var(--color-primary)]"
                    : selectedRunId === run.id
                    ? "bg-primary/5 shadow-[inset_3px_0_0_var(--color-primary)] dark:bg-primary/10"
                    : "hover:bg-background dark:hover:bg-surface-muted"}`}
                onClick={() => (onRowClick ? onRowClick(run) : onSelect?.(run))}
              >
                <td className="px-3 py-4 text-xs font-semibold text-foreground whitespace-nowrap">{run.period}</td>
                <td className="px-3 py-4 text-xs text-foreground-muted">{run.employees?.toLocaleString()}</td>
                <td className="px-3 py-4 text-xs font-semibold text-foreground text-right">
                  <RunCurrencyAmount run={run} runField="gross" countryField="totalGross" fallbackFormat={(n) => fmtCurrencyLocal(n, fmtCurrency)} />
                </td>
                <td className="px-3 py-4 text-xs font-semibold text-error text-right">
                  <RunCurrencyAmount run={run} runField="deductions" countryField="totalDeductions" fallbackFormat={(n) => fmtCurrencyLocal(n, fmtCurrency)} hideZero />
                </td>
                <td className="px-3 py-4 text-xs font-bold text-primary text-right">
                  <RunCurrencyAmount run={run} runField="net" countryField="totalNet" fallbackFormat={(n) => fmtCurrencyLocal(n, fmtCurrency)} />
                </td>
                <td className="px-3 py-4">
                  <StatusBadge status={run.status} />
                </td>
                <td className="px-3 py-4 text-xs text-foreground-muted text-right">{run.payDate}</td>
                <td className="px-3 py-4">
                  <div className="flex items-center justify-center gap-1">
                    <button
                      onClick={(e) => { e.stopPropagation(); onSelect?.(run); }}
                      title="View"
                      className="rounded-[8px] p-1.5 text-foreground-muted hover:text-info hover:bg-info/10 transition-all duration-200"
                    >
                      <Eye size={14} />
                    </button>
                    <button
                      onClick={(e) => handleApproveClick(e, run)}
                      title={nextStatusLabel(run.status) ? `Advance to ${nextStatusLabel(run.status)}` : "Already at final status"}
                      disabled={!onAdvance || advancingId === run.id || !nextStatusLabel(run.status)}
                      data-highlighted={highlightRunId === run.id ? "true" : undefined}
                      className={`rounded-[8px] p-1.5 transition-all duration-200 disabled:opacity-30 disabled:cursor-not-allowed ${
                        highlightRunId === run.id && nextStatusLabel(run.status)
                          ? "animate-pulse bg-primary/15 text-primary ring-2 ring-primary shadow-[0_0_0_4px_rgba(25,197,138,0.18)]"
                          : "text-foreground-muted hover:text-primary hover:bg-primary/10"}`}
                    >
                      {advancingId === run.id ? <Loader2 size={14} className="animate-spin" /> : <CheckCircle2 size={14} />}
                    </button>
                    <button
                      onClick={(e) => { e.stopPropagation(); setConfirmDelete(run.id); }}
                      title="Delete"
                      disabled={deletingId === run.id}
                      className="rounded-[8px] p-1.5 text-foreground-muted hover:text-error hover:bg-error/10 transition-all duration-200 disabled:opacity-30 disabled:cursor-not-allowed"
                    >
                      {deletingId === run.id ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {runs.length === 0 && (
              <tr>
                <td colSpan={listColumns.length} className="px-6 py-16 text-center text-[13px] text-foreground-muted">No payroll runs found.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {confirmDelete && (
        <ConfirmDialog
          message="Are you sure you want to delete this payroll run? This action cannot be undone."
          onConfirm={() => handleDelete(confirmDelete)}
          onCancel={() => setConfirmDelete(null)}
        />
      )}
    </>
  );
}
