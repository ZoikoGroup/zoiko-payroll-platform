// Numbers and checks behind Policy > Employee Categories and Policy > Leave & Overtime. Pure functions, no React.
// Weekly and monthly figures are shown to the admin only; payroll does not read them.

export const POLICY_TAB_KEYS = ["general", "categories", "leave-overtime", "integrations"];

export function policyTabIndex(param) {
  return Math.max(0, POLICY_TAB_KEYS.indexOf(String(param || "").toLowerCase()));
}

// Countries whose payroll has its own overtime rules, so the overtime settings here do not apply to them
// (backend: overtime.COUNTRY_MANAGED; scripts/overtime-validation.mjs checks that both lists match).
export const OWN_OVERTIME_COUNTRIES = ["SA", "SG", "HK", "MX", "DE", "JP", "BE", "BR", "MY", "PL", "NZ"];

// Yearly days an employee starts with when none were set for them (backend: service._DEFAULT_LEAVE_TOTALS, also checked there).
export const DEFAULT_LEAVE_DAYS = { paid: 20, sick: 12, compOff: 5, unpaid: 10 };

export const MULTIPLIER_CHOICES = [1.25, 1.5, 2];

const isBlank = (v) => v === "" || v === null || v === undefined;
const trim = (n, digits = 2) => String(Number(Number(n).toFixed(digits)));

// ── Employee categories ──

export function weeklyHours(cat) {
  return isBlank(cat.expectedWeeklyHours) ? Number(cat.workingDays || 0) * Number(cat.expectedHours || 0) : Number(cat.expectedWeeklyHours);
}

// An average month: 52 weeks / 12.
export const monthlyHours = (cat) => (weeklyHours(cat) * 52) / 12;
export const monthlyDays = (cat) => (Number(cat.workingDays || 0) * 52) / 12;

export function categorySummary(cat) {
  if (!weeklyHours(cat) && !Number(cat.workingDays || 0)) return "No fixed schedule";
  return `${trim(cat.workingDays || 0)} d/wk · ${trim(cat.expectedHours || 0)}h/day · ${trim(weeklyHours(cat))}h/wk`;
}

export function categoryHelp(cat) {
  if (!weeklyHours(cat) && !Number(cat.workingDays || 0)) {
    return "No fixed schedule: days are recorded as worked, and no hours are expected.";
  }
  const days = Number(cat.workingDays || 0);
  const week = isBlank(cat.expectedWeeklyHours)
    ? `${trim(days)} day${days === 1 ? "" : "s"} × ${trim(cat.expectedHours || 0)}h = ${trim(weeklyHours(cat))}h/week`
    : `${trim(weeklyHours(cat))}h/week (your own value)`;
  return `${week} · about ${Math.round(monthlyHours(cat))}h/month`;
}

const CATEGORY_FIELDS = [
  { field: "workingDays", label: "working days", max: 7, whole: true },
  { field: "expectedHours", label: "hours", max: 24, whole: true },
  { field: "minimumHours", label: "hours", max: 24, whole: true },
  { field: "graceTimeMinutes", label: "minutes", max: 1440, whole: true },
  { field: "expectedWeeklyHours", label: "hours", max: 168, optional: true },
];

// {field: message} for one category. Same limits as the API (policy/service.py _validate_category_hours).
export function categoryProblems(cat) {
  const out = {};
  for (const { field, label, max, whole, optional } of CATEGORY_FIELDS) {
    const value = cat[field];
    if (isBlank(value)) {
      if (!optional) out[field] = `Enter ${label} from 0 to ${max}.`;
      continue;
    }
    const n = Number(value);
    if (!Number.isFinite(n) || n < 0 || n > max) out[field] = `Enter ${label} from 0 to ${max}.`;
    else if (whole && !Number.isInteger(n)) out[field] = `Enter whole ${label}.`;
  }
  if (!out.minimumHours && !out.expectedHours && Number(cat.minimumHours) > Number(cat.expectedHours)) {
    out.minimumHours = "Can't be more than the expected hours.";
  }
  return out;
}

// Only categories whose numbers differ from the saved ones are checked, so an old value never blocks another change.
export function changedCategories(categories, savedCategories) {
  const saved = new Map((savedCategories || []).map((c) => [c.category, c]));
  const same = (a, b) => (isBlank(a) ? isBlank(b) : !isBlank(b) && Number(a) === Number(b));
  return (categories || []).filter((c) => {
    const old = saved.get(c.category);
    return !old || CATEGORY_FIELDS.some(({ field }) => !same(c[field], old[field]));
  });
}

// ── Overtime ──

// Missing settings that stop overtime from being paid, in words. Empty when overtime is off or complete.
export function overtimeMissing(rule) {
  if (!rule?.enabled) return [];
  return [isBlank(rule.overtimeBasis) && "how it is counted", isBlank(rule.overtimeMultiplier) && "the multiplier"].filter(Boolean);
}

// The same sum payroll does: monthly base / (weekly hours x 52 / 12), full precision, rounded once at the end.
export function overtimeExample({ monthlyBase = 80000, standardDayMinutes = 480, weeklyDays = 5, multiplier, hours = 2 }) {
  const m = Number(multiplier);
  if (isBlank(multiplier) || !Number.isFinite(m) || m <= 0 || !(standardDayMinutes > 0)) return null;
  const days = weeklyDays >= 1 && weeklyDays <= 7 ? weeklyDays : 5;
  const hourly = monthlyBase / (((standardDayMinutes / 60) * days * 52) / 12);
  return { monthlyBase, hourly, hours, multiplier: m, amount: Math.round(hourly * hours * m * 100) / 100 };
}

export const money = (n) => Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// ── Unsaved changes ──

const DRAFT_SECTIONS = {
  name: [0, "Policy name"], description: [0, "Description"], status: [0, "Status"], effectiveDate: [0, "Effective date"],
  basicPct: [0, "Basic %"], hraPct: [0, "HRA %"], allowanceComponents: [0, "Allowances"],
  overtimeRule: [2, "Overtime rules"], standardDayMinutes: [2, "Standard working day"],
};

// [{tab, label}] for the drafted sections. Hours and paid leave are saved together but edited on two tabs, so they are listed apart.
export function draftChanges(draft, policy) {
  return Object.keys(draft).flatMap((key) => {
    if (key !== "employeeCategories") return [{ tab: DRAFT_SECTIONS[key]?.[0] ?? 0, label: DRAFT_SECTIONS[key]?.[1] || key }];
    const saved = new Map((policy?.employeeCategories || []).map((c) => [c.category, c]));
    const paidLeave = draft[key].some((c) => !!c.paidLeaveEligible !== !!saved.get(c.category)?.paidLeaveEligible);
    const hours = changedCategories(draft[key], policy?.employeeCategories).length > 0;
    return [hours && { tab: 1, label: "Employee categories" }, paidLeave && { tab: 2, label: "Paid leave" }].filter(Boolean);
  });
}
