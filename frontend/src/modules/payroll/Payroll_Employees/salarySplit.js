// India salary structure on the employee (2026-12-31): annual Basic and HRA are set on the employee (Employees -> Edit ->
// Salary structure); Special Allowance is the rest of the CTC. The payroll run builds the payslip's Basic, HRA and Special
// Allowance lines from them. Same rules as the server (service._validate_basic_hra).

const num = (v) => (v === "" || v === null || v === undefined ? null : Number(v));
const round2 = (v) => Math.round(v * 100) / 100;

/** The countries whose employees carry an editable Basic / HRA (India only for now). */
export const hasBasicHraSplit = (countryCode) => String(countryCode || "").toUpperCase() === "IN";

/** Annual Basic and HRA from the CTC and the organisation's Payroll Policy split (default 50% / 20%). */
export function splitFromPolicy(ctc, basicPct = 50, hraPct = 20) {
  const c = num(ctc) || 0;
  return { basic: round2((c * (Number(basicPct) || 0)) / 100), hra: round2((c * (Number(hraPct) || 0)) / 100) };
}

/** Special Allowance: the rest of the CTC after Basic and HRA (never shown below 0). */
export function specialAllowance(ctc, basic, hra) {
  return Math.max(0, round2((num(ctc) || 0) - (num(basic) || 0) - (num(hra) || 0)));
}

/** { basic?, hra? } field errors; {} when the values are fine. Blank Basic / HRA is allowed (the policy split is used). */
export function basicHraErrors(ctc, basic, hra) {
  const errors = {};
  const c = num(ctc);
  const b = num(basic);
  const h = num(hra);
  if (b !== null && (Number.isNaN(b) || b <= 0)) errors.basic = "Annual Basic must be more than 0.";
  if (h !== null && (Number.isNaN(h) || h < 0)) errors.hra = "Annual HRA can't be negative.";
  if (!errors.basic && !errors.hra && b !== null && h !== null && c !== null && b + h > c) {
    errors.hra = "Annual Basic and HRA together can't be more than the annual CTC. Special Allowance is the rest of the CTC.";
  }
  return errors;
}
