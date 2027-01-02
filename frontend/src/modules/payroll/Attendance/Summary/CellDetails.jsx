// One employee's day: what is saved, the hours and overtime worked out from it, and the edit form.
import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { formatMinutes, statusTone, unitLabel } from "../overtimeView";
import { CODES, MISSING_CLOCK_TEXT, OFF_DAY_PAY, OFF_DAY_PAY_TEXT, changeForm, codeOf, editBlocked, editForm, editedRecord, formProblem, holidayNames, longDate, offDayPayOf, toneOf } from "./summaryView";

const field = "mt-1 w-full rounded-[10px] border border-border bg-background px-3 py-2 text-[13px] text-foreground focus:outline-none focus:border-primary";
const label = "block text-[11px] font-bold uppercase tracking-widest text-foreground-muted";
const LEAVE_TYPES = [["paid", "Paid"], ["unpaid", "Unpaid"], ["sick", "Sick"], ["casual", "Casual"], ["compOff", "Comp-Off"]];
const leaveLabel = (type) => LEAVE_TYPES.find(([v]) => v === type)?.[1] || type;
const UNIT_STATUS = { pending: "needs approval", approved: "approved", rejected: "rejected", not_required: "no approval needed" };

// "8 h worked: suggests a full day" from the expected and half-day hours; the admin decides.
export function offDayHint(hours, rule) {
  const minutes = Math.round((Number(hours) || 0) * 60);
  if (!minutes) return "The admin decides: nothing extra, or OT as a full or half day's salary.";
  const expected = (rule?.expectedMinutes || 0) - (rule?.graceMinutes || 0);
  const half = rule?.halfDayMinutes ?? rule?.minimumMinutes ?? 0;
  const suggests = expected > 0 && minutes >= expected ? "a full day" : half > 0 && minutes >= half ? "a half day" : "less than a half day";
  return `${formatMinutes(minutes)} worked: suggests ${suggests}. The admin decides.`;
}

function Line({ name, children }) {
  return <div className="flex items-start justify-between gap-4 border-b border-border py-2 text-[13px]"><dt className="text-foreground-muted">{name}</dt><dd className="text-right font-semibold text-foreground">{children}</dd></div>;
}

// onSave(record) resolves true once the day is saved.
// otBlocked: why OT can't be chosen for this employee (overtime off in the Policy, legal holiday rate...), "" when it can.
export default function CellDetails({ item, day, cell, manualOn, onSave, onClose, onReviewOvertime, otBlocked = "" }) {
  const [form, setForm] = useState(null); // null = reading, not editing
  const [saving, setSaving] = useState(false);
  const panel = useRef(null);
  useEffect(() => {
    const before = document.activeElement;
    panel.current?.focus();
    return () => before?.focus?.();
  }, []);
  // Escape and Tab stay inside the window; the overwrite question opens on top and keeps its own keys.
  function onKeyDown(e) {
    if (e.key === "Escape") { e.stopPropagation(); if (!saving) onClose(); return; }
    if (e.key !== "Tab") return;
    const all = [...panel.current.querySelectorAll("button, input, select, textarea")].filter((x) => !x.disabled);
    const edge = e.shiftKey ? all[0] : all.at(-1);
    if (document.activeElement === edge || document.activeElement === panel.current) { e.preventDefault(); (e.shiftKey ? all.at(-1) : all[0])?.focus(); }
  }
  const code = codeOf(cell);
  const meta = CODES.find((c) => c.code === code);
  const record = cell.record;
  const blocked = editBlocked(day, cell, manualOn);
  const problem = form ? formProblem(form, cell) : "";
  const set = (name) => (e) => setForm((f) => changeForm(f, name, e.target.type === "checkbox" ? e.target.checked : e.target.value));
  async function save() {
    setSaving(true);
    const saved = await onSave(editedRecord(item, day.date, cell, form));
    setSaving(false);
    if (saved) onClose();
  }
  const holiday = cell.onHoliday ? holidayNames(day, item.country) || "Holiday" : "";
  const worksToday = cell.workedMinutes > 0;
  return (
    <div className="fixed inset-0 z-40 flex items-end justify-center bg-black/40 sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget && !saving) onClose(); }}>
      <div ref={panel} tabIndex={-1} role="dialog" aria-modal="true" aria-label={`${item.name}, ${longDate(day.date)}`} onKeyDown={onKeyDown} data-testid="cell-details"
        className="max-h-[90vh] w-full max-w-md overflow-auto rounded-t-[18px] border border-border bg-surface p-5 shadow-xl focus:outline-none sm:rounded-[18px]">
        <div className="mb-3 flex items-start justify-between gap-3">
          <div>
            <h3 className="text-[16px] font-bold text-foreground">{item.name}</h3>
            <p className="text-[12px] text-foreground-muted">{longDate(day.date)}</p>
          </div>
          <button type="button" aria-label="Close" onClick={onClose} disabled={saving} className="rounded p-1 text-foreground-muted hover:text-foreground"><X size={18} /></button>
        </div>

        {!form ? (
          <>
            <p className={`mb-2 inline-block rounded-[8px] px-2.5 py-1 text-[12px] font-bold ${toneOf(code)}`}>{meta ? `${code}: ${meta.label}` : day.future ? "Not reached yet" : "Not employed on this day"}</p>
            <dl>
              {(holiday || cell.onWeeklyOff) && <Line name="Kind of day">{[holiday, cell.onWeeklyOff && "Weekly off"].filter(Boolean).join(", ")}</Line>}
              {cell.leaveType && <Line name="Leave type">{leaveLabel(cell.leaveType)}</Line>}
              {record?.status === "present" && (
                <>
                  <Line name="Clock in / out">{record.checkIn || "–"} / {record.checkOut || "–"}</Line>
                  {cell.missingClock && (
                    <Line name="Incomplete"><span className="text-warning" data-testid="cell-missing-clock">{MISSING_CLOCK_TEXT[cell.missingClock]}. Enter it, or decide the day in Day overrides.</span></Line>
                  )}
                  <Line name="Hours worked">{worksToday ? formatMinutes(cell.workedMinutes) : "Saved without hours"}</Line>
                  {cell.offDayWork ? (
                    <Line name={cell.onHoliday ? "Holiday work" : "Weekly-off work"}><span data-testid="cell-off-day-work">{OFF_DAY_PAY_TEXT[offDayPayOf(cell)]}. Never deducted.</span></Line>
                  ) : (
                    <Line name="Full day">{!worksToday ? "–" : cell.shortMinutes ? `${formatMinutes(cell.shortMinutes)} short of ${formatMinutes(item.rule.expectedMinutes)}` : `Yes (${item.rule.graceMinutes || 0} min grace)`}</Line>
                  )}
                  <Line name="Overtime">{cell.overtimeMinutes ? formatMinutes(cell.overtimeMinutes) : "None"}</Line>
                </>
              )}
              {(cell.overtimeUnits || []).map((u) => <Line key={`${u.unit}${u.key}`} name={`Overtime, ${unitLabel(u)}`}><span className={u.status === "not_required" ? "" : statusTone(u.status)}>{formatMinutes(u.minutes)} {UNIT_STATUS[u.status] || u.status}</span></Line>)}
              {record?.overtimeMinutes != null && <Line name="Overtime set by hand">{formatMinutes(record.overtimeMinutes)}</Line>}
              {record?.notes && <Line name="Notes">{record.notes}</Line>}
            </dl>
            {code === "NR" && <p className="mt-2 text-[12px] text-foreground-muted">Nothing is saved for this working day.</p>}
            {blocked && <p className="mt-3 text-[12px] text-foreground-muted" data-testid="cell-edit-blocked">{blocked}</p>}
            <div className="mt-4 flex flex-wrap justify-end gap-2">
              {(cell.overtimeUnits || []).some((u) => u.status === "pending") && <button type="button" onClick={() => onReviewOvertime(day.date)} className="rounded-[12px] border border-border px-4 py-2 text-[13px] font-semibold text-primary">Review overtime</button>}
              {!blocked && <button type="button" onClick={() => setForm(editForm(cell))} className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white">{record ? "Edit" : "Record attendance"}</button>}
            </div>
          </>
        ) : (
          <div className="space-y-3">
            <label className={label}>Status
              <select value={form.status} onChange={set("status")} className={field}><option value="present">Present</option><option value="absent">Absent</option><option value="leave">Leave</option></select>
            </label>
            {form.status === "leave" && (
              <label className={label}>Leave type
                <select value={form.leaveType} onChange={set("leaveType")} className={field}>
                  {!LEAVE_TYPES.some(([v]) => v === form.leaveType) && <option value={form.leaveType}>{form.leaveType}</option>}
                  {LEAVE_TYPES.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
                </select>
              </label>
            )}
            {form.status === "present" && (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <label className={label}>Clock in<input type="time" value={form.checkIn} onChange={set("checkIn")} className={field} /></label>
                  <label className={label}>Clock out<input type="time" value={form.checkOut} onChange={set("checkOut")} className={field} /></label>
                  <label className={label}>Break (min)<input type="number" min="0" max="720" value={form.breakMinutes} onChange={set("breakMinutes")} className={field} /></label>
                  <label className={label}>Hours<input type="number" min="0" max="24" step="0.25" value={form.hours} onChange={set("hours")} disabled={Boolean(form.checkIn && form.checkOut)} className={`${field} disabled:opacity-60`} /></label>
                </div>
                {cell.offDayWork ? (
                  <label className={label}>{cell.onHoliday ? "Holiday work" : "Weekly-off work"}
                    <select value={form.offDayPay} onChange={set("offDayPay")} className={field} data-testid="cell-off-day-pay">
                      {OFF_DAY_PAY.map(([v, text]) => <option key={v} value={v} disabled={v !== "normal" && Boolean(otBlocked)}>{text}</option>)}
                    </select>
                    <span className="mt-1 block text-[11px] font-normal normal-case tracking-normal text-foreground-muted">{otBlocked || offDayHint(form.hours, item.rule)}</span>
                  </label>
                ) : (
                  <label className="flex items-center gap-2 text-[13px] text-foreground"><input type="checkbox" checked={form.isHalfDay} onChange={set("isHalfDay")} className="accent-primary" />Half day</label>
                )}
              </>
            )}
            <label className={label}>Notes<textarea rows={2} value={form.notes} onChange={set("notes")} className={field} /></label>
            {problem && <p role="alert" className="text-[12px] font-medium text-error">{problem}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setForm(null)} disabled={saving} className="rounded-[12px] border border-border px-4 py-2 text-[13px] font-semibold text-foreground-muted">Cancel</button>
              <button type="button" onClick={save} disabled={saving || Boolean(problem)} data-testid="cell-save" className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white disabled:opacity-50">{saving ? "Saving…" : "Save"}</button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
