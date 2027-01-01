import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { getShortDays, decideShortDays } from "../../../service/payrollService";
import { formatMinutes } from "./overtimeView";
import { DAY_RESULT_LABELS } from "./attendancePreview";

// Day overrides (half-day rule, 2026-12-31): payroll deducts automatically from the hours worked (minimum to under the expected hours =
// half a day unpaid; under the minimum = the whole day unpaid). This list shows those days; an admin can change one to full day, half
// day or unpaid leave. Clearing the override brings the rule back. Days in an approved run are locked.
// Missing clock time (Bug 2, 2027-01-01): a day with only a check-in or only a check-out is Incomplete. It is listed here waiting for a
// decision (or the time entered in the Summary); payroll won't generate while one is undecided, unless an admin overrides with a reason.
// Holiday / off-day work (Bug 3, 2027-01-01): hours worked on a public holiday or weekly off are never deducted. Each day is paid as a
// normal working day (nothing extra) or as overtime (every hour, at the policy rate; the choice is the approval). A day not decided
// follows the Policy default (Policy > Overtime). With overtime off only "normal" applies; ZA / AE pay their legal holiday rate.
const MISSING_TEXT = { check_out: "check-out missing", check_in: "check-in missing" };
const isWaiting = (i) => i.result === "incomplete" && !i.choice;
const isHolidayWork = (i) => i.result === "holiday_work";
export const HOLIDAY_WORK_CHOICES = [
  { value: "normal", label: "Normal working day", hint: "Nothing extra: the salary already covers it" },
  { value: "overtime", label: "Overtime", hint: "Every hour that day paid as overtime" },
];
const PAID_AS_TEXT = { normal: "Normal working day", overtime: "Overtime", legal: "Legal holiday rate" };
const DAY_KIND_TEXT = { holiday: "Public holiday", weekly_off: "Weekly off" };
export const SHORT_DAY_CHOICES = [
  { value: "full", label: "Full day", hint: "Paid in full" },
  { value: "half", label: "Half day", hint: "Half of the day's salary deducted" },
  { value: "unpaid", label: "Unpaid leave", hint: "The whole day deducted" },
];

function monthBounds(ym) {
  const [y, m] = ym.split("-").map(Number);
  const last = new Date(y, m, 0).getDate();
  return { startDate: `${ym}-01`, endDate: `${ym}-${String(last).padStart(2, "0")}` };
}

const keyOf = (i) => `${i.employeeId}|${i.date}`;

export default function ShortDaysReview({ addToast, startMonth, onClose }) {
  const now = new Date();
  const [month, setMonth] = useState(startMonth || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const { startDate, endDate } = useMemo(() => monthBounds(month), [month]);
  const [result, setResult] = useState({ key: null, data: { items: [], pending: 0, choiceRequired: false } });
  const [reloadTick, setReloadTick] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const fetchKey = `${startDate}|${endDate}|${reloadTick}`;
  const loading = result.key !== fetchKey;
  const data = result.data;

  useEffect(() => {
    let cancelled = false;
    getShortDays(startDate, endDate)
      .then((d) => { if (!cancelled) { setResult({ key: fetchKey, data: d }); setSelected(new Set()); } })
      .catch((err) => {
        if (cancelled) return;
        setResult({ key: fetchKey, data: { items: [], pending: 0, choiceRequired: false } });
        addToast?.(`Could not load the days: ${err?.message || "server error"}`, "error");
      });
    return () => { cancelled = true; };
  }, [startDate, endDate, fetchKey, addToast]);

  const deducted = useMemo(() => data.items.filter((i) => !isHolidayWork(i)), [data.items]);
  const holidayWork = useMemo(() => data.items.filter(isHolidayWork), [data.items]);
  const open = useMemo(() => deducted.filter((i) => !i.locked), [deducted]);
  const toggle = (i) => setSelected((prev) => { const n = new Set(prev); const k = keyOf(i); if (n.has(k)) n.delete(k); else n.add(k); return n; });

  async function choose(items, choice) {
    if (!items.length) return;
    setBusy(true);
    try {
      await decideShortDays(items.map((i) => ({ employeeId: i.employeeId, date: i.date, choice })), reason.trim() || undefined);
      const label = [...SHORT_DAY_CHOICES, ...HOLIDAY_WORK_CHOICES].find((c) => c.value === choice)?.label || "Choice";
      addToast?.(`${label}: ${items.length} day${items.length === 1 ? "" : "s"} saved. Recalculate open runs to apply it.`, "success");
      setReloadTick((t) => t + 1);
    } catch (err) {
      addToast?.(`Could not save the override: ${err?.message || "server error"}`, "error");
    } finally {
      setBusy(false);
    }
  }
  const chosen = deducted.filter((i) => selected.has(keyOf(i)));
  const chosenHoliday = holidayWork.filter((i) => selected.has(keyOf(i)));
  const overtimeOff = data.overtimeEnabled === false;
  const waiting = open.filter(isWaiting);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Day overrides">
    <div className="max-h-[88vh] w-full max-w-4xl space-y-4 overflow-auto rounded-[18px] bg-surface p-6 shadow-xl" data-testid="short-days-review">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[16px] font-bold text-foreground">Day overrides</h3>
          <p className="text-[12px] text-foreground-muted">
            Days deducted automatically from the hours worked: from the half-day hours to under the expected hours is a half day (half a day
            unpaid); under the half-day hours is absent (the whole day unpaid). Change a day only when it should be paid differently.
          </p>
        </div>
        <button type="button" autoFocus onClick={onClose} aria-label="Close" className="rounded-[10px] p-1.5 text-foreground-muted hover:text-foreground"><X size={18} /></button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {SHORT_DAY_CHOICES.map((c) => (
          <button key={c.value} type="button" disabled={busy || chosen.length === 0} title={c.hint} data-testid={`short-days-bulk-${c.value}`}
            onClick={() => choose(chosen, c.value)}
            className="rounded-[12px] border border-border px-3 py-2 text-[13px] font-semibold text-foreground disabled:opacity-50">{c.label} for selected</button>
        ))}
        <button type="button" disabled={busy || open.length === 0} onClick={() => setSelected(new Set(open.filter((i) => !i.choice).map(keyOf)))}
          className="text-[12px] font-semibold text-primary disabled:opacity-50">Select all not changed ({open.filter((i) => !i.choice).length})</button>
        <input type="month" aria-label="Month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)}
          className="rounded-[12px] border border-border bg-background px-3 py-2 text-[13px]" />
      </div>
      {waiting.length > 0 && (
        <div role="status" data-testid="short-days-missing-clock" className="flex flex-wrap items-center justify-between gap-2 rounded-[12px] border border-warning/40 bg-warning/10 px-3 py-2 text-[12px] text-foreground">
          <span>
            <strong className="text-warning">Missing clock time ({waiting.length}):</strong> {waiting.length === 1 ? "this day has" : "these days have"} only a check-in or only a
            check-out. Choose how to pay {waiting.length === 1 ? "it" : "them"}, or enter the missing time in the Summary. Payroll won{"'"}t generate until then.
          </span>
          <button type="button" disabled={busy} onClick={() => setSelected(new Set(waiting.map(keyOf)))} className="font-semibold text-primary disabled:opacity-50">Select {waiting.length === 1 ? "it" : "them"}</button>
        </div>
      )}
      <input type="text" maxLength={500} aria-label="Reason (optional)" placeholder="Reason (optional, kept with the override)" value={reason}
        onChange={(e) => setReason(e.target.value)} className="w-full rounded-[12px] border border-border bg-background px-3 py-2 text-[13px]" />
      {loading ? <p className="text-[13px] text-foreground-muted">Loading days…</p> : deducted.length === 0 ? (
        <p className="text-[13px] text-foreground-muted">No half days, absent days or missing clock times from hours worked in this month. (The hours come from Policy → Employee Categories → Working hours come from.)</p>
      ) : (
        <div className="overflow-auto rounded-[12px] border border-border">
          <table className="w-full text-[13px]">
            <thead className="bg-surface-muted text-left text-[11px] uppercase tracking-widest text-foreground-muted">
              <tr><th className="p-2 w-8" /><th className="p-2">Employee</th><th className="p-2">Day</th><th className="p-2">Worked</th><th className="p-2">Rule result</th><th className="p-2">Paid as</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {deducted.map((i) => (
                <tr key={keyOf(i)} data-testid="short-day-row" className={isWaiting(i) ? "bg-warning/5" : undefined}>
                  <td className="p-2"><input type="checkbox" aria-label={`Select ${i.employeeName} ${i.date}`} disabled={i.locked} checked={selected.has(keyOf(i))} onChange={() => toggle(i)} /></td>
                  <td className="p-2 font-medium text-foreground">{i.employeeName}<span className="text-foreground-muted"> {i.employeeCode}</span></td>
                  <td className="p-2">{i.date}</td>
                  <td className="p-2 font-semibold">{i.result === "incomplete" ? <span className="font-normal text-foreground-muted">In {i.checkIn || "–"} · Out {i.checkOut || "–"}</span> : formatMinutes(i.workedMinutes)}</td>
                  <td className="p-2" title={i.rule || undefined}>
                    {i.result === "incomplete" ? <span className="font-semibold text-warning">Incomplete: {MISSING_TEXT[i.missingClock] || "clock time missing"}</span> : DAY_RESULT_LABELS[i.result] || "—"}
                    <span className="block text-[11px] text-foreground-muted">{i.result === "incomplete" ? (i.choice ? "Decided" : "Waiting for a decision") : i.unpaidDays ? `${i.unpaidDays} day unpaid` : "Paid"}</span>
                  </td>
                  <td className="p-2">
                    {i.locked ? (
                      <span className="text-foreground-muted" title="This day is in an approved run">{SHORT_DAY_CHOICES.find((c) => c.value === i.choice)?.label || "As the rule"} · locked</span>
                    ) : (
                      <select aria-label={`Paid as for ${i.employeeName} ${i.date}`} disabled={busy} value={i.choice || ""}
                        onChange={(e) => choose([i], e.target.value || null)}
                        className={`rounded-[10px] border px-2 py-1 text-[12px] ${i.choice ? "border-primary text-primary" : "border-border"}`}>
                        <option value="">{i.result === "incomplete" ? "Not decided (payroll waits)" : `As the rule (${DAY_RESULT_LABELS[i.result]?.toLowerCase() || "rule"})`}</option>
                        {SHORT_DAY_CHOICES.map((c) => <option key={c.value} value={c.value}>{c.label} – {c.hint}</option>)}
                      </select>
                    )}
                    {i.reason && <span className="block text-[11px] text-foreground-muted">{i.reason}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!loading && holidayWork.length > 0 && (
        <section className="space-y-2" data-testid="holiday-work-section" aria-label="Holiday / off-day work">
          <div>
            <h4 className="text-[14px] font-bold text-foreground">Holiday / off-day work ({holidayWork.length})</h4>
            <p className="text-[12px] text-foreground-muted">
              Hours worked on a public holiday or weekly off. Never deducted. Choose how each day is paid: a normal working day (nothing extra)
              or overtime (every hour that day, at the policy{"'"}s overtime rate; choosing it approves it). Days not decided are paid as the
              Policy default: <strong>{data.holidayWorkDefault === "overtime" && !overtimeOff ? "Overtime" : "Normal working day"}</strong>.
            </p>
            {overtimeOff && <p className="text-[12px] text-warning" data-testid="holiday-work-overtime-off">Turn on overtime in Policy to pay holiday work as overtime.</p>}
            {data.holidayWorkUndecided > 0 && (
              <p role="status" className="text-[12px] text-warning" data-testid="holiday-work-undecided">
                {data.holidayWorkUndecided} day{data.holidayWorkUndecided === 1 ? "" : "s"} not decided: the Policy default will be used.
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {HOLIDAY_WORK_CHOICES.map((c) => (
              <button key={c.value} type="button" title={c.hint} data-testid={`holiday-work-bulk-${c.value}`}
                disabled={busy || chosenHoliday.length === 0 || (c.value === "overtime" && overtimeOff)}
                onClick={() => choose(chosenHoliday.filter((i) => !i.locked && !i.legalRate), c.value)}
                className="rounded-[12px] border border-border px-3 py-2 text-[13px] font-semibold text-foreground disabled:opacity-50">{c.label} for selected</button>
            ))}
          </div>
          <div className="overflow-auto rounded-[12px] border border-border">
            <table className="w-full text-[13px]">
              <thead className="bg-surface-muted text-left text-[11px] uppercase tracking-widest text-foreground-muted">
                <tr><th className="p-2 w-8" /><th className="p-2">Employee</th><th className="p-2">Day</th><th className="p-2">Worked</th><th className="p-2">Paid as</th></tr>
              </thead>
              <tbody className="divide-y divide-border">
                {holidayWork.map((i) => (
                  <tr key={keyOf(i)} data-testid="holiday-work-row" className={!i.choice && !i.legalRate ? "bg-warning/5" : undefined}>
                    <td className="p-2"><input type="checkbox" aria-label={`Select ${i.employeeName} ${i.date}`} disabled={i.locked || i.legalRate} checked={selected.has(keyOf(i))} onChange={() => toggle(i)} /></td>
                    <td className="p-2 font-medium text-foreground">{i.employeeName}<span className="text-foreground-muted"> {i.employeeCode}</span></td>
                    <td className="p-2">{i.date}<span className="block text-[11px] text-foreground-muted">{DAY_KIND_TEXT[i.dayKind] || "Day off"}</span></td>
                    <td className="p-2 font-semibold">{i.workedMinutes ? formatMinutes(i.workedMinutes) : <span className="font-normal text-foreground-muted">No hours entered</span>}</td>
                    <td className="p-2">
                      {i.legalRate ? (
                        <span className="text-foreground-muted">Legal holiday rate (set by law)</span>
                      ) : i.locked ? (
                        <span className="text-foreground-muted" title="This day is in an approved run">{PAID_AS_TEXT[i.paidAs] || "—"} · locked</span>
                      ) : (
                        <select aria-label={`Holiday work paid as for ${i.employeeName} ${i.date}`} disabled={busy} value={i.choice || ""}
                          onChange={(e) => choose([i], e.target.value || null)}
                          className={`rounded-[10px] border px-2 py-1 text-[12px] ${i.choice ? "border-primary text-primary" : "border-warning"}`}>
                          <option value="">Not decided (Policy default: {PAID_AS_TEXT[i.paidAs] || "Normal working day"})</option>
                          {HOLIDAY_WORK_CHOICES.map((c) => <option key={c.value} value={c.value} disabled={c.value === "overtime" && overtimeOff}>{c.label} – {c.hint}</option>)}
                        </select>
                      )}
                      {i.reason && <span className="block text-[11px] text-foreground-muted">{i.reason}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
    </div>
  );
}
