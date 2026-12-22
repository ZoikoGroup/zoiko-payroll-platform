import { useState } from "react";
import Modal from "../Modal";

// A small in-app "why?" dialog (replaces window.prompt). The reason is required (min 5 characters) and the caller is
// told only once it is valid. `onConfirm(reason)` may be async; errors it throws are shown here and the dialog stays open.
export default function ReasonDialog({ title, body, confirmLabel = "Confirm", danger = false, onConfirm, onClose }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (reason.trim().length < 5) { setError("Give a reason of at least 5 characters."); return; }
    setBusy(true); setError("");
    try { await onConfirm(reason.trim()); onClose(); }
    catch (err) { setError(err?.message || "That did not work."); setBusy(false); }
  };
  return (
    <Modal title={title} onClose={onClose} maxWidth="max-w-md">
      <form onSubmit={submit} className="space-y-3">
        {body && <p className="text-sm text-foreground-secondary">{body}</p>}
        <label htmlFor="rd-reason" className="block text-sm font-medium text-foreground">Reason (required, recorded in the audit log)</label>
        <input id="rd-reason" autoFocus value={reason} onChange={(e) => setReason(e.target.value)}
               className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
        {error && <p role="alert" className="text-xs text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-2 text-sm">Cancel</button>
          <button type="submit" disabled={busy} className={`rounded-lg px-3 py-2 text-sm font-semibold text-white disabled:opacity-50 ${danger ? "bg-error" : "bg-primary"}`}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}
