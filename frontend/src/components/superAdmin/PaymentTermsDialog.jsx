import { useEffect, useState } from "react";
import Modal from "../Modal";
import SetByLine from "./SetByLine";
import { getPaymentTerms, updatePaymentTerms } from "../../service/commandCenterService";

// Zoiko-issued invoices fall due issue date + these days. Card invoices keep Stripe's due date.
export default function PaymentTermsDialog({ onClose, onSaved }) {
  const [settings, setSettings] = useState(null);
  const [days, setDays] = useState("");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getPaymentTerms()
      .then((res) => { if (live) { setSettings(res); setDays(String(res.days)); } })
      .catch((e) => live && setError(e?.message || "Could not load the payment terms."));
    return () => { live = false; };
  }, []);

  const save = async (e) => {
    e.preventDefault();
    if (saving) return;
    if (!/^\d+$/.test(days) || Number(days) > 120) { setError("Enter a whole number of days from 0 to 120."); return; }
    if (reason.trim().length < 5) { setError("Give a reason of at least 5 characters."); return; }
    setSaving(true);
    setError("");
    try {
      const res = await updatePaymentTerms(Number(days), reason);
      onSaved?.(res);
      onClose();
    } catch (err) {
      setError(err?.message || "Could not save the payment terms.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Default payment terms" onClose={onClose} maxWidth="max-w-md">
      {!settings && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {settings && (
        <form onSubmit={save} className="space-y-4">
          <label className="block text-sm font-medium text-foreground">
            Default payment terms (days, 0 to 120)
            <input type="number" min="0" max="120" step="1" required value={days} onChange={(e) => setDays(e.target.value)}
                   className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
          </label>
          <p className="text-xs text-foreground-muted">
            Due date = issue date + these days (default {settings.default_days}). An order form can set its own terms.
            Card invoices keep Stripe&apos;s due date. Invoices already issued do not change.
          </p>
          <label className="block text-sm font-medium text-foreground">
            Reason for the change
            <input required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Recorded in the audit trail"
                   className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
          </label>
          {error && <p className="text-xs text-error">{error}</p>}
          <SetByLine setBy={settings.set_by} />
          <div className="flex justify-end gap-3">
            <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-2 text-sm">Cancel</button>
            <button type="submit" disabled={saving} className="rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">Save</button>
          </div>
        </form>
      )}
      {!settings && error && <p className="text-xs text-error">{error}</p>}
    </Modal>
  );
}
