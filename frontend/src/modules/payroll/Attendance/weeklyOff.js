// Weekly off days on the Attendance page, the same rule the payroll attendance check uses:
// the Payroll Policy's days when it sets them, else the weekend of the employee's country
// (Saudi Arabia: Fri + Sat; everyone else: Sat + Sun).
//
// The server sends its table on the active policy as weeklyOffDefaults. WEEKLY_OFF_FALLBACK is
// only used until it arrives (or if it fails) and must match backend/app/modules/payroll/weekly_off.py
// (checked by a backend test).
//
// Payroll Policy / server days: 0 = Monday … 6 = Sunday (Python weekday()).
// Returned days: 0 = Sunday … 6 = Saturday (Date.getDay()).

export const WEEKLY_OFF_FALLBACK = { default: [5, 6], byCountry: { SA: [4, 5] } };

export const JS_DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

const validDays = (days) => Array.isArray(days) && days.every((d) => Number.isInteger(d) && d >= 0 && d <= 6);

export function pythonToJsDays(days) {
  return [...new Set(days.map((d) => (d + 1) % 7))].sort((a, b) => a - b);
}

// (country) -> JS weekday numbers that are off for an employee of that country.
export function weeklyOffResolver(policyDays, defaults) {
  if (validDays(policyDays)) {
    const fixed = pythonToJsDays(policyDays);
    return () => fixed;
  }
  const table = defaults && validDays(defaults.default) ? defaults : WEEKLY_OFF_FALLBACK;
  const byCountry = table.byCountry || {};
  const cache = new Map();
  return (country) => {
    const key = String(country || "").trim().toUpperCase();
    if (!cache.has(key)) cache.set(key, pythonToJsDays(validDays(byCountry[key]) ? byCountry[key] : table.default));
    return cache.get(key);
  };
}

// Monday-first, so a weekend reads "Sat & Sun" / "Fri & Sat".
export const weeklyOffNames = (jsDays) => (jsDays.length
  ? [...jsDays].sort((a, b) => ((a + 6) % 7) - ((b + 6) % 7)).map((d) => JS_DAY_NAMES[d]).join(" & ") : "none");

// Label for the "Exclude weekly off days (…)" option, for the countries on screen.
export function weeklyOffLabel(offFor, countries) {
  const groups = new Map();
  (countries.length ? countries : [""]).forEach((c) => {
    const names = weeklyOffNames(offFor(c));
    if (!groups.has(names)) groups.set(names, []);
    if (c) groups.get(names).push(c);
  });
  if (groups.size === 1) return [...groups.keys()][0];
  return [...groups.entries()].map(([names, cs]) => `${names}: ${cs.join(", ")}`).join("; ");
}
