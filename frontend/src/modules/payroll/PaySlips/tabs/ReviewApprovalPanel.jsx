import { useEffect, useState } from "react";
import { CheckCircle2, ClipboardCheck, CornerUpLeft, History, ListChecks, X } from "lucide-react";
import ConfirmDialog from "../../../../components/ConfirmDialog";
import { approveRun, getRunStatusHistory, returnRunToDraft } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { btnGhost, btnPrimary, cardCls, EmptyRow, SectionHeader } from "../PayslipsUi";
import DeductionCheckDialog from "../DeductionCheckDialog";
import PayslipTable from "./PayslipTable";
import RunHistoryList from "./RunHistoryList";

const MIN_REASON = 10;

// The next step of the existing run workflow, as the operator sees it.
const NEXT_STEP = {
  Review: { label: "Approve", note: "Approves the run's payslips and freezes their template." },
  Approved: { label: "Authorize", note: "Authorizes the approved run for payment." },
  Authorized: {
    label: "Mark as paid (publish)",
    note: "Publishes the payslips: they become final and, when “Notify on payslip ready” is on, are emailed to each employee.",
  },
};

// Review & Approval on the payroll-run workflow (no second approval layer):
// pick a run, check its payslips (with the previous-month comparison),
// advance it one step, or return it to Draft with a reason.
// Employee requests (duplicate copies, corrections) are not approvals of a
// run; they live in Distribution & Employee Services › Employee Requests.
function RequestsPointer({ openRequests, onOpenRequests }) {
  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-border bg-surface-muted/50 px-4 py-3 text-[12px] text-foreground-muted">
      <span>
        Employee requests (duplicate copies, corrections) are answered in Distribution &amp; Employee Services › Employee Requests
        {openRequests ? <strong className="text-foreground"> · {openRequests} open</strong> : null}.
      </span>
      {onOpenRequests && (
        <button type="button" className={btnGhost} onClick={onOpenRequests}>Open employee requests</button>
      )}
    </div>
  );
}

// Check deductions (moved here from the Payslips dashboard's Quick actions, 2027-01-01): the read-only Total Deductions check.
function CheckDeductionsButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className={btnGhost} onClick={() => setOpen(true)} data-testid="check-deductions"><ClipboardCheck size={13} /> Check deductions</button>
      {open && <DeductionCheckDialog onClose={() => setOpen(false)} />}
    </>
  );
}

export default function ReviewApprovalPanel({ runs, data, onView, onHistory, openRequests = 0, onOpenRequests }) {
  const { addToast } = useToast();
  const candidates = runs.filter((r) => NEXT_STEP[r.status]);
  const [selectedId, setSelectedId] = useState(null);
  const run = candidates.find((r) => r.id === selectedId) || candidates[0] || null;
  const [history, setHistory] = useState({ runId: null, events: [] });
  const [historyVersion, setHistoryVersion] = useState(0);
  const [confirming, setConfirming] = useState(false);
  const [returning, setReturning] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!run) return undefined;
    let cancelled = false;
    getRunStatusHistory(run.id)
      .then((events) => { if (!cancelled) setHistory({ runId: run.id, events: events || [] }); })
      .catch(() => { if (!cancelled) setHistory({ runId: run.id, events: [] }); });
    return () => { cancelled = true; };
  }, [run, historyVersion]);

  if (!run) {
    return (
      <div className={`${cardCls} p-5`}>
        <SectionHeader icon={ClipboardCheck} title="Review & approval"
          description="Payslips are approved with their payroll run. Runs appear here once they are submitted for review (Payroll Runs › Submit for review).">
          <CheckDeductionsButton />
        </SectionHeader>
        <EmptyRow icon={ListChecks} title="Nothing waiting for review or approval" />
        <RequestsPointer openRequests={openRequests} onOpenRequests={onOpenRequests} />
      </div>
    );
  }

  const step = NEXT_STEP[run.status];
  const done = () => { setBusy(false); setHistoryVersion((v) => v + 1); data.reload(); };

  async function advance() {
    setBusy(true);
    try {
      await approveRun(run.id, run.status);
      addToast?.(`${run.period}: ${step.label.toLowerCase()} done.`, "success");
    } catch (err) {
      addToast?.(err.message || "The run could not be advanced.", "error");
    } finally {
      setConfirming(false);
      done();
    }
  }

  async function sendBack() {
    setBusy(true);
    try {
      await returnRunToDraft(run.id, reason.trim());
      addToast?.(`${run.period} returned to Draft.`, "success");
      setReturning(false);
      setReason("");
    } catch (err) {
      addToast?.(err.message || "The run could not be returned.", "error");
    } finally {
      done();
    }
  }

  return (
    <div className="space-y-4">
      <div className={`${cardCls} p-5 space-y-4`}>
        <SectionHeader icon={ClipboardCheck} title="Review & approval"
          description="Payslips are approved with their payroll run: Review → Approved → Authorized → Paid (published). Check the payslips below — “View history” compares each with the employee's previous payslip — then advance the run, or return it to Draft with a reason.">
          <CheckDeductionsButton />
        </SectionHeader>
        <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Payroll run">
          {candidates.map((r) => (
            <button key={r.id} type="button" role="radio" aria-checked={r.id === run.id} onClick={() => setSelectedId(r.id)}
              className={`rounded-[12px] border px-3 py-2 text-left text-[12px] ${r.id === run.id ? "border-primary bg-primary/5" : "border-border hover:border-primary/40"}`}>
              <span className="block font-semibold text-foreground">{r.period}</span>
              <span className="text-foreground-muted">{r.runCode || r.id} · {r.status} · {r.employees ?? "—"} employees</span>
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-border p-4">
          <div className="text-[12px]">
            <p className="font-bold text-foreground">{run.period} — {run.status}</p>
            <p className="text-foreground-muted">
              {run.approvedBy ? `Approved by ${run.approvedBy}${run.approvedAt ? ` on ${new Date(run.approvedAt).toLocaleDateString()}` : ""}. ` : ""}
              {run.authorizedBy ? `Authorized by ${run.authorizedBy}. ` : ""}
              Next: {step.note}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {run.status === "Review" && (
              <button type="button" className={btnGhost} disabled={busy} onClick={() => setReturning(true)}>
                <CornerUpLeft size={13} /> Return to Draft
              </button>
            )}
            <button type="button" className={btnPrimary} disabled={busy} onClick={() => setConfirming(true)}>
              <CheckCircle2 size={13} /> {step.label}
            </button>
          </div>
        </div>

        {returning && (
          <div className="space-y-2 rounded-[12px] border border-warning/40 bg-warning/5 p-4">
            <label htmlFor="return-reason" className="block text-[12px] font-semibold text-foreground">
              Why is this run going back to Draft? (required, at least {MIN_REASON} characters — recorded in the approval history)
            </label>
            <textarea id="return-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000}
              className="w-full rounded-[10px] border border-border bg-surface p-2.5 text-[12px] text-foreground focus:border-primary focus:outline-none" />
            <div className="flex justify-end gap-2">
              <button type="button" className={btnGhost} onClick={() => { setReturning(false); setReason(""); }} disabled={busy}><X size={12} /> Cancel</button>
              <button type="button" className={btnPrimary} onClick={sendBack} disabled={busy || reason.trim().length < MIN_REASON}>
                <CornerUpLeft size={12} /> {busy ? "Returning…" : "Return to Draft"}
              </button>
            </div>
          </div>
        )}

        <div>
          <p className="mb-2 flex items-center gap-1.5 text-[12px] font-bold text-foreground"><History size={13} /> Approval history</p>
          {history.runId === run.id ? <RunHistoryList events={history.events} /> : <p className="text-[12px] text-foreground-muted">Loading…</p>}
        </div>
      </div>

      <PayslipTable facets={data.facets} employees={data.employees} currencyOf={data.currencyOf}
        version={`${data.version}-${run.id}-${run.status}`} runId={run.id} onView={onView} onHistory={onHistory}
        emptyTitle="This run has no payslips" />

      {confirming && (
        <ConfirmDialog title={`${step.label} ${run.period}?`} message={step.note} confirmLabel={step.label}
          busy={busy} onConfirm={advance} onClose={() => setConfirming(false)} />
      )}
    </div>
  );
}
