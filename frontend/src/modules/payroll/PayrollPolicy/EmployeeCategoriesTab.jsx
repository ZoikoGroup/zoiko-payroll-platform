// Policy > Employee Categories: expected days and hours per category. Paid leave per category is on the Leave & Overtime tab.
import { Users } from "lucide-react";
import { EMPLOYEE_CATEGORY_LABELS } from "../../../service/payrollService";
import { categoryHelp, categorySummary, monthlyDays, monthlyHours, weeklyHours, workingDaysMismatch } from "./policyMath";
import { ExpandableCard, NumberField } from "./policyUi";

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

export default function EmployeeCategoriesTab({ categories, errors, onChange, weeklyOffDays = null }) {
  if (!categories?.length) {
    return <p className="text-[13px] text-foreground-muted">This policy has no employee categories yet.</p>;
  }
  return (
    <div className="space-y-4">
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
              <Group title="Daily">
                <NumberField label="Expected hours" unit="h" max="24" value={cat.expectedHours} onChange={set("expectedHours")} error={error("expectedHours")}
                  help="Overtime starts after these hours when Leave & Overtime › Overtime starts after is set to each category's expected hours." />
                <NumberField label="Minimum hours" unit="h" max="24" value={cat.minimumHours} onChange={set("minimumHours")} error={error("minimumHours")}
                  help="A present day with fewer hours is a short day: you choose full day, half day or unpaid leave in Attendance › Summary › Review short days. Until then it is paid as a full day." />
                <NumberField label="Grace time" unit="min" max="1440" value={cat.graceTimeMinutes} onChange={set("graceTimeMinutes")} error={error("graceTimeMinutes")}
                  help="A day short by no more than this still counts as a full day." />
              </Group>
              <Group title="Weekly">
                <NumberField label="Working days" unit="days" max="7" value={cat.workingDays} onChange={set("workingDays")} error={error("workingDays")}
                  help="Overtime counted per week starts after this many standard working days." />
                <NumberField label="Expected hours" unit="h" max="168" step="0.5" value={cat.expectedWeeklyHours} onChange={set("expectedWeeklyHours")}
                  error={error("expectedWeeklyHours")} placeholder={`${Number(cat.workingDays || 0) * Number(cat.expectedHours || 0)}`}
                  help="Leave empty to use days × daily hours. Used as the weekly limit when weekly overtime is switched on (Leave & Overtime)." />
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
      <p className="text-[11px] text-foreground-muted">
        Monthly figures are an average (52 weeks ÷ 12). Attendance shows the exact working days of a month, after weekly offs and each country&apos;s holidays.
      </p>
    </div>
  );
}
