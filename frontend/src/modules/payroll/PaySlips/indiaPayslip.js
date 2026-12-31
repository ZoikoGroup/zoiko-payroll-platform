// India payslip (ZP-IN-PSL-001, 2026-12-31): the rows the on-screen India payslip shows, in the same order and with the same
// rules as the PDF (backend/app/modules/payroll/india_payslip_pdf.py). Nothing is calculated: every amount is a stored figure.
import { leaveAndWelfareRows, reconcileDeductionRows } from "./deductionRows.js";

const num = (v) => Number(v) || 0;
const paise = (v) => Math.round(num(v) * 100);

const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen",
  "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];
const two = (n) => (n < 20 ? ONES[n] : TENS[Math.floor(n / 10)] + (n % 10 ? `-${ONES[n % 10]}` : ""));
const three = (n) => [n >= 100 ? `${ONES[Math.floor(n / 100)]} Hundred` : "", n % 100 ? two(n % 100) : ""].filter(Boolean).join(" ");

/** Whole number in Indian English words (thousand, lakh, crore) — the same words as the PDF. */
export function indianWords(n) {
  if (n === 0) return "Zero";
  const parts = [];
  const crore = Math.floor(n / 10000000);
  if (crore) parts.push(`${indianWords(crore)} Crore`);
  let rest = n % 10000000;
  const lakh = Math.floor(rest / 100000);
  if (lakh) parts.push(`${two(lakh)} Lakh`);
  rest %= 100000;
  const thousand = Math.floor(rest / 1000);
  if (thousand) parts.push(`${two(thousand)} Thousand`);
  rest %= 1000;
  if (rest) parts.push(three(rest));
  return parts.join(" ");
}

/** "Rupees Twenty-Six Thousand Eight Hundred Only"; 1.01 -> "Rupees One and Paise One Only". */
export function amountInWords(amount) {
  const total = Math.abs(paise(amount));
  const rupees = Math.floor(total / 100);
  const p = total % 100;
  return `${num(amount) < 0 ? "Minus " : ""}Rupees ${indianWords(rupees)}${p ? ` and Paise ${indianWords(p)}` : ""} Only`;
}

/** ["Father's name", "Rajesh Mehta"] from the employee's guardian fields, or null when either is missing. */
export function guardianRow(complianceFields) {
  const name = String(complianceFields?.guardian_name || "").trim();
  const relationship = String(complianceFields?.guardian_relationship || "").trim();
  return name && relationship ? [`${relationship}'s name`, name] : null;
}

/** The badge letters when no logo is uploaded (the same rule as the PDF): first letter of the first two words;
 *  "Tester-India 2" -> "TI", "Zoiko Industries Ltd" -> "ZI". Words starting with a digit only when there is no other. */
export function initials(companyName) {
  const words = String(companyName || "").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const lettered = words.filter((w) => /^\p{L}/u.test(w));
  return (lettered.length ? lettered : words).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
}

/** "01–30 Nov 2026"; across months "15 Oct–14 Nov 2026"; across years "15 Dec 2026–14 Jan 2027" (the same as the PDF). */
export function payPeriodText(start, end) {
  const a = new Date(`${String(start).slice(0, 10)}T00:00:00`);
  const b = new Date(`${String(end).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(a.getTime()) || Number.isNaN(b.getTime())) return "";
  const dd = (d) => String(d.getDate()).padStart(2, "0");
  const mon = (d) => d.toLocaleDateString("en-GB", { month: "short" });
  const tail = `${dd(b)} ${mon(b)} ${b.getFullYear()}`;
  if (a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth()) return `${dd(a)}–${tail}`;
  if (a.getFullYear() === b.getFullYear()) return `${dd(a)} ${mon(a)}–${tail}`;
  return `${dd(a)} ${mon(a)} ${a.getFullYear()}–${tail}`;
}

/** Work location: the employee's work state, else the organisation's registered state (the Professional Tax rule). */
export function workLocation(payslip, company) {
  const own = String(payslip?.workState || "").trim();
  if (own) return own;
  const orgCountry = String(company?.jurisdictionCountry || company?.jurisdiction_country || "").toUpperCase();
  return ["IN", "INDIA"].includes(orgCountry) ? String(company?.jurisdictionState || company?.jurisdiction_state || "").trim() : "";
}

const isDearness = (a) => ["da", "dearness", "dearness_allowance"].includes(String(a?.key || "").toLowerCase())
  || String(a?.label || "").trim().toLowerCase().startsWith("dearness");

/** Earnings: Basic pay, House rent allowance, Special allowance, Dearness allowance and Overtime pay always (0.00 when none),
 *  then every other named allowance and additional pay (the same rows and order as the PDF). */
export function earningRows(payslip) {
  const items = payslip.allowanceItems || [];
  const daIndex = items.findIndex(isDearness);
  return [
    { label: "Basic pay", amount: num(payslip.basicPay) },
    { label: "House rent allowance", amount: num(payslip.hra) },
    { label: "Special allowance", amount: num(payslip.specialAllowance) },
    { label: "Dearness allowance", amount: daIndex >= 0 ? num(items[daIndex].amount) : 0 },
    { label: "Overtime pay", amount: num(payslip.overtime) },
    ...items.filter((_a, i) => i !== daIndex).map((a) => ({ label: a.label, amount: num(a.amount) })),
    ...(num(payslip.additionalCompensation) > 0 ? [{ label: "Additional Compensation", amount: num(payslip.additionalCompensation) }] : []),
  ];
}

/** Deductions: Provident fund (EPF), Professional tax (with its state), Income tax (TDS), Employee State Insurance and Other
 *  deductions always (0.00 when none); then LOP and LWF when they apply. "Other deductions" carries any part of the stored
 *  total no line explains (QA F4, the same rule as the PDF). */
export function deductionRows(payslip, state) {
  const named = [
    { label: "Provident fund (EPF)", amount: num(payslip.pf) },
    { label: state ? `Professional tax — ${state}` : "Professional tax", amount: num(payslip.professionalTax) },
    { label: "Income tax (TDS)", amount: num(payslip.tds) },
    { label: "Employee State Insurance", amount: num(payslip.esi) },
  ];
  const rest = leaveAndWelfareRows(payslip, { employeeLwf: "Labour Welfare Fund (LWF)" }).filter((r) => r.amount > 0);
  const gap = reconcileDeductionRows([...named, ...rest], payslip.totalDeductions).find((r) => r.unitemised);
  return [...named, { label: "Other deductions", amount: gap ? gap.amount : 0 }, ...rest];
}

/** Employer contributions that apply; EPS + PF residual are the split of employer PF, so never both with the total. */
export function employerRows(payslip) {
  const eps = num(payslip.employerEps);
  const rows = eps > 0
    ? [{ label: "Employer EPF", amount: num(payslip.employerPfResidual) }, { label: "Employer Pension (EPS)", amount: eps }]
    : [{ label: "Employer EPF", amount: num(payslip.employerPf) }];
  rows.push({ label: "EDLI", amount: num(payslip.employerEdli) }, { label: "Employer ESI", amount: num(payslip.employerEsi) },
    { label: "Employer LWF", amount: num(payslip.employerLwf) }, { label: "Employer NPS", amount: num(payslip.employerNps) });
  return rows.filter((r) => r.amount > 0);
}

/** Overtime hours of this period from the stored overtime calculation. */
export function overtimeHours(facts) {
  return (facts?.lines || []).filter((l) => !l.period).reduce((s, l) => s + num(l.hours), 0);
}

// How to fix it — the same words as the PDF refusal (india_payslip_pdf.py split_fix / LINES_FIX): Basic and HRA are set on
// the employee (Employees -> the employee -> Edit -> Salary structure); the payroll run builds the lines from them.
export function splitFix(employee) {
  const who = String(employee || "").trim() || "the employee";
  return `Open Employees \u2192 ${who} \u2192 Edit \u2192 Salary structure. Enter the annual Basic and HRA (Special Allowance is `
    + "the rest of the CTC) and save. Then recalculate the payroll run. If the run is already approved, correct the payslip instead.";
}
export const LINES_FIX = "Recalculate the payroll run so the payslip lines match its totals. If the run is already approved, "
  + "correct the payslip instead.";

const rupees = (n) => `\u20b9${(Number(n) || 0).toFixed(2)}`;

/** What is wrong when the rows do not add up to the stored gross, total deductions and net pay ([] when they do): one clear
 *  sentence per problem, with the amounts (the same sentences as the PDF refusal). `fmt` formats an amount. */
export function totalsProblems(earnings, deductions, payslip, fmt = rupees) {
  const gross = paise(payslip.salary ?? payslip.totalEarnings);
  const total = paise(payslip.totalDeductions);
  const net = paise(payslip.netPay);
  const earned = earnings.reduce((s, r) => s + paise(r.amount), 0);
  const deducted = deductions.reduce((s, r) => s + paise(r.amount), 0);
  const m = (p) => fmt(p / 100);
  const problems = [];
  if (earned !== gross) {
    problems.push(gross > 0 && earned === 0
      ? `Basic, HRA and Special Allowance are not set for ${String(payslip.employee || "").trim() || "this employee"}: they are all ${m(0)}, but the gross salary is ${m(gross)}.`
      : `The earnings on this payslip (Basic, HRA, Special Allowance and the others) add up to ${m(earned)}, but the gross salary is ${m(gross)}.`);
  }
  if (deducted !== total) problems.push(`The deductions on this payslip add up to ${m(deducted)}, but its total deductions are ${m(total)}.`);
  if (gross - total !== net) problems.push(`Gross ${m(gross)} less deductions ${m(total)} is ${m(gross - total)}, but the net pay is ${m(net)}.`);
  return problems;
}

/** How to fix the problems above: set the salary split when the earnings are missing or do not match the gross, else recalculate. */
export function totalsFix(earnings, payslip) {
  const earned = earnings.reduce((s, r) => s + paise(r.amount), 0);
  return earned !== paise(payslip.salary ?? payslip.totalEarnings) ? splitFix(payslip.employee) : LINES_FIX;
}
