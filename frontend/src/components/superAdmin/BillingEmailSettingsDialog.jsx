import { useEffect, useState } from "react";
import Modal from "../Modal";
import { getBillingEmailSettings, sendBillingEmailTest, updateBillingEmailSetting } from "../../service/commandCenterService";

// One row per billing email type: an on/off switch (all ON by default, every change audited) and a
// "Send test to me" sample that goes only to the logged-in Super Admin. Dunning notices have their own switch.
export default function BillingEmailSettingsDialog({ onClose }) {
  const [types, setTypes] = useState(null);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    let live = true;
    getBillingEmailSettings()
      .then((d) => live && setTypes(d.types || []))
      .catch((e) => live && setNote(e?.message || "Could not load the billing email settings."));
    return () => { live = false; };
  }, []);

  // D7: a switch never changes on a bare click - it opens a small confirm with a reason for THAT change.
  const [pending, setPending] = useState(null);
  const confirmToggle = async (e) => {
    e.preventDefault();
    const t = pending;
    if (!t || busy) return;
    if (reason.trim().length < 5) { setNote("Enter a reason (at least 5 characters)."); return; }
    setBusy(t.key); setNote("");
    try {
      const d = await updateBillingEmailSetting(t.key, !t.enabled, reason.trim());
      setTypes(d.types || []);
      setNote(`${t.label}: ${!t.enabled ? "ON" : "OFF"}.`);
      setPending(null); setReason("");
    } catch (err) {
      setNote(err?.message || "Could not save the change.");
    } finally { setBusy(""); }
  };
  const toggle = (t) => { setPending(t); setReason(""); setNote(""); };

  const test = async (t) => {
    setBusy(`test:${t.key}`); setNote("");
    try {
      const r = await sendBillingEmailTest(t.key);
      setNote(`Sample "${t.label}" sent to ${r.sent_to} (only you).`);
    } catch (e) {
      setNote(e?.message || "Could not send the test.");
    } finally { setBusy(""); }
  };

  return (
    <Modal title="Billing emails" onClose={onClose} maxWidth="max-w-2xl">
      <p className="mb-3 text-xs text-foreground-muted">
        Each email also rings the bell for the organization&apos;s admins. Turning a type OFF stops both. Dunning notices are a separate switch (Dunning policy).
      </p>
      {pending && (
        <form onSubmit={confirmToggle} className="mb-3 space-y-2 rounded-lg border border-warning bg-warning/10 p-3">
          <p className="text-sm font-medium text-foreground">
            Turn &ldquo;{pending.label}&rdquo; {pending.enabled ? "OFF" : "ON"}?
            {pending.enabled && <span className="block text-xs font-normal text-foreground-muted">Customers will stop getting this email and its bell notice.</span>}
          </p>
          <label htmlFor="be-reason" className="block text-xs text-foreground-muted">Reason (required, recorded in the audit log)</label>
          <input id="be-reason" autoFocus required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)}
                 className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setPending(null)} className="rounded-lg border border-border px-3 py-1.5 text-xs">Cancel</button>
            <button type="submit" disabled={!!busy} className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Confirm</button>
          </div>
        </form>
      )}
      {note && <p className="mb-2 text-xs text-foreground-secondary" role="status">{note}</p>}
      {!types ? <p className="text-sm text-foreground-muted">Loading…</p> : (
        <ul className="divide-y divide-border-light">
          {types.map((t) => (
            <li key={t.key} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-sm text-foreground">{t.label}</span>
              <span className="flex items-center gap-2">
                <button type="button" role="switch" aria-checked={t.enabled} aria-label={`${t.label} email: ${t.enabled ? "on" : "off"}`} disabled={busy === t.key}
                        onClick={() => toggle(t)}
                        className={`relative h-6 w-11 rounded-full transition-colors disabled:opacity-50 ${t.enabled ? "bg-primary" : "bg-border"}`}>
                  <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-all ${t.enabled ? "left-[22px]" : "left-0.5"}`} />
                </button>
                <button type="button" disabled={busy === `test:${t.key}`} onClick={() => test(t)}
                        className="rounded-lg border border-border px-2 py-0.5 text-xs text-foreground-secondary hover:bg-surface-muted">
                  Send test to me
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
