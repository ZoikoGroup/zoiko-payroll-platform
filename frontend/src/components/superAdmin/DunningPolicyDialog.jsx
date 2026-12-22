import { useEffect, useState } from "react";
import Modal from "../Modal";
import DunningWordingDialog from "./DunningWordingDialog";
import SetByLine from "./SetByLine";
import { getDunningPolicy, updateDunningPolicy } from "../../service/commandCenterService";

// Days are counted from the invoice DUE DATE (day 0 = the due date). Negative reminder days (before the due date) only
// fire where an invoice has a due date.
const STAGES = [
  { day: "restrict_expansion_day", warn: "restrict_expansion_warning_day", label: "Pause new entities & jurisdictions" },
  { day: "restrict_new_runs_day", warn: "restrict_new_runs_warning_day", label: "Pause new payroll runs" },
  { day: "read_only_day", warn: "read_only_warning_day", label: "Make workspace read-only" },
];

const parseOffsets = (text) =>
  text.split(",").map((s) => s.trim()).filter(Boolean).map(Number);

export default function DunningPolicyDialog({ onClose, onSaved }) {
  const [policy, setPolicy] = useState(null);
  const [meta, setMeta] = useState({ overdue: 0, setBy: null });
  const [confirmOn, setConfirmOn] = useState(false);
  const [defaults, setDefaults] = useState(null);
  const [offsets, setOffsets] = useState("");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [wasOn, setWasOn] = useState(false);
  const [wordingOpen, setWordingOpen] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getDunningPolicy()
      .then((res) => {
        if (!live) return;
        setPolicy(res.policy);
        setDefaults(res.defaults);
        setMeta({ overdue: res.overdue_org_count || 0, setBy: res.set_by });
        setWasOn(!!res.policy.notices_enabled);
        setOffsets(res.policy.reminder_offsets_days.join(", "));
      })
      .catch((e) => live && setError(e?.message || "Could not load the dunning policy."));
    return () => { live = false; };
  }, []);

  const setNum = (key, value) => setPolicy((p) => ({ ...p, [key]: value === "" ? "" : Number(value) }));

  const save = async (e) => {
    e.preventDefault();
    if (saving) return;
    const list = parseOffsets(offsets);
    if (!list.length || list.some((n) => !Number.isInteger(n))) {
      setError("Reminder days must be whole numbers separated by commas, e.g. -3, 0, 3, 7.");
      return;
    }
    if (list.some((n) => n < -30 || n > 120)) { setError("Reminder days must be between -30 and 120."); return; }
    const p = policy;
    if (![p.restrict_expansion_day, p.restrict_new_runs_day, p.read_only_day, p.restrict_expansion_warning_day, p.restrict_new_runs_warning_day, p.read_only_warning_day]
      .every((n) => Number.isInteger(n) && n >= 1 && n <= 365)) { setError("Every restriction and warning day must be a whole number from 1 to 365."); return; }
    if (!(p.restrict_expansion_day < p.restrict_new_runs_day && p.restrict_new_runs_day < p.read_only_day)) {
      setError("Restrictions must come in order: pause new entities first, then new payroll runs, then read-only."); return;
    }
    const early = STAGES.find((s) => p[s.warn] >= p[s.day]);
    if (early) { setError(`${early.label}: the warning email day must be before the day the restriction applies.`); return; }
    if (policy.notices_enabled && !wasOn && !confirmOn) { setConfirmOn(true); return; }
    setConfirmOn(false);
    setSaving(true);
    setError("");
    try {
      const res = await updateDunningPolicy({ ...policy, reminder_offsets_days: list }, reason);
      onSaved?.(res.policy);
      onClose();
    } catch (err) {
      setError(err?.message || "Could not save the dunning policy.");
    } finally {
      setSaving(false);
    }
  };

  const input = "w-24 rounded-lg border border-border bg-surface px-2 py-1.5 text-sm text-foreground";

  return (
    <Modal title="Dunning policy" onClose={onClose} maxWidth="max-w-2xl">
      {!policy && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {policy && (
        <form onSubmit={save} className="space-y-5">
          <p className="text-sm text-foreground-muted">
            When a payment is overdue, customers get reminders and a warning email before each
            restriction. An organization is never restricted until its warning email has been sent
            and the notice period has passed. All days count from the invoice due date (day 0 is the due date; a negative day is before it). Only an old invoice with no due date falls back to the first failed payment.
          </p>
          <div className={`rounded-lg border p-3 ${policy.notices_enabled ? "border-warning bg-warning/10" : "border-border bg-surface-muted"}`}>
            <label htmlFor="dp-enabled" className="flex items-start gap-3 text-sm font-medium text-foreground">
              <input id="dp-enabled" type="checkbox" className="mt-1" checked={!!policy.notices_enabled}
                onChange={(e) => setPolicy((p) => ({ ...p, notices_enabled: e.target.checked }))} />
              <span>Send dunning notices</span>
            </label>
            <p className="mt-2 text-xs text-foreground-muted">
              {policy.notices_enabled
                ? "ON: customers with overdue payments will receive real emails, and restrictions will be applied on the schedule below. Organizations already partway through dunning keep their current stage and their clock restarts from the moment you save."
                : "OFF (default): no dunning emails are sent and no organization is moved to a stricter stage. Overdue organizations stay exactly where they are."}
            </p>
            <p className="mt-1 text-xs text-foreground-muted">
              Before switching this on, read and confirm the email wording customers will receive. You are the approver.
            </p>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3">
            <p className="text-sm text-foreground-secondary">The four dunning emails: preview, edit and confirm the wording.</p>
            <button type="button" onClick={() => setWordingOpen(true)} className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium text-foreground hover:bg-surface-muted">Email wording</button>
          </div>
          <div>
            <label htmlFor="dp-offsets" className="block text-sm font-medium text-foreground">Reminder emails (days from the due date, -30 to 120)</label>
            <input id="dp-offsets" value={offsets} onChange={(e) => setOffsets(e.target.value)}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
            <p className="mt-1 text-xs text-foreground-muted">
              Default: {defaults?.reminder_offsets_days.join(", ")}. Negative = before due (needs an invoice due date).
            </p>
          </div>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-foreground-muted">
                <th className="py-1 font-medium">Restriction</th>
                <th className="py-1 font-medium">Warning email (days after due date)</th>
                <th className="py-1 font-medium">Restriction applies (days after due date)</th>
              </tr>
            </thead>
            <tbody>
              {STAGES.map((s) => (
                <tr key={s.day} className="border-t border-border">
                  <td className="py-2 text-foreground">{s.label}</td>
                  <td className="py-2">
                    <input type="number" min="1" max="365" aria-label={`${s.label}: warning day`} className={input}
                      value={policy[s.warn]} onChange={(e) => setNum(s.warn, e.target.value)} />
                  </td>
                  <td className="py-2">
                    <input type="number" min="1" max="365" aria-label={`${s.label}: restriction day`} className={input}
                      value={policy[s.day]} onChange={(e) => setNum(s.day, e.target.value)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div>
            <label htmlFor="dp-reason" className="block text-sm font-medium text-foreground">Reason for change</label>
            <input id="dp-reason" required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="Recorded in the audit trail"
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
          </div>
          {error && <p role="alert" className="text-sm text-error">{error}</p>}
          <SetByLine setBy={meta.setBy} />
          {confirmOn && (
            <div role="alertdialog" aria-label="Switch dunning notices on" className="rounded-lg border border-warning bg-warning/10 p-3 text-sm">
              <p className="font-medium text-foreground">Switch dunning notices ON?</p>
              <p className="mt-1 text-foreground-secondary">
                {meta.overdue === 0 ? "No organization is overdue right now, so nobody would be emailed today."
                  : `${meta.overdue} organization${meta.overdue === 1 ? " is" : "s are"} overdue right now and could receive real emails on the schedule above.`}
              </p>
              <div className="mt-2 flex justify-end gap-2">
                <button type="button" onClick={() => setConfirmOn(false)} className="rounded-lg border border-border px-3 py-1.5 text-xs">Not yet</button>
                <button type="submit" className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white">Yes, switch on and save</button>
              </div>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-sm text-foreground-secondary hover:bg-surface-muted">Cancel</button>
            <button type="submit" disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60">
              {saving ? "Saving…" : "Save policy"}
            </button>
          </div>
        </form>
      )}
      {!policy && error && <p role="alert" className="text-sm text-error">{error}</p>}
      {wordingOpen && <DunningWordingDialog onClose={() => setWordingOpen(false)} />}
    </Modal>
  );
}
