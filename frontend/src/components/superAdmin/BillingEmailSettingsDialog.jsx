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

  const toggle = async (t) => {
    if (reason.trim().length < 5) { setNote("Enter a reason (at least 5 characters) before changing a switch."); return; }
    setBusy(t.key); setNote("");
    try {
      const d = await updateBillingEmailSetting(t.key, !t.enabled, reason.trim());
      setTypes(d.types || []);
      setNote(`${t.label}: ${!t.enabled ? "ON" : "OFF"}.`);
    } catch (e) {
      setNote(e?.message || "Could not save the change.");
    } finally { setBusy(""); }
  };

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
      <label className="mb-3 block text-sm font-medium text-foreground">
        Reason for a change
        <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Pausing while wording is reviewed"
               className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
      </label>
      {note && <p className="mb-2 text-xs text-foreground-secondary" role="status">{note}</p>}
      {!types ? <p className="text-sm text-foreground-muted">Loading…</p> : (
        <ul className="divide-y divide-border-light">
          {types.map((t) => (
            <li key={t.key} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="text-sm text-foreground">{t.label}</span>
              <span className="flex items-center gap-2">
                <button type="button" role="switch" aria-checked={t.enabled} aria-label={`${t.label} email`} disabled={busy === t.key}
                        onClick={() => toggle(t)}
                        className={`rounded-full border px-3 py-0.5 text-xs font-semibold ${t.enabled ? "border-success/40 bg-success-light text-success" : "border-border bg-surface-muted text-foreground-muted"}`}>
                  {t.enabled ? "ON" : "OFF"}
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
