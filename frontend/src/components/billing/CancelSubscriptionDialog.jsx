import { useState } from "react";
import { Loader2 } from "lucide-react";

const CANCEL_REASONS = [
  "Too expensive",
  "Missing features",
  "Switching to another product",
  "No longer need payroll",
  "Temporary pause",
  "Other",
];

/** Cancel at period end: the customer can say why; the reason and comment are emailed to the Super Admins. */
export function CancelSubscriptionDialog({ periodEnd, busy, onConfirm, onClose }) {
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-labelledby="cancel-sub-title">
      <div className="w-full max-w-lg rounded-xl bg-surface p-6 shadow-lg">
        <h3 id="cancel-sub-title" className="text-lg font-semibold text-foreground">Cancel your subscription?</h3>
        <p className="mt-1 text-sm text-foreground-secondary">
          Your plan will not renew. You keep full access{periodEnd ? ` until ${periodEnd}` : " until the end of the current billing period"}.
        </p>
        <label className="mt-4 block text-sm font-medium text-foreground" htmlFor="cancel-reason">Why are you cancelling? (optional)</label>
        <select
          id="cancel-reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground"
        >
          <option value="">Choose a reason</option>
          {CANCEL_REASONS.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <label className="mt-3 block text-sm font-medium text-foreground" htmlFor="cancel-comment">Anything we should know? (optional)</label>
        <textarea
          id="cancel-comment"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          maxLength={2000}
          rows={3}
          className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground"
        />
        <div className="mt-6 flex justify-end gap-3">
          <button type="button" onClick={onClose} disabled={busy}
            className="rounded-lg bg-surface-muted px-4 py-2 text-sm font-medium text-foreground-secondary hover:bg-border-light disabled:opacity-50">
            Keep my plan
          </button>
          <button type="button" onClick={() => onConfirm({ reason, comment })} disabled={busy}
            className="inline-flex items-center gap-2 rounded-lg bg-danger px-4 py-2 text-sm font-medium text-white hover:brightness-95 disabled:opacity-50">
            {busy && <Loader2 size={14} className="animate-spin" />}
            {busy ? "Cancelling…" : "Cancel subscription"}
          </button>
        </div>
      </div>
    </div>
  );
}
