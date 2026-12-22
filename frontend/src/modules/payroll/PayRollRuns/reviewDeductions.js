// Deduction columns of the payroll-run review screen (Step 2 "Review Calculations").
//
// Plain JS (no JSX, no API imports) so scripts/run-review-deductions-validation.mjs can run it under Node.
//
// Why this exists (QA BUG-001): the screen used to show only the deductions listed per country in
// CONTRIBUTION_COLUMNS_BY_COUNTRY (payrollService.js). A country with no entry (Trinidad and Tobago and
// ~25 others) showed PAYE only, so Gross - PAYE did not equal Net. Now every employee deduction the
// preview API already returns gets a column, labelled with the country's own payslip label
// (getPayrollLabels), and whatever the API reports as a deduction but has no named field (snapshot-only
// countries) is shown as one "Other deductions" column. So per row:
//   Gross - income tax - every shown deduction column = Net   (to the cent)
// A country that has an explicit list keeps exactly that list (unchanged), plus the same residual
// guard if - and only if - its list does not cover everything.
import { getPayrollLabels } from "../../../utils/jurisdictionLabels.js";

// Preview-API field -> the payslip label key it is labelled with. This is the SHAPE of the API
// response (the engine's generic result fields), not a per-country list.
const GENERIC_DEDUCTION_FIELDS = [
  { previewField: "monthlyPf", labelKey: "pf" },
  { previewField: "monthlyEsi", labelKey: "esi" },
  { previewField: "monthlyPt", labelKey: "professionalTax" },
  { previewField: "monthlySocialSecurity", labelKey: "socialSecurity" },
  { previewField: "monthlyMedicare", labelKey: "medicare" },
  { previewField: "monthlyNi", labelKey: "niEmployee" },
  { previewField: "monthlyEmployeePension", labelKey: "employeePension" },
  { previewField: "monthlyStudyLoanDeduction", labelKey: "studyLoan" },
  { previewField: "monthlyPostgradLoanDeduction", label: "Postgraduate Loan Deduction" },
];

export const OTHER_DEDUCTIONS_ID = "other-deductions";
// A country whose whole residual is ONE known amount names it instead of "Other deductions" (Bug 12, 2026-12-16:
// Belgium's residual is the employee ONSS after the social work bonus — the withholding is the income-tax column).
const RESIDUAL_LABELS = { BE: "Employee ONSS (after work bonus)" };
const EPS = 0.005;
const num = (v) => Number(v) || 0;
const cents = (v) => Math.round(v * 100) / 100;

const isCalculated = (row) => !row.blocked && !row.notCalculated && row.monthlyGross != null;

// The row's own raw preview values (the API row) - `raw` when present, else the row itself.
const rawOf = (row) => row.raw || row;

/**
 * Columns for ONE country group. `explicitColumns` = the existing per-country list ([] when none).
 * Returns [{ id, label, previewField, value(row) }] in display order.
 */
export function deductionColumnsFor(country, rows, explicitColumns = []) {
  const labels = getPayrollLabels(country);
  const calculated = rows.filter(isCalculated);
  // A named line can stand for combined fields (Germany's four social-insurance branches "cover" monthlyPf / monthlyEsi,
  // Bug 21): on that row the combined field is 0, so nothing is counted twice; a column no row still needs is dropped.
  const covered = (row, field) => (rawOf(row).deductionLines || []).some((l) => (l.covers || []).includes(field));
  const fieldValue = (row, field) => (covered(row, field) ? 0 : num(rawOf(row)[field]));
  const stillNeeded = (field) => !calculated.length || calculated.some((r) => !covered(r, field));
  let columns;
  if (explicitColumns.length) {
    columns = explicitColumns.filter((c) => stillNeeded(c.previewField))
      .map((c) => ({ ...c, value: (row) => fieldValue(row, c.previewField) }));
  } else {
    const generic = GENERIC_DEDUCTION_FIELDS
      .filter((f) => calculated.some((r) => Math.abs(fieldValue(r, f.previewField)) > EPS))
      .map((f) => ({ id: f.previewField, label: f.label || labels[f.labelKey], previewField: f.previewField,
        value: (row) => fieldValue(row, f.previewField) }));
    columns = generic;
  }
  // Named lines the API sends per row (deductionLines: Japan's health / pension / child-support / employment insurance /
  // resident tax — Bug 13): one column each, in first-seen order, so they are not lumped into "Other deductions".
  const lineAmount = (row, code) => num(((rawOf(row).deductionLines || []).find((l) => l.code === code) || {}).amount);
  const lineColumns = [];
  calculated.forEach((r) => (rawOf(r).deductionLines || []).forEach((l) => {
    if (l && l.code && !columns.some((c) => c.id === l.code) && !lineColumns.some((c) => c.id === l.code)) {
      lineColumns.push({ id: l.code, label: l.label, previewField: "deductionLines",
        value: (row) => lineAmount(row, l.code) });
    }
  }));
  columns.push(...lineColumns);
  // LOP (unpaid-leave) deduction is part of total deductions too.
  if (!columns.some((c) => c.previewField === "attendanceDeduction")
      && calculated.some((r) => num(rawOf(r).attendanceDeduction) > EPS)) {
    columns.push({ id: "attendanceDeduction", label: "LOP Deduction", previewField: "attendanceDeduction",
      value: (row) => num(rawOf(row).attendanceDeduction) });
  }
  // Residual: what the API counts as a deduction (monthlyContributions = total deductions - income tax)
  // but no column above names - so the row always adds up, whatever the country.
  const namedColumns = [...columns];     // frozen: the residual column must not sum itself
  const named = (row) => namedColumns.reduce((s, c) => s + c.value(row), 0);
  const residual = (row) => cents(num(rawOf(row).monthlyContributions) - named(row));
  if (calculated.some((r) => residual(r) > EPS)) {
    columns.push({ id: OTHER_DEDUCTIONS_ID, label: RESIDUAL_LABELS[String(country || "").toUpperCase()] || "Other deductions",
      previewField: "monthlyContributions",
      value: (row) => Math.max(0, residual(row)) });
  }
  return columns;
}

/**
 * Sets `contribComponents` ({id,label,value}) on every row from its country group's columns.
 * `explicitFor(country)` returns the existing explicit list for a country ([] if none).
 */
export function withDeductionColumns(rows, defaultCountry, explicitFor = () => []) {
  const groups = new Map();
  for (const row of rows) {
    const country = String(row.country || defaultCountry || "").toUpperCase();
    if (!groups.has(country)) groups.set(country, []);
    groups.get(country).push(row);
  }
  const byRow = new Map();
  for (const [country, groupRows] of groups) {
    const columns = deductionColumnsFor(country, groupRows, explicitFor(country));
    for (const row of groupRows) {
      byRow.set(row, columns.map((c) => ({ id: c.id, label: c.label, value: isCalculated(row) ? c.value(row) : null })));
    }
  }
  return rows.map((row) => ({ ...row, contribComponents: byRow.get(row) || [] }));
}

/** Gross - income tax - shown deductions - Net for one calculated row (0 when the row adds up). */
export function reviewRowDifference(row) {
  const shown = (row.contribComponents || []).reduce((s, c) => s + num(c.value), 0);
  return cents(num(row.monthlyGross) - num(row.monthlyTax) - shown - num(row.monthlyNet));
}

/**
 * Extra pay shown beside the regular gross (overtime, rewards, bonus, other compensation): the amount the review table puts in
 * "Extra / Benefits", so that Gross + Extra - Total deductions = Net.
 */
export function rowExtra(row) {
  if (row.monthlyExtra != null) return num(row.monthlyExtra);
  return num(row.rewards) + num(row.bonus) + num(row.otherCompensation);
}

/** Total deductions for one row (null when the row is not calculated): Gross + Extra - Net, never below 0. */
export function rowTotalDeductions(row) {
  if (row.blocked || row.notCalculated || row.attendanceMissing || row.monthlyGross == null || row.monthlyNet == null) return null;
  return cents(Math.max(0, num(row.monthlyGross) + rowExtra(row) - num(row.monthlyNet)));
}

/**
 * The parts of a row's total deductions, for the hover text and the toggle label: every shown deduction column, then income
 * tax (when the country has one). [{ label, value }]; zero amounts are left out.
 */
export function deductionParts(row, incomeTaxLabel, showIncomeTax = true) {
  const parts = (row.contribComponents || []).filter((c) => num(c.value) > EPS).map((c) => ({ label: c.label, value: num(c.value) }));
  if (showIncomeTax && num(row.monthlyTax) > EPS) parts.push({ label: incomeTaxLabel, value: num(row.monthlyTax) });
  return parts;
}

/** "Show breakdown (UIF, PAYE)": the column names the breakdown reveals, at most `max` then "+N more". */
export function breakdownToggleLabel(columnLabels, showing, max = 4) {
  if (showing) return "Hide breakdown";
  const names = [...new Set((columnLabels || []).filter(Boolean))];
  if (!names.length) return "Show breakdown";
  const shown = names.slice(0, max).join(", ");
  return `Show breakdown (${shown}${names.length > max ? `, +${names.length - max} more` : ""})`;
}
