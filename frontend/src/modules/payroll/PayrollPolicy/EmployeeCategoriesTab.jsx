// Policy > Employee Categories: "Working hours come from" (the standard day or each category's hours), then expected days and hours per
// category. Paid leave per category is on the Leave & Overtime tab.
import { CalendarDays, Lock, Users } from "lucide-react";
import { EMPLOYEE_CATEGORY_LABELS } from "../../../service/payrollService";
import { categoryHelp, categorySummary, fmtDay, hoursSourceOf, monthlyDays, monthlyHours, weeklyHours, workingDaysMismatch } from "./policyMath";
import { ExpandableCard, NumberField } from "./policyUi";
import WorkingHoursCard from "./WorkingHoursCard";

function Group({ title, children }) {
  return (
    <fieldset className="rounded-[12px] border border-border px-4 pb-4 pt-2">
      <legend className="px-1 text-[11px] font-bold uppercase tracking-wide text-foreground-muted">{title}</legend>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">{children}</div>
    </fieldset>
  );
}

function Computed({ label, value }) {
  return (
    <div>
      <p className="mb-1.5 text-[12px] font-semibold text-foreground-muted">{label}</p>
      <p className="rounded-[10px] bg-surface-muted px-3 py-2 text-[13px] font-semibold text-foreground">{value}</p>
    </div>
  );
}

export default function EmployeeCategoriesTab({ categories, errors, onChange, weeklyOffDays = null, view, policy, entitled, onField, onOvertime }) {
  const hoursCard = view && policy
    ? <WorkingHoursCard view={view} policy={policy} entitled={entitled} errors={errors} onField={onField} onOvertime={onOvertime} />
    : null;
  if (!categories?.length) {
    return (
      <div className="space-y-4">
        {hoursCard}
        <p className="text-[13px] text-foreground-muted">This policy has no employee categories yet.</p>
      </div>
    );
  }
  const onStandard = view ? hoursSourceOf(view) === "standard_day" : false;
  const fallback = policy?.standardDayMinutes ? policy?.standardDayPackDefaultMinutes : policy?.standardDayEffectiveMinutes;
  const standard = Number(view?.standardDayMinutes || fallback || 480);
  return (
    <div className="space-y-4">
      {hoursCard}
      <div>
        <h2 className="text-[15px] font-bold text-foreground">Employee categories</h2>
        <p className="text-[12px] text-foreground-muted">
          {onStandard
            ? "Daily hours are greyed while the standard working day drives attendance. Working days and weekly hours stay editable."
            : "Each category's daily hours drive attendance, short days and overtime for its employees."}
        </p>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 items-start">
        {categories.map((cat) => {
          const error = (field) => errors[`cat:${cat.category}:${field}`];
          const set = (field) => (value) => onChange(cat.category, field, value);
          const mismatch = workingDaysMismatch(cat, weeklyOffDays);
          return (
            <ExpandableCard
              key={cat.category}
              title={EMPLOYEE_CATEGORY_LABELS[cat.category] || cat.category}
              subtitle={categorySummary(cat)}
              hasError={Object.keys(errors).some((k) => k.startsWith(`cat:${cat.category}:`))}
              badge={<Users size={16} className="text-foreground-muted" />}
            >
              <div className="relative" data-testid={`category-daily-${cat.category}`}>
              <div className={onStandard ? "pointer-events-none opacity-40 grayscale" : ""} aria-hidden={onStandard}>
              <Group title="Daily">
                <NumberField label="Expected hours" unit="h" max="24" value={cat.expectedHours} onChange={set("expectedHours")} error={error("expectedHours")}
                  help="A day with these hours or more (less the grace time) is a full day. On Employee categories overtime starts after them." />
                <NumberField label="Half-day hours" unit="h" max="24" value={cat.minimumHours} onChange={set("minimumHours")} error={error("minimumHours")}
                  help="Worked from these hours up to the expected hours counts as a half day (half a day unpaid). Fewer hours count as absent (the whole day unpaid). An admin can change a day in Attendance › Summary › Day overrides." />
                <NumberField label="Grace time" unit="min" max="1440" value={cat.graceTimeMinutes} onChange={set("graceTimeMinutes")} error={error("graceTimeMinutes")}
                  help="A day short of the expected hours by no more than this still counts as a full day." />
              </Group>
              </div>
              {onStandard && (
                <div className="absolute inset-0 flex items-center justify-center">
                  <span data-testid={`category-daily-locked-${cat.category}`}
                    className="flex items-center gap-2 rounded-full border border-dashed border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-foreground-muted shadow-sm">
                    <Lock size={13} /> Using Standard working day ({fmtDay(standard)})
                  </span>
                </div>
              )}
              </div>
              <Group title="Weekly">
                <NumberField label="Working days" unit="days" max="7" value={cat.workingDays} onChange={set("workingDays")} error={error("workingDays")}
                  help="Weekly overtime starts after this many working days (× the daily hours)." />
                <NumberField label="Expected hours" unit="h" max="168" step="0.5" value={cat.expectedWeeklyHours} onChange={set("expectedWeeklyHours")}
                  error={error("expectedWeeklyHours")} placeholder={`${Number(cat.workingDays || 0) * Number(cat.expectedHours || 0)}`}
                  help="Leave empty to use days × daily hours. On Employee categories this is the weekly limit when weekly overtime is on (Leave & Overtime)." />
                <Computed label="Total" value={`${Number(weeklyHours(cat).toFixed(2))}h / week`} />
              </Group>
              <Group title="Monthly (average month)">
                <Computed label="Working days" value={`about ${Number(monthlyDays(cat).toFixed(1))}`} />
                <Computed label="Expected hours" value={`about ${Math.round(monthlyHours(cat))}h`} />
              </Group>
              <p className="text-[12px] font-semibold text-foreground" aria-live="polite" data-testid={`category-help-${cat.category}`}>{categoryHelp(cat)}</p>
              {mismatch && (
                <p role="status" data-testid={`category-days-mismatch-${cat.category}`}
                  className="rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2 text-[12px] text-foreground">{mismatch}</p>
              )}
            </ExpandableCard>
          );
        })}
      </div>
      <p className="inline-flex items-center gap-2 rounded-full border border-border bg-surface-muted px-3 py-1.5 text-[12px] text-foreground-muted"
        data-testid="weekly-off-location">
        <CalendarDays size={13} /> Weekly off days are set in <strong className="text-foreground">Integrations › Attendance</strong>.
      </p>
      <p className="text-[11px] text-foreground-muted">
        Monthly figures are an average (52 weeks ÷ 12). Attendance shows the exact working days of a month, after weekly offs and each country&apos;s holidays.
      </p>
    </div>
  );
}
