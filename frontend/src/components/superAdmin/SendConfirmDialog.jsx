import React, { useEffect, useState } from "react";
import { Loader2, Send, X } from "lucide-react";
import { getBillingRecipients } from "../../service/commandCenterService";

// A1: every action that emails a customer goes through this dialog. It lists the exact recipients,
// shows a spinner on the button and blocks double clicks. `onConfirm` does the real (send) call and may
// throw; the message is shown inside the dialog so nothing fails silently.
//   title        "Send ZP-INV-2026-000012"      what is being sent
//   organizationId  loads the billing contacts from the API (or pass `recipients` directly)
//   confirmLabel  default "Send email"
// `onSkip` (optional): for actions that do their work either way (record as signed, amend, renew) - a second
// button does the work WITHOUT emailing, so the choice is always explicit.
export default function SendConfirmDialog({ title, organizationId, recipients: given, confirmLabel = "Send email", onConfirm, onSkip, skipLabel = "Do it without emailing", onClose }) {
  const [recipients, setRecipients] = useState(given || null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (given || !organizationId) return undefined;
    let live = true;
    getBillingRecipients(organizationId)
      .then((r) => live && setRecipients(r))
      .catch((e) => live && setError(e.message || "Could not load the recipients."));
    return () => { live = false; };
  }, [organizationId, given]);

  const confirm = async (fn = onConfirm) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
      onClose(true);
    } catch (e) {
      setError(e.message || "Sending failed.");
      setBusy(false);
    }
  };

  const none = recipients && recipients.length === 0;
  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/40" role="dialog" aria-modal="true">
      <div className="w-full max-w-md rounded-xl bg-surface p-6 shadow-lg">
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-base font-semibold text-foreground">{title}</h3>
          <button type="button" onClick={() => !busy && onClose(false)} aria-label="Close" className="text-foreground-muted"><X size={16} /></button>
        </div>
        <p className="mt-3 text-sm text-foreground-secondary">This will email the customer now. It goes to:</p>
        <div className="mt-2 rounded-lg border border-border bg-surface-muted p-3 text-sm text-foreground">
          {recipients === null && !error && <span className="text-foreground-muted">Loading recipients…</span>}
          {none && <span className="text-error">No billing contact is on file for this organization. Nothing can be sent.</span>}
          {recipients && recipients.length > 0 && (
            <ul className="space-y-0.5">{recipients.map((r) => <li key={r} className="truncate" title={r}>{r}</li>)}</ul>
          )}
        </div>
        {error && <p className="mt-3 text-sm text-error">{error}</p>}
        <div className="mt-5 flex justify-end gap-3">
          <button type="button" onClick={() => onClose(false)} disabled={busy}
            className="rounded-lg bg-surface-muted px-4 py-2 text-sm font-medium text-foreground-secondary disabled:opacity-50">Cancel</button>
          {onSkip && (
            <button type="button" onClick={() => confirm(onSkip)} disabled={busy}
              className="rounded-lg border border-border px-4 py-2 text-sm font-medium text-foreground-secondary disabled:opacity-50">{skipLabel}</button>
          )}
          <button type="button" onClick={() => confirm()} disabled={busy || !recipients || none}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
            {busy ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />} {busy ? "Sending…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
