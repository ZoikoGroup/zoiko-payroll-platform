// France PAS dates: always unambiguous. A date is written YYYY-MM-DD or with the month NAME (1 Dec 2026); a slash date such as 12/01/2026
// is refused because it reads as 1 December or as 12 January depending on who wrote it (that exact input once stored 2026-01-12).
// Plain JS (no JSX, no API) so scripts/pas-import-validation.mjs can run it under Node.
import { normalizeDateValue } from "../Payroll_Employees/employeeImportValues.js";

export const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const SHORT = MONTH_NAMES.map((m) => m.slice(0, 3).toLowerCase());

export function isRealDate(y, m, d) {
  if (![y, m, d].every(Number.isInteger) || y < 1900 || y > 2200 || m < 1 || m > 12 || d < 1) return false;
  return d <= new Date(Date.UTC(y, m, 0)).getUTCDate();
}

export const toIsoDate = (y, m, d) => (isRealDate(y, m, d) ? `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}` : null);

// "2026-12-01" -> "1 December 2026"; anything else is returned unchanged.
export function formatLongDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso ?? ""));
  if (!m || !isRealDate(+m[1], +m[2], +m[3])) return String(iso ?? "");
  return `${+m[3]} ${MONTH_NAMES[+m[2] - 1]} ${m[1]}`;
}

const monthFromName = (name) => SHORT.indexOf(String(name).slice(0, 3).toLowerCase()) + 1;

// -> { iso } for an unambiguous date, { error } otherwise. Accepts a Date (an Excel date cell), YYYY-MM-DD (optionally followed by a time),
// and "1 Dec 2026" / "1 December 2026" / "1-Dec-2026".
export function parseUnambiguousDate(value) {
  if (value instanceof Date) {
    // A spreadsheet date cell is a Date at LOCAL midnight; toISOString() returns the previous day east of UTC. normalizeDateValue is time-zone safe.
    const iso = Number.isNaN(value.getTime()) ? "" : normalizeDateValue(value);
    return iso ? { iso } : { error: "is not a valid date." };
  }
  const s = String(value ?? "").trim();
  if (s === "") return { error: "is empty." };
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T\s].*)?$/.exec(s);
  if (m) { const iso = toIsoDate(+m[1], +m[2], +m[3]); return iso ? { iso } : { error: `"${s}" is not a real calendar date.` }; }
  m = /^(\d{1,2})[\s-]+([A-Za-z]{3,9})\.?[\s,-]+(\d{4})$/.exec(s);
  if (m) {
    const month = monthFromName(m[2]);
    const iso = month ? toIsoDate(+m[3], month, +m[1]) : null;
    return iso ? { iso } : { error: `"${s}" is not a real calendar date.` };
  }
  if (/^\d{1,2}[/.]\d{1,2}[/.]\d{2,4}$/.test(s)) {
    return { error: `"${s}" is ambiguous (day/month or month/day). Write it as YYYY-MM-DD, e.g. 2026-12-01, or with the month name, e.g. 1 Dec 2026.` };
  }
  return { error: `"${s}" is not a date. Write it as YYYY-MM-DD, e.g. 2026-12-01, or with the month name, e.g. 1 Dec 2026.` };
}
