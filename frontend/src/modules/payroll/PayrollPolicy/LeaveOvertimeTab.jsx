// Policy > Leave & Overtime: standard working day, paid leave per employee category, overtime rules.
import { useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CalendarDays, Clock, Info, Timer } from "lucide-react";
import { EMPLOYEE_CATEGORY_LABELS } from "../../../service/payrollService";
import { DEFAULT_LEAVE_DAYS, MULTIPLIER_CHOICES, OWN_OVERTIME_COUNTRIES, money, overtimeExample, overtimeMissing } from "./policyMath";
import { inputClass } from "./policyStyles";
import { Card, CardTitle, Field, FieldError, HelpTip, NumberField, Toggle } from "./policyUi";

// Standard working day editor. Hours and minutes are typed into local text state so a field can be emptied while typing (the old controlled-from-total
// inputs snapped back to the pack default the moment a field was cleared, which made the value look read-only). A valid total (1-1440 min) goes to the
// draft; "Use default" clears the override (null) so the country default applies again.
const fmtDay = (minutes) => `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
function StandardDayEditor({ stored, effective, packDefaultMinutes, countryCodes, error, onChange }) {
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
  const typedTotal = Number(hours || 0) * 60 + Number(minutes || 0);
  const invalid = !(typedTotal >= 1 && typedTotal <= 1440);
  const codes = (countryCodes || []).filter(Boolean).join(", ");
  const defaultText = packDefaultMinutes ? `Default from country: ${fmtDay(packDefaultMinutes)}${codes ? ` (${codes})` : ""}` : "Default: 8h 0m (no country value)";
  return (
    <div className="space-y-3" data-testid="standard-day">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <p className="rounded-[10px] bg-error/10 px-3 py-2 text-[13px] text-foreground">1 working day = <strong>{fmtDay(effective)}</strong></p>
        <div className="flex items-center gap-2">
          <input type="number" min="0" max="24" step="1" aria-label="Standard day hours" data-testid="standard-day-hours" className={inputClass + " !w-16"} value={hours}
            onChange={(e) => { setHours(e.target.value); commit(e.target.value, minutes); }} />
          <span className="text-[12px] text-foreground-muted">h</span>
          <input type="number" min="0" max="59" step="1" aria-label="Standard day minutes" data-testid="standard-day-minutes" className={inputClass + " !w-16"} value={minutes}
            onChange={(e) => { setMinutes(e.target.value); commit(hours, e.target.value); }} />
          <span className="text-[12px] text-foreground-muted">min</span>
        </div>
      </div>
      {invalid && <p className="text-[11px] font-medium text-error">Enter at least 1 minute (at most 24 hours).</p>}
      <FieldError message={error} />
      <p className="text-[11px] text-foreground-muted" data-testid="standard-day-default">
        {defaultText}. {stored ? "Set by your organisation." : "Using the default."}
        {stored ? (
          <button type="button" data-testid="standard-day-use-default" className="ml-2 font-semibold text-primary" onClick={() => onChange(null)}>Use default</button>
        ) : null}
      </p>
    </div>
  );
}

function ToggleRow({ title, text, ...toggle }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <p className="text-[13px] font-semibold text-foreground">{title}</p>
        <p className="text-[11px] text-foreground-muted">{text}</p>
      </div>
      <Toggle label={title} {...toggle} />
    </div>
  );
}

function LeaveRules({ categories, onChange }) {
  return (
    <Card data-testid="leave-rules">
      <CardTitle icon={CalendarDays} help="Switching paid leave off stops new paid leave for that category. Leave already recorded keeps its type and its pay.">Leave rules</CardTitle>
      {categories?.length ? (
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-border text-[11px] text-foreground-muted">
              <th scope="col" className="pb-2 font-semibold">Employee category</th>
              <th scope="col" className="pb-2 text-right font-semibold">Paid leave</th>
            </tr>
          </thead>
          <tbody>
            {categories.map((c) => {
              const name = EMPLOYEE_CATEGORY_LABELS[c.category] || c.category;
              return (
                <tr key={c.category} className="border-b border-border last:border-0">
                  <th scope="row" className="py-2.5 font-semibold text-foreground">{name}</th>
                  <td className="py-2.5">
                    <div className="flex items-center justify-end gap-3">
                      <span className="text-[11px] text-foreground-muted">{c.paidLeaveEligible ? "Allowed" : "Not allowed"}</span>
                      <Toggle label={`Paid leave for ${name}`} checked={c.paidLeaveEligible} onChange={(v) => onChange(c.category, "paidLeaveEligible", v)} />
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : <p className="text-[12px] text-foreground-muted">This policy has no employee categories yet.</p>}
      <p className="mt-3 text-[11px] text-foreground-muted">
        Sick, casual, comp-off and unpaid leave are open to every category.
      </p>
      <div className="mt-3 rounded-[10px] bg-surface-muted px-3 py-2.5 text-[12px] text-foreground">
        <p>
          <strong>Starting yearly days:</strong> paid {DEFAULT_LEAVE_DAYS.paid}, sick {DEFAULT_LEAVE_DAYS.sick}, comp-off {DEFAULT_LEAVE_DAYS.compOff},
          unpaid {DEFAULT_LEAVE_DAYS.unpaid} (unpaid is never limited).
        </p>
        <p className="mt-1 text-[11px] text-foreground-muted">
          Yearly days are set per employee in <Link to="/payroll/leaves" className="font-semibold text-primary underline">Leaves</Link>.
        </p>
      </div>
    </Card>
  );
}

function OvertimeRules({ rule, errors, scope, entitled, standardDayMinutes, weeklyDays, onChange }) {
  if (!rule) {
    return (
      <Card>
        <CardTitle icon={Timer}>Overtime rules</CardTitle>
        <p className="text-[12px] text-foreground-muted">No overtime rule configured yet.</p>
      </Card>
    );
  }
  const off = !rule.enabled;
  const missing = overtimeMissing(rule);
  const example = errors.overtimeMultiplier ? null : overtimeExample({ standardDayMinutes, weeklyDays, multiplier: rule.overtimeMultiplier });
  const ownRules = (entitled || []).map((c) => String(c || "").toUpperCase()).filter((c) => OWN_OVERTIME_COUNTRIES.includes(c));
  const basedFallback = scope.known && !scope.showSalaryStructure && ["basic", "basic_da"].includes(rule.overtimeBase);
  const chosen = rule.overtimeMultiplier === "" || rule.overtimeMultiplier === null || rule.overtimeMultiplier === undefined ? null : Number(rule.overtimeMultiplier);
  return (
    <Card>
      <CardTitle icon={Timer}>Overtime rules</CardTitle>
      <div className="space-y-4">
        <ToggleRow title="Enable overtime" text="Pay extra hours as a separate line under Earnings." checked={rule.enabled} onChange={(v) => onChange({ enabled: v })} />
        <ToggleRow title="Approval required" text="Only approved overtime is paid." checked={rule.approvalRequired} disabled={off} onChange={(v) => onChange({ approvalRequired: v })} />
        <NumberField label="Minimum overtime" unit="min" max="1440" disabled={off} value={rule.minimumOvertimeMinutes} error={errors.overtimeMinutes}
          onChange={(v) => onChange({ minimumOvertimeMinutes: v })} help="Extra time shorter than this is not counted at all." />

        <div className="space-y-3 border-t border-border pt-4" data-testid="overtime-rate">
          <div className="flex items-center gap-1">
            <h3 className="text-[13px] font-bold text-foreground">Overtime rate</h3>
            <HelpTip text="Where your country's rules already set how overtime is counted or its multiplier, those are used instead of the values here." />
          </div>
          {missing.length > 0 && (
            <p role="status" data-testid="overtime-not-set" className="flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2 text-[12px] text-foreground">
              <AlertTriangle size={14} className="mt-0.5 shrink-0 text-warning" />
              <span><strong>Not set:</strong> {missing.join(" and ")}. Set an overtime rate, or overtime is not paid unless your country&apos;s own rules have one.</span>
            </p>
          )}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Counted per">
              <select className={inputClass} disabled={off} value={rule.overtimeBasis || ""} onChange={(e) => onChange({ overtimeBasis: e.target.value || null })}>
                <option value="">Not set</option>
                <option value="daily">Day (above the standard day)</option>
                <option value="weekly">Week (above the standard week)</option>
              </select>
              <FieldError message={errors.overtimeBasis} />
            </Field>
            <Field label="Hourly rate taken from">
              <select className={inputClass} disabled={off} value={basedFallback ? "gross" : (rule.overtimeBase || "")}
                onChange={(e) => onChange({ overtimeBase: e.target.value || null })} data-testid="overtime-base">
                <option value="">{scope.hasIndia ? "Default (India: Basic, or Basic + DA if you have DA; others: monthly gross)" : "Default (monthly gross)"}</option>
                <option value="gross">Monthly gross</option>
                {scope.showSalaryStructure && <option value="basic">Basic only</option>}
                {scope.showSalaryStructure && <option value="basic_da">Basic + DA</option>}
              </select>
            </Field>
          </div>
          {basedFallback && (
            <p className="text-[11px] text-warning" data-testid="overtime-base-fallback">
              The saved base ({rule.overtimeBase === "basic_da" ? "Basic + DA" : "Basic only"}) does not apply to your country, so overtime uses monthly gross. Choose Monthly gross to clear this note.
            </p>
          )}
          <div>
            <div className="mb-1.5 flex items-center gap-1 text-[12px] font-semibold text-foreground-muted">
              Multiplier <HelpTip text="1.5 means time and a half: each overtime hour is paid at 1.5 times the normal hourly rate." />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {MULTIPLIER_CHOICES.map((m) => (
                <button key={m} type="button" disabled={off} aria-pressed={chosen === m} onClick={() => onChange({ overtimeMultiplier: String(m) })}
                  className={`rounded-full border px-3 py-1.5 text-[12px] font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-error/40 disabled:opacity-50 ${
                    chosen === m ? "border-error bg-error/10 text-error" : "border-border text-foreground-muted hover:text-foreground"}`}>
                  {m}x
                </button>
              ))}
              <label className="flex items-center gap-2 text-[12px] text-foreground-muted">
                or
                <input type="number" min="0" step="0.01" disabled={off} aria-label="Custom overtime multiplier" aria-invalid={!!errors.overtimeMultiplier} placeholder="Custom"
                  className={inputClass + " !w-24"} value={rule.overtimeMultiplier ?? ""} onChange={(e) => onChange({ overtimeMultiplier: e.target.value })} />
              </label>
            </div>
            <FieldError message={errors.overtimeMultiplier} />
          </div>
          {rule.overtimeBasis === "weekly" && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <NumberField label="Second multiplier (optional)" step="0.01" disabled={off} value={rule.overtimeTier2Multiplier} error={errors.overtimeTier2}
                onChange={(v) => onChange({ overtimeTier2Multiplier: v })} />
              <NumberField label="Used above weekly hours" unit="h" step="0.5" disabled={off} value={rule.overtimeTier2AfterWeeklyHours} error={errors.overtimeTier2After}
                onChange={(v) => onChange({ overtimeTier2AfterWeeklyHours: v })} />
            </div>
          )}
          {example && !off && (
            <p data-testid="overtime-example" aria-live="polite" className="rounded-[10px] bg-surface-muted px-3 py-2.5 text-[12px] text-foreground">
              <strong>Example:</strong> base of {example.monthlyBase.toLocaleString("en-US")} a month → {money(example.hourly)} an hour → {example.hours}h overtime × {example.multiplier} = <strong>{money(example.amount)}</strong>
            </p>
          )}
          {!off && (
            <p className="flex items-start gap-2 text-[11px] text-foreground-muted">
              <Info size={13} className="mt-0.5 shrink-0 text-info" />
              Setting a rate can also pay overtime from about the last 120 days that earlier payrolls did not pay.
            </p>
          )}
        </div>
        {ownRules.length > 0 && (
          <p data-testid="own-overtime-rules" className="flex items-start gap-2 text-[11px] text-foreground-muted">
            <Info size={13} className="mt-0.5 shrink-0 text-info" />
            {ownRules.join(", ")}: overtime follows that country&apos;s own rules, so these overtime settings do not apply there.
          </p>
        )}
      </div>
    </Card>
  );
}

export default function LeaveOvertimeTab({ view, policy, errors, scope, entitled, onField, onOvertime, onCategory }) {
  // With the organization's own value cleared but not saved yet, the server's effective value is still the old one.
  const fallback = policy.standardDayMinutes ? policy.standardDayPackDefaultMinutes : policy.standardDayEffectiveMinutes;
  const effective = view.standardDayMinutes || fallback || 480;
  const fullTime = (view.employeeCategories || []).find((c) => c.category === "full_time");
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
      <div className="space-y-4">
        <Card>
          <CardTitle icon={Clock} help="Attendance, overtime and leave conversions all use this one value.">Standard working day</CardTitle>
          <StandardDayEditor
            stored={view.standardDayMinutes ?? null}
            effective={effective}
            packDefaultMinutes={policy.standardDayPackDefaultMinutes}
            countryCodes={entitled}
            error={errors.standardDay}
            onChange={(minutes) => onField("standardDayMinutes", minutes)}
          />
        </Card>
        <LeaveRules categories={view.employeeCategories} onChange={onCategory} />
      </div>
      <OvertimeRules rule={view.overtimeRule} errors={errors} scope={scope} entitled={entitled} standardDayMinutes={effective}
        weeklyDays={Number(fullTime?.workingDays) || 5} onChange={onOvertime} />
    </div>
  );
}
