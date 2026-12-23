import { useState } from "react";
import { CheckCircle2, AlertTriangle } from "lucide-react";
import { getUsNewHireReports, markUsNewHireReportFiled } from "../../../service/payrollService";
import ConfirmDialog from "../../../components/ConfirmDialog";
import { LoadGate, Notice, cardClass, formatDate, sectionTitleClass, useLoadState } from "./reportsUi";

// US New Hire Reporting (Production-Readiness Plan Phase 5) — compliance
// TRACKING, not report generation: a Pending row is auto-created
// server-side for every new US employee (see service.create_employee's
// own auto-trigger), and an Org Admin marks it Filed once they've
// actually reported the hire to their state's registry. due_date is a
// SUGGESTED deadline (hire date + 20 days), never an authoritative legal
// deadline, since the real number of days varies by state.
//
// title/subtitle: overrides so the same component/API serves Puerto Rico's
// ASUME reporting too. The backend's NewHireReport table and
// /api/payroll/us/new-hire-reports endpoints are org-scoped only, with no
// country column/filter (see service.list_new_hire_reports), so the US and
// PR tabs list the same rows.
const FILTERS = ["Pending", "Filed", "All"];
const FETCHERS = Object.fromEntries(
  FILTERS.map((f) => [f, () => getUsNewHireReports(f === "All" ? null : f).then((d) => (Array.isArray(d) ? d : []))]),
);

function isOverdue(row) {
  if (row.status !== "Pending" || !row.dueDate) return false;
  return new Date(row.dueDate) < new Date(new Date().toDateString());
}

export default function USNewHireReportingPanel({
  title = "New Hire Reporting",
  subtitle = "Every new US employee must be reported to the state new-hire registry within a short time. " +
    "A Pending row is added automatically when a US employee is added. The due date shown is a suggestion " +
    "(hire date + 20 days) — each state sets its own deadline, so check it, and mark the row filed once you have reported it.",
} = {}) {
  const [statusFilter, setStatusFilter] = useState("Pending");
  const state = useLoadState(FETCHERS[statusFilter]);
  const rows = state.data || [];
  const [confirming, setConfirming] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function handleMarkFiled() {
    setBusy(true);
    setError("");
    try {
      await markUsNewHireReportFiled(confirming.id);
      state.reload();
    } catch (err) {
      setError(err.message || "Could not mark this hire as filed.");
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  }

  return (
    <div className="max-w-4xl space-y-4">
      <div className={cardClass}>
        <h3 className={`mb-1 ${sectionTitleClass}`}>{title}</h3>
        <p className="mb-4 text-[12px] text-foreground-secondary">{subtitle}</p>

        <div className="mb-3 flex items-center gap-2" role="group" aria-label="Show rows">
          {FILTERS.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={statusFilter === s}
              onClick={() => setStatusFilter(s)}
              className={`rounded-full px-3 py-1.5 text-[12px] font-semibold ${
                statusFilter === s ? "bg-primary text-white" : "border border-border text-foreground-secondary hover:bg-surface-muted"
              }`}
            >
              {s}
            </button>
          ))}
        </div>

        {error && <div className="mb-3"><Notice tone="error">{error}</Notice></div>}

        <LoadGate state={state} loadingText="Loading new hires…">
          {rows.length === 0 ? (
            <p className="py-8 text-center text-xs text-foreground-muted">
              {statusFilter === "Pending" ? "Nothing waiting to be reported." : statusFilter === "Filed" ? "No hires marked filed yet." : "No new hires recorded yet."}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-border-light text-left text-foreground-muted">
                    <th scope="col" className="pb-2 pr-3">Employee</th>
                    <th scope="col" className="pb-2 pr-3">Work state</th>
                    <th scope="col" className="pb-2 pr-3">Hire date</th>
                    <th scope="col" className="pb-2 pr-3">Suggested due date</th>
                    <th scope="col" className="pb-2 pr-3">Status</th>
                    <th scope="col" className="pb-2"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={r.id} className="border-b border-border-light last:border-0">
                      <td className="py-2 pr-3 font-medium text-foreground">{r.employeeName || `Employee #${r.employeeId}`}</td>
                      <td className="py-2 pr-3 text-foreground-muted">{r.workState || "—"}</td>
                      <td className="py-2 pr-3 text-foreground-muted whitespace-nowrap">{formatDate(r.hireDate)}</td>
                      <td className={`py-2 pr-3 whitespace-nowrap ${isOverdue(r) ? "font-bold text-error" : "text-foreground-muted"}`}>
                        {formatDate(r.dueDate)}
                        {isOverdue(r) && <AlertTriangle size={11} className="ml-1 inline -mt-0.5" aria-hidden="true" />}
                      </td>
                      <td className="py-2 pr-3">
                        {r.status === "Filed" ? (
                          <span className="flex items-center gap-1 text-success"><CheckCircle2 size={13} aria-hidden="true" /> Filed{r.filedDate ? ` (${formatDate(r.filedDate)})` : ""}</span>
                        ) : (
                          <span className={isOverdue(r) ? "font-semibold text-error" : "text-warning"}>{isOverdue(r) ? "Overdue" : "Pending"}</span>
                        )}
                      </td>
                      <td className="py-2">
                        {r.status !== "Filed" && (
                          <button
                            type="button"
                            onClick={() => setConfirming(r)}
                            className="rounded-md border border-border px-2.5 py-1 text-[11px] font-semibold text-foreground-secondary hover:border-primary hover:text-primary"
                          >
                            Mark filed
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </LoadGate>
      </div>
      {confirming && (
        <ConfirmDialog
          title="Mark this hire as filed?"
          message={`Confirm that you have reported ${confirming.employeeName || "this employee"} to the registry. Today is recorded as the filed date.`}
          confirmLabel="Mark filed"
          tone="neutral"
          busy={busy}
          onConfirm={handleMarkFiled}
          onClose={() => setConfirming(null)}
        />
      )}
    </div>
  );
}
