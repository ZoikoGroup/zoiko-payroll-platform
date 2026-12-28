import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ArrowRight, CheckCircle2, ClipboardCheck, ListChecks, PlayCircle } from "lucide-react";
import { MANAGEMENT_SUBS } from "./payslipTabs";
import ConfirmDialog from "../../../../components/ConfirmDialog";
import { deletePayslip } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { LIFECYCLE } from "../payslipLifecycle";
import { btnPrimary, cardCls, EmptyRow, SectionHeader, SubTabs } from "../PayslipsUi";
import PayslipTable from "./PayslipTable";
import PayslipHistoryDrawer from "./PayslipHistoryDrawer";
import ReviewApprovalPanel from "./ReviewApprovalPanel";
import RevisePayslipDialog from "./RevisePayslipDialog";

// Payslip Management. Payslips are generated, approved and published by
// their payroll run — this tab never recalculates and never approves on its
// own; generation and approval open the existing Payroll Runs workflow.
export default function ManagementTab({ sub, onSub, data, onView, openRequests = 0, onOpenRequests }) {
  const { addToast } = useToast();
  const navigate = useNavigate();
  const [pendingDelete, setPendingDelete] = useState(null);   // { rows, done }
  const [deleting, setDeleting] = useState(false);
  const [historyOf, setHistoryOf] = useState(null);
  const [revising, setRevising] = useState(null);
  const { runs, employees, currencyOf, facets, version, reload } = data;

  async function confirmDelete() {
    const { rows, done } = pendingDelete;
    setDeleting(true);
    let failed = 0;
    for (const p of rows) {
      try { await deletePayslip(p.id); } catch { failed += 1; }
    }
    setDeleting(false);
    setPendingDelete(null);
    addToast?.(failed ? `${rows.length - failed} deleted, ${failed} failed.` : `${rows.length} payslip(s) deleted.`,
      failed === rows.length ? "error" : "success");
    done?.();
    reload();
  }

  const table = (props) => (
    <PayslipTable facets={facets} employees={employees} currencyOf={currencyOf} version={version}
      onView={onView} onHistory={setHistoryOf} onRevise={setRevising} {...props} />
  );

  return (
    <div className="space-y-4">
      <SubTabs tabs={MANAGEMENT_SUBS} active={sub} onChange={onSub} label="Payslip management sections" />

      {sub === "all" && table({ onDelete: (rows, done) => setPendingDelete({ rows, done }) })}

      {sub === "generate" && (
        <RunList
          icon={PlayCircle}
          title="Generate payslips"
          description="Payslips are generated inside a Draft payroll run from its finalised calculation — never recalculated here. The run checks attendance, prevents duplicates (one payslip per employee per run), numbers each payslip and lists any employee it could not calculate."
          runs={runs.filter((r) => r.status === "Draft")}
          emptyTitle="No Draft payroll runs"
          emptyText="Create a payroll run to generate payslips."
          action="Open run to generate"
          onOpen={() => navigate("/payroll/payroll-runs")}
          extra={<button type="button" className={btnPrimary} onClick={() => navigate("/payroll/payroll-runs")}><PlayCircle size={13} /> New payroll run</button>}
        />
      )}

      {sub === "review" && (
        <ReviewApprovalPanel runs={runs} data={data} onView={onView} onHistory={setHistoryOf}
          openRequests={openRequests} onOpenRequests={onOpenRequests} />
      )}

      {sub === "published" && (
        <>
          <p className="text-[12px] text-foreground-muted">
            Published = the payroll run is Paid or Closed. Payslips are then final and, when “Notify on payslip ready” is on
            (Policy › Email settings), emailed to each employee — see Distribution › Email History. A published payslip is
            never edited: to withdraw or replace one, use the cancel / supersede action (crossed-circle icon).
          </p>
          {table({ fixedStatuses: [LIFECYCLE.PUBLISHED], emptyTitle: "No published payslips yet" })}
        </>
      )}

      {sub === "cancelled" && (
        <>
          <p className="text-[12px] text-foreground-muted">
            Published payslips that were withdrawn (cancelled) or replaced by a later published payslip of the same employee
            (superseded). They are kept for the record, can no longer be emailed and are hidden from the employee&apos;s link.
            Reasons and differences are under Reports › Revision History. Country corrections (Hong Kong, Mexico, New Zealand)
            stay in their own country workspaces.
          </p>
          {table({ fixedStatuses: [LIFECYCLE.CANCELLED, LIFECYCLE.SUPERSEDED], emptyTitle: "No cancelled or superseded payslips" })}
        </>
      )}

      {revising && (
        <RevisePayslipDialog payslip={revising} onClose={() => setRevising(null)}
          onDone={() => { setRevising(null); reload(); }} />
      )}

      {historyOf && (
        <PayslipHistoryDrawer payslip={historyOf} currency={currencyOf(historyOf)} onClose={() => setHistoryOf(null)} />
      )}

      {pendingDelete && (
        <ConfirmDialog
          title={`Delete ${pendingDelete.rows.length} payslip(s)?`}
          message="Only payslips in Draft payroll runs can be deleted. Deleted payslips cannot be recovered; generate them again from the run if needed."
          confirmLabel="Delete" busy={deleting} onConfirm={confirmDelete} onClose={() => setPendingDelete(null)} />
      )}
    </div>
  );
}

function RunList({ icon, title, description, runs, emptyTitle, emptyText, action, onOpen, extra }) {
  return (
    <div className={`${cardCls} p-5 space-y-4`}>
      <SectionHeader icon={icon} title={title} description={description}>{extra}</SectionHeader>
      {runs.length === 0 ? (
        <EmptyRow icon={ListChecks} title={emptyTitle} text={emptyText} />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[12px]">
            <thead>
              <tr className="border-b border-border text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
                <th className="px-3 py-2.5">Run</th><th className="px-3 py-2.5">Period</th><th className="px-3 py-2.5">Pay date</th>
                <th className="px-3 py-2.5">Status</th><th className="px-3 py-2.5 text-right">Employees</th>
                <th className="px-3 py-2.5" />
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {runs.map((r) => {
                return (
                  <tr key={r.id}>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-foreground-muted">{r.runCode || r.id}</td>
                    <td className="px-3 py-2.5 font-semibold text-foreground">{r.period}</td>
                    <td className="px-3 py-2.5 text-foreground-muted">{r.payDate || "—"}</td>
                    <td className="px-3 py-2.5 text-foreground-muted">{r.status}</td>
                    <td className="px-3 py-2.5 text-right text-foreground">{r.employees ?? "—"}</td>
                    <td className="px-3 py-2.5 text-right">
                      <button type="button" onClick={() => onOpen(r)} className="inline-flex items-center gap-1 font-semibold text-primary hover:underline">
                        {action} <ArrowRight size={12} aria-hidden="true" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="flex items-center gap-1.5 text-[11px] text-foreground-muted">
        <CheckCircle2 size={12} className="text-success" aria-hidden="true" />
        Duplicate prevention: the database allows one payslip per employee per run; re-generating skips employees who already have one.
      </p>
    </div>
  );
}
