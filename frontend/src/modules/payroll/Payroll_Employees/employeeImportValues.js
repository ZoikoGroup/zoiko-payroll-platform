// Flexible VALUES for the employee bulk import (dates, amounts, employment
// type, status). Pure functions: anything not understood is returned as
// typed, so the row check still shows the employee exactly what was wrong.

// Countries that write dates month-first (01/15/2026). Everyone else here
// writes day-first (15/01/2026) — India, UK, Europe, Australia, ...
const MONTH_FIRST = new Set(["US", "PR", "PH"]);
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

function iso(y, m, d) {
  const date = new Date(Date.UTC(y, m - 1, d));
  if (date.getUTCFullYear() !== y || date.getUTCMonth() !== m - 1 || date.getUTCDate() !== d) return null;
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

function fullYear(y) {
  const n = Number(y);
  if (String(y).length === 2) return n < 70 ? 2000 + n : 1900 + n;
  return n;
}

// -> "YYYY-MM-DD", or the original text when it can't be read safely.
export function normalizeDateValue(value, countryCode) {
  if (value === null || value === undefined || value === "") return "";
  if (value instanceof Date && !isNaN(value)) {
    // Spreadsheet dates arrive as midnight in some time zone; +12 h then the
    // UTC calendar day is the intended day whatever the browser's zone.
    const shifted = new Date(value.getTime() + 12 * 3600 * 1000);
    return iso(shifted.getUTCFullYear(), shifted.getUTCMonth() + 1, shifted.getUTCDate()) || "";
  }
  const text = String(value).trim();
  let m = text.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);                  // 2026-01-15
  if (m) return iso(+m[1], +m[2], +m[3]) || text;
  m = text.match(/^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2}|\d{4})$/);              // 15/01/2026, 01/15/2026
  if (m) {
    const a = +m[1], b = +m[2], y = fullYear(m[3]);
    let day, month;
    if (a > 12 && b <= 12) [day, month] = [a, b];
    else if (b > 12 && a <= 12) [day, month] = [b, a];
    else if (MONTH_FIRST.has(String(countryCode || "").toUpperCase())) [day, month] = [b, a];
    else [day, month] = [a, b];
    return iso(y, month, day) || text;
  }
  m = text.match(/^(\d{1,2})[-/. ]?([A-Za-z]{3,9})[-/., ]*(\d{2}|\d{4})$/);    // 15-Jan-2026, 15 January 2026
  if (m) {
    const month = MONTHS.indexOf(m[2].slice(0, 3).toLowerCase()) + 1;
    if (month) return iso(fullYear(m[3]), month, +m[1]) || text;
  }
  m = text.match(/^([A-Za-z]{3,9})[-/. ]?(\d{1,2})(?:st|nd|rd|th)?[-/., ]+(\d{4})$/);   // Jan 15, 2026
  if (m) {
    const month = MONTHS.indexOf(m[1].slice(0, 3).toLowerCase()) + 1;
    if (month) return iso(+m[3], month, +m[2]) || text;
  }
  return text;
}

const MULTIPLIERS = [
  [/^(lakhs?|lacs?|l)$/, 100000],
  [/^(crores?|cr)$/, 10000000],
  [/^(k|thousand)$/, 1000],
  [/^(m|mn|million)$/, 1000000],
];

// "12,00,000" / "₹12,00,000" / "INR 1200000" / "12 lakh" / "85k" / "$85,000.00"
// -> a number; anything else -> the original value (fails the CTC check).
export function parseAmount(value) {
  if (typeof value === "number") return value;
  if (value === null || value === undefined) return "";
  const text = String(value).trim();
  if (!text) return "";
  const cleaned = text
    .replace(/\/-|-\/$/g, "")                                         // "12,00,000/-"
    .replace(/\b(lpa)\b/gi, " lakh ")                                  // "12 LPA" = 12 lakh per annum
    .replace(/\b(p\.?\s?a\.?|per\s+annum|per\s+year|annual(ly)?|\/\s*(yr|year|annum))(?=\W|$)/gi, " ")
    .replace(/[₹$£€¥]|\b(inr|rs|usd|gbp|eur|aud|cad|sgd|aed|sar|myr|zar|nzd|chf|jpy|pln|mxn|brl)\b\.?/gi, " ")
    .replace(/(\d)[,\s_'](?=\d)/g, "$1")
    .replace(/[,\s]+/g, " ")
    .trim()
    .toLowerCase();
  const m = cleaned.match(/^(\d+(?:\.\d+)?)\s*([a-z]*)\.?$/);
  if (!m) return text;
  let amount = Number(m[1]);
  if (m[2]) {
    const unit = MULTIPLIERS.find(([re]) => re.test(m[2]));
    if (!unit) return text;
    amount *= unit[1];
  }
  return Number.isFinite(amount) ? Math.round(amount * 100) / 100 : text;
}

const EMPLOYMENT_SYNONYMS = {
  "Full-time": ["full time", "fulltime", "full-time", "ft", "permanent", "regular", "fte"],
  "Part-time": ["part time", "parttime", "part-time", "pt"],
  Contract: ["contract", "contractual", "contractor", "consultant", "temporary", "temp", "fixed term", "fixed-term"],
  Intern: ["intern", "internship", "trainee", "apprentice"],
};
const STATUS_SYNONYMS = {
  Active: ["active", "working", "current", "employed"],
  "On Leave": ["on leave", "leave", "on-leave", "onleave"],
  Inactive: ["inactive", "resigned", "terminated", "left", "exited", "separated", "relieved"],
};

function bySynonym(value, table) {
  const key = String(value ?? "").trim().toLowerCase().replace(/\s+/g, " ");
  if (!key) return "";
  for (const [canonical, words] of Object.entries(table)) {
    if (canonical.toLowerCase() === key || words.includes(key)) return canonical;
  }
  return String(value).trim();
}

export const normalizeEmploymentType = (value) => bySynonym(value, EMPLOYMENT_SYNONYMS);
export const normalizeStatus = (value) => bySynonym(value, STATUS_SYNONYMS);
