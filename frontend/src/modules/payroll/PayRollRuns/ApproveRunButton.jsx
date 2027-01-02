import { useRef, useState } from "react";
import { CheckCircle2, Loader2 } from "lucide-react";
import { approveRun } from "../../../service/payrollService";
import { useToast } from "../ToastContext";

// The wizard's "Submit Payroll Run": moves the run one step on the server (Draft -> Review) and reports success only
// after the server confirmed it. `expectedStatus` is the status on screen: when the run has already moved on (a double
// click, a retry, another tab) the server refuses with RUN_STATUS_CHANGED instead of moving it a second step, and
// onAlreadyMoved lets the screen show the run's real state.
export default function ApproveRunButton({ runId, expectedStatus, onApproved, onAlreadyMoved, onBusyChange, disabled = false, className = "" }) {
  const { addToast } = useToast();
  const [approving, setApproving] = useState(false);
  const busyRef = useRef(false);            // a second click before React re-renders the disabled button

  const setBusy = (value) => {
    busyRef.current = value;
    setApproving(value);
    onBusyChange?.(value);
  };

  const handleApprove = async (e) => {
    e?.stopPropagation();
    if (busyRef.current || disabled) return;
    setBusy(true);
    try {
      await approveRun(runId, expectedStatus);
      addToast?.("Payroll run submitted for review.", "success");
      setBusy(false);
      if (onApproved) onApproved(runId);
    } catch (err) {
      setBusy(false);
      if (err?.errorCode === "RUN_STATUS_CHANGED" && onAlreadyMoved) {
        addToast?.(err.message, "info");
        onAlreadyMoved(runId);
        return;
      }
      addToast?.(err?.message || "Failed to approve payroll run.", "error");
    }
  };

  return (
    <button
      onClick={handleApprove}
      disabled={disabled || approving}
      aria-busy={approving}
      data-testid="submit-payroll-run"
      className={`flex items-center gap-2 rounded-[12px] px-5 py-2.5 text-[13px] font-bold transition-all duration-200 ${
        disabled || approving
          ? "opacity-50 cursor-not-allowed bg-surface-muted text-foreground-muted"
          : "bg-primary text-white hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px]"
      } ${className}`}
    >
      {approving ? (
        <Loader2 size={14} className="animate-spin text-primary" />
      ) : (
        <CheckCircle2 size={14} />
      )}
      {approving ? "Submitting Payroll…" : "Submit Payroll Run"}
    </button>
  );
}
