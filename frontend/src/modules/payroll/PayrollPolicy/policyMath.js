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

// Attendance phase 6: a category's working days against the weekly off days the attendance check uses.
// weeklyOffDays: the policy's list of weekday numbers, or null = each country's weekend (two days everywhere today).
// Returns the warning text, or null when they agree (or the category has no fixed schedule).
export function workingDaysMismatch(cat, weeklyOffDays) {
  const days = Number(cat?.workingDays || 0);
  if (!days) return null;
  const custom = Array.isArray(weeklyOffDays);
  const open = custom ? 7 - weeklyOffDays.length : 5;
  if (days === open) return null;
  const where = custom ? "the weekly off days in Integrations › Attendance" : "each country's weekend (for example Sat & Sun, or Fri & Sat in Saudi Arabia)";
  return `${trim(days)} working day${days === 1 ? "" : "s"} a week here, but ${where} leave${custom ? "" : "s"} ${open}. `
    + `Attendance, uploads and the payroll check expect ${open} days; this number is used only for weekly overtime. Change one of them so they agree.`;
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

// Decimal places a currency's overtime rate may have: whole units for JPY (no minor unit), else 2. Same rule as the payroll rounding
// (backend overtime.currency_places / service._WHOLE_UNIT_CURRENCIES).
export const WHOLE_UNIT_CURRENCIES = ["JPY"];
export const MAX_OVERTIME_RATE = 1000000;
export const ratePlaces = (currency) => (WHOLE_UNIT_CURRENCIES.includes(String(currency || "").toUpperCase()) ? 0 : 2);

// Why a typed overtime rate per hour is refused, or null when it is fine (blank = no rate, also fine). Mirrors the server's checks.
export function overtimeRateProblem(value, currency) {
  if (isBlank(value)) return null;
  const text = String(value).trim().replace(/,/g, "");
  if (!/^\d+(\.\d+)?$/.test(text)) return "Enter an amount such as 250 or 250.50 (numbers only).";
  const n = Number(text);
  if (!(n > 0)) return "Enter an amount more than 0.";
  if (n > MAX_OVERTIME_RATE) return `That looks too high (at most ${MAX_OVERTIME_RATE.toLocaleString("en-US")} an hour).`;
  const places = ratePlaces(currency);
  const typed = text.includes(".") ? text.split(".")[1].replace(/0+$/, "").length : 0;
  if (typed > places) return places === 0 ? `${currency} has no decimals: enter a whole amount.` : `Use at most ${places} decimal places.`;
  return null;
}

// The rates map to send: blanks dropped, commas removed, codes upper-case. The server formats the amounts.
export function cleanOvertimeRates(rates) {
  return Object.fromEntries(Object.entries(rates || {})
    .filter(([, v]) => !isBlank(v))
    .map(([c, v]) => [String(c).toUpperCase(), String(v).trim().replace(/,/g, "")]));
}

// Currencies that still need a rate while overtime is on: [currency]. Only currencies with countries paid at the organisation's rate
// count (a country paid at its legal multiplier needs none). Empty when overtime is off or every currency has a rate.
export function overtimeMissing(rule, currencies) {
  if (!rule?.enabled) return [];
  const rates = rule.overtimeHourlyRates || {};
  return (currencies || []).filter((c) => (c.countries || []).length > 0 && isBlank(rates[c.currency])).map((c) => c.currency);
}

// The same sum payroll does: hours x the rate, rounded once to the currency's places.
export function overtimeExample({ rate, currency, hours = 5 }) {
  if (isBlank(rate) || overtimeRateProblem(rate, currency)) return null;
  const r = Number(String(rate).replace(/,/g, ""));
  const f = 10 ** ratePlaces(currency);
  return { rate: r, hours, amount: Math.round(r * hours * f) / f };
}

export const money = (n) => Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// ── Unsaved changes ──

const DRAFT_SECTIONS = {
  name: [0, "Policy name"], description: [0, "Description"], status: [0, "Status"], effectiveDate: [0, "Effective date"],
  basicPct: [0, "Basic %"], hraPct: [0, "HRA %"], allowanceComponents: [0, "Allowances"],
  overtimeRule: [2, "Overtime rules"], standardDayMinutes: [1, "Standard working day"],
  standardMinimumMinutes: [1, "Standard half-day hours"], standardGraceMinutes: [1, "Standard grace"],
};

// [{tab, label}] for the drafted sections. Hours and paid leave are saved together but edited on two tabs, so they are listed apart.
export function draftChanges(draft, policy) {
  return Object.keys(draft).flatMap((key) => {
    if (key === "overtimeRule") {
      // The Working hours switch is saved on the overtime rule but edited on Employee Categories: list the two apart.
      const before = policy?.overtimeRule || {};
      const after = draft[key] || {};
      const source = (r) => (r.thresholdSource === "category_hours" ? "category_hours" : "standard_day");
      const switched = source(before) !== source(after);
      const others = Object.keys(after).some((k) => k !== "thresholdSource" && JSON.stringify(after[k] ?? null) !== JSON.stringify(before[k] ?? null));
      return [switched && { tab: 1, label: "Working hours come from" }, (others || !switched) && { tab: 2, label: "Overtime rules" }].filter(Boolean);
    }
    if (key !== "employeeCategories") return [{ tab: DRAFT_SECTIONS[key]?.[0] ?? 0, label: DRAFT_SECTIONS[key]?.[1] || key }];
    const saved = new Map((policy?.employeeCategories || []).map((c) => [c.category, c]));
    const paidLeave = draft[key].some((c) => !!c.paidLeaveEligible !== !!saved.get(c.category)?.paidLeaveEligible);
    const hours = changedCategories(draft[key], policy?.employeeCategories).length > 0;
    return [hours && { tab: 1, label: "Employee categories" }, paidLeave && { tab: 2, label: "Paid leave" }].filter(Boolean);
  });
}

// ── Working hours come from (Plan C, 2026-12-29): overtimeRule.thresholdSource ──
export const HOURS_SOURCES = [
  { value: "standard_day", title: "Standard working day" },
  { value: "category_hours", title: "Employee categories" },
];

export const fmtDay = (minutes) => {
  const h = Math.floor(Number(minutes || 0) / 60);
  const m = Number(minutes || 0) % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
};

export const hoursSourceOf = (view) => (view?.overtimeRule?.thresholdSource === "category_hours" ? "category_hours" : "standard_day");

// Categories that expect fewer hours than the standard day: on "Standard working day" their employees would show short marks.
export function shorterCategories(categories, standardMinutes) {
  return (categories || []).filter((c) => {
    const h = Number(c.expectedHours || 0);
    return h > 0 && h * 60 < Number(standardMinutes || 0);
  });
}
