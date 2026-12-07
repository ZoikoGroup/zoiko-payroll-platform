import { useState } from "react";
import Modal from "../../../components/Modal";
import { btnPrimary, btnSecondary } from "./ui";
import { formatLongDate } from "./pasDates";

// Confirmation before a PAS rate is approved (the person approving may be the person who entered it). Shows what is being approved and
// asks for the tick "I have checked this against the DGFiP rate return". items: [{ key, employee, ratePct, effectiveFrom, dgfipRateId, warnings }].
export default function PasApprovalDialog({ items, title, confirmLabel, busy, onConfirm, onClose }) {
  const [checked, setChecked] = useState(false);
  const warnings = items.flatMap((i) => i.warnings || []);
  return (
    <Modal title={title} onClose={onClose} maxWidth="max-w-2xl">
      <div className="space-y-3" data-testid="pas-approval-dialog">
        <p className="text-[13px] text-foreground">
          Approving makes {items.length === 1 ? "this rate" : `these ${items.length} rates`} count for payroll. It is recorded in the audit trail with your name,
          the time, and whether you entered it yourself.
        </p>
        <div className="max-h-[40vh] overflow-auto rounded-[12px] border border-border">
          <table className="w-full" aria-label="Rates to approve">
            <thead>
              <tr className="text-left text-[11px] font-bold uppercase tracking-wider text-foreground-muted">
                <th className="px-3 py-2">Employee</th><th className="px-3 py-2">Rate</th><th className="px-3 py-2">Applies from</th><th className="px-3 py-2">DGFiP reference</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => (
                <tr key={i.key} className="border-t border-border text-[12px] text-foreground">
                  <td className="px-3 py-2">{i.employee}</td>
                  <td className="px-3 py-2">{i.ratePct == null ? "Neutral grid" : `${i.ratePct}%`}</td>
                  <td className="px-3 py-2">{formatLongDate(i.effectiveFrom)}</td>
                  <td className="px-3 py-2">{i.dgfipRateId || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {warnings.length > 0 && (
          <ul className="list-disc pl-5 text-[12px] text-warning" role="status">{[...new Set(warnings)].map((w) => <li key={w}>{w}</li>)}</ul>
        )}
        <label className="flex items-start gap-2 text-[13px] text-foreground">
          <input type="checkbox" className="mt-0.5" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
          <span>I have checked {items.length === 1 ? "this" : "these"} against the DGFiP rate return.</span>
        </label>
        <div className="flex justify-end gap-2">
          <button type="button" className={btnSecondary} onClick={onClose} disabled={busy}>Cancel</button>
          <button type="button" className={btnPrimary} disabled={!checked || busy} onClick={() => onConfirm(true)}>{confirmLabel}</button>
        </div>
      </div>
    </Modal>
  );
}
