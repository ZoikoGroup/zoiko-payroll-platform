// Policy > Employee Categories: "Working hours come from" (Plan C, 2026-12-29). One switch, saved as overtimeRule.thresholdSource:
// "standard_day" = the standard working day (daily hours, minimum, grace below) for everyone; "category_hours" = each category's own
// expected hours, half-day hours and grace. It drives the half-day rule (full day / half day / absent, deducted automatically), the
// Summary's expected hours, the day overrides list and daily and weekly overtime. Weekly off days stay in Integrations › Attendance.
import { useState } from "react";
import { AlertTriangle, Clock, Lock } from "lucide-react";
import { EMPLOYEE_CATEGORY_LABELS } from "../../../service/payrollService";
import { inputClass } from "./policyStyles";
import { Card, CardTitle, FieldError } from "./policyUi";
import { HOURS_SOURCES, fmtDay, hoursSourceOf, shorterCategories } from "./policyMath";

function Unit({ children }) {
  return <span className="border-l border-border bg-surface-muted px-2.5 text-[12px] text-foreground-muted">{children}</span>;
}

function Box({ label, unit, value, onChange, disabled, testId, max, step = "1", width = "!w-16" }) {
  return (
    <span className="inline-flex items-center overflow-hidden rounded-[8px] border border-border bg-surface">
      <input type="number" min="0" max={max} step={step} aria-label={label} data-testid={testId} disabled={disabled} value={value}
        onChange={(e) => onChange(e.target.value)}
        className={`${inputClass} ${width} !rounded-none !border-0 text-right font-semibold`} />
      <Unit>{unit}</Unit>
    </span>
  );
}

function Label({ children }) {
  return <span className="block text-[11px] font-bold uppercase tracking-wide text-foreground-muted">{children}</span>;
}

// Daily hours. Hours and minutes are typed into local text state so a field can be emptied while typing; a valid total (1-1440 min) goes
// to the draft. "Use default" clears the organisation's value (null) so the country default applies again.
function DailyHours({ stored, effective, packDefaultMinutes, countryCodes, disabled, error, onChange }) {
  const [hours, setHours] = useState(String(Math.floor(effective / 60)));
  const [minutes, setMinutes] = useState(String(effective % 60));
  const [seen, setSeen] = useState(stored);
  if (seen !== stored) { // saved / discarded / "Use default" from outside: show that value
    setSeen(stored);
    setHours(String(Math.floor(effective / 60)));
    setMinutes(String(effective % 60));
  }
  const commit = (h, m) => {
    const total = Number(h || 0) * 60 + Number(m || 0);
    if (Number.isFinite(total) && total >= 1 && total <= 1440) { setSeen(total); onChange(total); }
  };
  const typed = Number(hours || 0) * 60 + Number(minutes || 0);
  const codes = (countryCodes || []).filter(Boolean).join(", ");
  const defaultText = packDefaultMinutes ? `Default from country: ${fmtDay(packDefaultMinutes)}${codes ? ` (${codes})` : ""}` : "Default: 8 h (no country value)";
  return (
    <div data-testid="standard-day">
      <Label>Daily hours</Label>
      <div className="mt-1.5 flex gap-2">
        <Box label="Standard day hours" unit="h" max="24" testId="standard-day-hours" value={hours} disabled={disabled}
          onChange={(v) => { setHours(v); commit(v, minutes); }} />
        <Box label="Standard day minutes" unit="min" max="59" testId="standard-day-minutes" value={minutes} disabled={disabled}
          onChange={(v) => { setMinutes(v); commit(hours, v); }} />
      </div>
      {!(typed >= 1 && typed <= 1440) && <p className="mt-1 text-[11px] font-medium text-error">Enter at least 1 minute (at most 24 hours).</p>}
      <FieldError message={error} />
      <p className="mt-1 text-[11px] text-foreground-muted" data-testid="standard-day-default">
        {defaultText}. {stored ? "Set by your organisation." : "Using the default."}
        {stored && !disabled ? (
          <button type="button" data-testid="standard-day-use-default" className="ml-2 font-semibold text-primary" onClick={() => onChange(null)}>Use default</button>
        ) : null}
      </p>
    </div>
  );
}

export default function WorkingHoursCard({ view, policy, entitled, errors, onField, onOvertime }) {
  const source = hoursSourceOf(view);
  const onCategories = source === "category_hours";
  // With the organization's own value cleared but not saved yet, the server's effective value is still the old one.
  const fallback = policy.standardDayMinutes ? policy.standardDayPackDefaultMinutes : policy.standardDayEffectiveMinutes;
  const standard = Number(view.standardDayMinutes || fallback || 480);
  // Not set by the organisation (null): half the daily hours and 10 min, as the server uses.
  const minimum = view.standardMinimumMinutes ?? Math.floor(standard / 2);
  const grace = view.standardGraceMinutes ?? 10;
  const shorter = shorterCategories(view.employeeCategories, standard);
  const minimumHours = minimum === "" ? "" : String(Math.round((Number(minimum) / 60) * 100) / 100);
  return (
    <Card data-testid="working-hours-source">
      <CardTitle icon={Clock}>Working hours come from</CardTitle>
      <p className="-mt-2 mb-3 text-[12px] text-foreground-muted">
        One switch decides whose hours decide a full day, a half day and an absent day, the expected hours, and where overtime starts.
      </p>
      <div role="radiogroup" aria-label="Working hours come from" className="inline-flex overflow-hidden rounded-[11px] border border-border bg-surface-muted">
        {HOURS_SOURCES.map((s) => {
          const on = source === s.value;
          return (
            <button key={s.value} type="button" role="radio" aria-checked={on} data-testid={`hours-source-${s.value}`}
              onClick={() => onOvertime({ thresholdSource: s.value })}
              className={`flex items-center gap-2 border-r border-border px-4 py-2.5 text-[13px] font-semibold last:border-r-0 ${
                on ? "bg-primary/10 text-primary shadow-[inset_0_0_0_1px_var(--color-primary)]" : "text-foreground-muted"}`}>
              <span className={`inline-block h-3.5 w-3.5 rounded-full border-2 ${on ? "border-primary bg-primary shadow-[inset_0_0_0_2px_white]" : "border-border bg-surface"}`} />
              {s.title}
            </button>
          );
        })}
      </div>

      <div className="relative mt-4" data-testid="standard-day-fields">
        <div className={`flex flex-wrap items-start gap-x-5 gap-y-3 ${onCategories ? "pointer-events-none opacity-40 grayscale" : ""}`} aria-hidden={onCategories}>
          <DailyHours stored={view.standardDayMinutes ?? null} effective={standard} packDefaultMinutes={policy.standardDayPackDefaultMinutes}
            countryCodes={entitled} disabled={onCategories} error={errors.standardDay} onChange={(m) => onField("standardDayMinutes", m)} />
          <div>
            <Label>Half-day hours</Label>
            <div className="mt-1.5">
              <Box label="Standard half-day hours" unit="h" max="24" step="0.5" testId="standard-minimum-hours" disabled={onCategories} value={minimumHours}
                onChange={(v) => onField("standardMinimumMinutes", v === "" ? "" : Math.round(Number(v) * 60))} />
            </div>
            <FieldError message={errors.standardMinimum} />
          </div>
          <div>
            <Label>Grace</Label>
            <div className="mt-1.5">
              <Box label="Standard grace minutes" unit="min" max="240" testId="standard-grace-minutes" disabled={onCategories} value={String(grace)}
                width="!w-20" onChange={(v) => onField("standardGraceMinutes", v === "" ? "" : Number(v))} />
            </div>
            <FieldError message={errors.standardGrace} />
          </div>
        </div>
        {onCategories && (
          <div className="absolute inset-0 flex items-center justify-center">
            <span data-testid="standard-day-locked" className="flex items-center gap-2 rounded-full border border-dashed border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-foreground-muted shadow-sm">
              <Lock size={13} /> Each category&apos;s own hours apply
            </span>
          </div>
        )}
      </div>

      {!onCategories && shorter.length > 0 && (
        <p role="status" data-testid="hours-source-notice"
          className="mt-4 flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2 text-[12px] text-foreground">
          <AlertTriangle size={14} className="mt-0.5 shrink-0 text-warning" />
          <span>
            On <strong>Standard working day</strong>, {shorter.map((c) => `${EMPLOYEE_CATEGORY_LABELS[c.category] || c.category} (${fmtDay(Number(c.expectedHours) * 60)})`).join(", ")}
            {" "}{shorter.length > 1 ? "run" : "runs"} shorter than the standard day ({fmtDay(standard)}): their employees&apos; days are judged on the standard day and may be deducted as half days or absent.
            Recommended: switch to <strong>Employee categories</strong> so each category&apos;s own hours apply.
          </span>
        </p>
      )}
      <p className="mt-3 text-[11px] text-foreground-muted">
        Full day: the expected hours or more (less the grace time) · Half day: the half-day hours to under the expected hours (half a day unpaid) · Under the half-day hours: absent (the whole day unpaid) · Overtime starts after the full day.
        Countries whose law sets overtime hours keep them.
      </p>
    </Card>
  );
}
