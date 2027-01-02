// United Kingdom payslip (ZP-UK-PSL-001 wireframe, 2027-01-01): the rows the on-screen UK payslip shows, in the same order
// and with the same rules as the PDF (backend/app/modules/payroll/uk_payslip_pdf.py). Nothing is calculated: every amount is
// a stored figure; a shortfall against a stored total is shown as "Other pay" / "Other deductions", never left out.

const pence = (v) => Math.round((Number(v) || 0) * 100);
const amount = (v) => pence(v) / 100;

/** 01 EARNINGS: Fixed monthly salary (basic + fixed allowances), named allowances, overtime and bonus when not zero. */
export function earningRows(p) {
  const rows = [{ label: "Fixed monthly salary", amount: (pence(p.basicPay) + pence(p.hra) + pence(p.specialAllowance)) / 100 }];
  for (const a of p.allowanceItems || []) rows.push({ label: a.label || "Allowance", amount: amount(a.amount) });
  if (pence(p.overtime)) rows.push({ label: "Variable-time earnings", amount: amount(p.overtime) });
  if (pence(p.additionalCompensation)) rows.push({ label: "Bonus / additional pay", amount: amount(p.additionalCompensation) });
  return rows;
}

/** 02 DEDUCTIONS: PAYE, Class 1 NI and pension always; loans and unpaid leave only when not zero. */
export function deductionRows(p) {
  const rows = [
    { label: "PAYE income tax", amount: amount(p.tds) },
    { label: "Employee Class 1 NI", amount: amount(p.niEmployee) },
    { label: "Pension", amount: amount(p.employeePension) },
  ];
  if (pence(p.studyLoanDeduction)) rows.push({ label: "Student loan", amount: amount(p.studyLoanDeduction) });
  if (pence(p.postgradLoanDeduction)) rows.push({ label: "Postgraduate loan", amount: amount(p.postgradLoanDeduction) });
  if (pence(p.attendanceDeduction)) {
    const d = Number(p.unpaidLeaveDays) || 0;
    rows.push({ label: `Unpaid leave${d ? ` (${d} day${d === 1 ? "" : "s"})` : ""}`, amount: amount(p.attendanceDeduction) });
  }
  return rows;
}

/** The rows with "Other pay" / "Other deductions" for a shortfall, and the problems that stop the payslip (lines above a
 *  stored total, or a net that is not gross less deductions), worded as the PDF's refusal. */
export function reconcile(earnings, deductions, p, fmt) {
  const gross = pence(p.salary ?? p.totalEarnings);
  const total = pence(p.totalDeductions);
  const net = pence(p.netPay);
  const earned = earnings.reduce((s, r) => s + pence(r.amount), 0);
  const deducted = deductions.reduce((s, r) => s + pence(r.amount), 0);
  const problems = [];
  if (earned > gross) problems.push(`The earnings on this payslip add up to ${fmt(earned / 100)}, but the gross pay is ${fmt(gross / 100)}.`);
  if (deducted > total) {
    problems.push(`The deductions on this payslip add up to ${fmt(deducted / 100)}, but its total deductions are ${fmt(total / 100)}.`);
  }
  if (gross - total !== net) {
    problems.push(`Gross ${fmt(gross / 100)} less deductions ${fmt(total / 100)} is ${fmt((gross - total) / 100)}, but the net pay is ${fmt(net / 100)}.`);
  }
  const e = [...earnings];
  const d = [...deductions];
  if (!problems.length && earned < gross) e.push({ label: "Other pay", amount: (gross - earned) / 100 });
  if (!problems.length && deducted < total) d.push({ label: "Other deductions", amount: (total - deducted) / 100 });
  return { earnings: e, deductions: d, problems };
}

export const LINES_FIX = "Recalculate the payroll run so the payslip lines match its totals. If the run is already approved, "
  + "correct the figures with a correction run.";

/** "QQ123456C" -> "*** ** ** 56 *": only the last pair of digits. */
export function maskNino(nino) {
  const n = String(nino || "").replace(/\s+/g, "").toUpperCase();
  return n.length >= 8 ? `*** ** ** ${n.slice(6, 8)} *` : "Not provided";
}

/** S -> SCOTLAND, C -> WALES, else ENGLAND (the tax code's prefix). */
export function regime(taxCode) {
  const c = String(taxCode || "").trim().toUpperCase();
  return c.startsWith("S") ? "SCOTLAND" : c.startsWith("C") ? "WALES" : "ENGLAND";
}

export const taxYearLabel = (y) => String(y || "").replace("/", "-") || "\u2014";

/** What applies this period beyond the standard lines (the PDF's CONDITIONAL FIELDS box). */
export function conditionalFields(p, uk) {
  const items = [];
  if (uk?.taxBasis && uk.taxBasis !== "Cumulative") items.push(`Tax basis: ${uk.taxBasis} (non-cumulative)`);
  if (pence(p.studyLoanDeduction)) items.push("Student loan repayment deducted");
  if (pence(p.postgradLoanDeduction)) items.push("Postgraduate loan repayment deducted");
  if (pence(p.attendanceDeduction)) items.push("Unpaid leave deducted");
  if (pence(p.overtime)) items.push("Variable-time earnings (overtime) paid");
  return items;
}

/** No DRAFT pill once the run is approved (Approved, Authorized, Paid, Closed) — the same statuses as the PDF. */
export const isApproved = (runStatus) => ["Approved", "Authorized", "Paid", "Closed"].includes(runStatus);
