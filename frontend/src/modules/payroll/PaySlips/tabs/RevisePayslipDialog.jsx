import { useEffect, useState } from "react";
import { Ban, GitCompare, TriangleAlert } from "lucide-react";
import { cancelPayslip, getReplacementCandidates, supersedePayslip } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { btnPrimary, selectCls } from "../PayslipsUi";

// Cancel or supersede ONE published payslip (Payslips phase 6). The payslip
// itself is never edited or deleted, and nothing in payroll is reversed:
// payments, YTD and filings change only through a correction payroll run.
const MIN_REASON = 10;

export default function RevisePayslipDialog({ payslip, onClose, onDone }) {
  const { addToast } = useToast();
  const [mode, setMode] = useState("supersede");
  const [reason, setReason] = useState("");
  const [replacement, setReplacement] = useState("");
  const [candidates, setCandidates] = useState({ id: null, items: [], error: null });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getReplacementCandidates(payslip.id)
      .then((items) => { if (!cancelled) setCandidates({ id: payslip.id, items: items || [], error: null }); })
      .catch((err) => { if (!cancelled) setCandidates({ id: payslip.id, items: [], error: err.message || "Could not load payslips." }); });
    return () => { cancelled = true; };
  }, [payslip.id]);

  const loading = candidates.id !== payslip.id;
  const reasonOk = reason.trim().length >= MIN_REASON;
  const canSave = reasonOk && (mode === "cancel" || replacement) && !saving;

  async function save() {
    setSaving(true);
    try {
      if (mode === "cancel") await cancelPayslip(payslip.id, reason.trim());
      else await supersedePayslip(payslip.id, Number(replacement), reason.trim());
      addToast?.(mode === "cancel" ? "Payslip cancelled. It is kept for the record." : "Payslip marked as superseded by its replacement.", "success");
      onDone?.();
    } catch (err) {
      addToast?.(err.message || "The payslip could not be updated.", "error");
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Cancel or supersede payslip">
      <div className="w-full max-w-lg space-y-4 rounded-xl bg-surface p-6 shadow-lg">
        <div>
          <h3 className="text-[16px] font-bold text-foreground">Cancel or supersede a published payslip</h3>
          <p className="text-[12px] text-foreground-muted">
            {payslip.employee} · {payslip.period} · {payslip.payslipNumber || `#${payslip.id}`}
          </p>
        </div>

        <div className="flex gap-2" role="radiogroup" aria-label="What to do">
          {[["supersede", GitCompare, "Superseded by a correction"], ["cancel", Ban, "Cancel (withdraw)"]].map(([value, Icon, label]) => (
            <button key={value} type="button" role="radio" aria-checked={mode === value} onClick={() => setMode(value)}
              className={`flex flex-1 items-center justify-center gap-1.5 rounded-[10px] border px-3 py-2 text-[12px] font-semibold ${
                mode === value ? "border-primary bg-primary/5 text-primary" : "border-border text-foreground-muted hover:bg-surface-muted"}`}>
              <Icon size={13} aria-hidden="true" /> {label}
            </button>
          ))}
        </div>

        {mode === "supersede" && (
          <label className="block text-[12px] font-semibold text-foreground-muted">Replacement payslip
            {loading ? (
              <p className="mt-1 text-[12px] font-normal">Loading…</p>
            ) : candidates.error ? (
              <p className="mt-1 text-[12px] font-normal text-error">{candidates.error}</p>
            ) : candidates.items.length === 0 ? (
              <p className="mt-1 text-[12px] font-normal">
                No published payslip of this employee can replace it yet. Run a correction (or off-cycle) payroll run for the
                employee, approve and pay it as usual, then come back here.
              </p>
            ) : (
              <select value={replacement} onChange={(e) => setReplacement(e.target.value)} className={`${selectCls} mt-1 w-full`}>
                <option value="">Choose the corrected payslip…</option>
                {candidates.items.map((c) => (
                  <option key={c.id} value={c.id}>{c.period} · {c.runCode} · {c.payslipNumber || `#${c.id}`} · paid {c.payDate || "—"}</option>
                ))}
              </select>
            )}
          </label>
        )}

        <label className="block text-[12px] font-semibold text-foreground-muted">Reason (required)
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={1000}
            placeholder={mode === "cancel" ? "e.g. Issued to the wrong employee" : "e.g. HRA corrected in the June correction run"}
            className={`${selectCls} mt-1 w-full`} />
        </label>
        {!reasonOk && reason.length > 0 && <p className="text-[11px] text-error">At least {MIN_REASON} characters.</p>}

        <p className="flex gap-2 rounded-[10px] bg-warning/10 p-3 text-[11px] text-foreground">
          <TriangleAlert size={14} className="mt-0.5 shrink-0 text-warning" aria-hidden="true" />
          This only marks the payslip document. The payroll run, payments, year-to-date totals and statutory filings are not
          reversed — use a correction payroll run for that. The payslip is kept, can no longer be emailed, and disappears from the
          employee&apos;s payslip link. This cannot be undone.
        </p>

        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-[8px] px-3 py-1.5 text-[12px] font-semibold text-foreground-muted hover:bg-surface-muted">Close</button>
          <button type="button" onClick={save} disabled={!canSave} className={btnPrimary}>
            {saving ? "Saving…" : mode === "cancel" ? "Cancel payslip" : "Mark as superseded"}
          </button>
        </div>
      </div>
    </div>
  );
}
