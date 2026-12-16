// Belgium payslip lines (ZP-BE-ENG-001 spec §11; Block B3), read straight from
// a payslip's frozen be_calculation_snapshot. Nothing is computed here: every
// amount is the engine's own figure, and the employee lines, the employer
// contribution composition (base / special / holiday / reduction) and the
// obligation deltas are kept apart. The English text is the operator view;
// `key` is the content key the nl / fr / de payslip labels use (D10).

const EMPLOYER_LINE_LABELS = {
  BASE: ["Employer ONSS — base", "be.payslip.employer.onss.base"],
  WAGE_MODERATION: ["Employer ONSS — special (wage moderation)", "be.payslip.employer.onss.wage_moderation"],
  SPECIAL_160: ["Employer ONSS — special (workforce test)", "be.payslip.employer.onss.special_workforce"],
};
const OBLIGATION_LABELS = {
  HOLIDAY_FUND_QUARTERLY: ["Holiday fund contribution — holiday (manual workers)", "be.payslip.obligation.holiday_fund"],
  HOLIDAY_FUND_ANNUAL_DEBIT: ["Holiday fund annual debit — holiday", "be.payslip.obligation.holiday_fund_annual"],
};

// Block L2: the payslip header, section titles and net-pay label with their content keys (nl / fr / de, D10) —
// the same [English, key] shape as every line below; the backend PDF uses the same keys (belgium_payslip_pdf).
export const BE_PAYSLIP_LABELS = {
  header: ["Belgian payslip", "be.payslip.header"],
  bases: ["Bases", "be.payslip.section.bases"],
  employee: ["Employee", "be.payslip.section.employee"],
  employer: ["Employer (not deducted)", "be.payslip.section.employer"],
  obligations: ["Obligations (paid to funds)", "be.payslip.section.obligations"],
  net: ["Net pay", "be.payslip.net"],
};

const nonZero = ([, , amount]) => amount !== undefined && amount !== null && Number(amount) !== 0;

export function beEmployeeLines(snapshot) {
  const s = snapshot || {};
  const exceptional = Object.entries(s.be_withholding_exceptional || {}).map(([group, line]) => [
    `Professional withholding — exceptional (${group.toLowerCase().replace(/_/g, " ")})`,
    `be.payslip.withholding.exceptional.${group.toLowerCase()}`, line?.withholding]);
  return [
    ["Employee ONSS — base", "be.payslip.employee.onss.base", s.be_onss_employee],
    ["Social work bonus — reduction", "be.payslip.employee.onss.work_bonus", s.be_social_work_bonus],
    ["Employee ONSS after reduction", "be.payslip.employee.onss.total", s.be_employee_total],
    ["Professional withholding — regular", "be.payslip.withholding.regular", s.be_withholding_regular],
    ["Fiscal work bonus — reduction (already in the withholding)", "be.payslip.withholding.work_bonus",
      s.be_fiscal_work_bonus],
    ...exceptional,
  ].filter(nonZero).map(([label, key, amount]) => ({ label, key, amount }));
}

export function beEmployerLines(snapshot) {
  const s = snapshot || {};
  const lines = Object.entries(s.be_onss_employer || {}).map(([name, amount]) => {
    const [label, key] = EMPLOYER_LINE_LABELS[name] || [`Employer ONSS — special (${name})`, `be.payslip.employer.${name}`];
    return [label, key, amount];
  });
  const funds = Object.entries(s.be_funds || {}).map(([name, amount]) => [
    `Employer fund — special (${name.toLowerCase().replace(/_/g, " ")})`, `be.payslip.employer.fund.${name.toLowerCase()}`,
    amount]);
  return [
    ...lines,
    ...funds,
    ["Occupational pension — special", "be.payslip.employer.pension_special", s.be_pension_special],
  ].filter(nonZero).map(([label, key, amount]) => ({ label, key, amount }));
}

export function beObligationLines(snapshot) {
  return Object.entries(snapshot?.obligationDeltas || {}).map(([name, amount]) => {
    const [label, key] = OBLIGATION_LABELS[name] || [name, `be.payslip.obligation.${name.toLowerCase()}`];
    return { label, key, amount };
  }).filter((r) => Number(r.amount) !== 0);
}

// Plain words for the snapshot's base keys — the same words as the PDF (belgium_payslip_pdf BE_BASE_LABELS).
export const BE_BASE_LABELS = {
  HOLIDAY_BASE: "Holiday pay base",
  ONSS_EMPLOYEE: "Employee ONSS base",
  ONSS_EMPLOYER: "Employer ONSS base",
  SECTOR_MIN_WAGE: "Sector minimum wage",
  WITHHOLDING_REGULAR: "Taxable pay for withholding (after employee ONSS)",
};

export function beBaseLines(snapshot) {
  return Object.entries(snapshot?.bases || {}).map(([name, amount]) => ({
    label: BE_BASE_LABELS[name] || name.toLowerCase().replace(/_/g, " "), key: `be.payslip.base.${name.toLowerCase()}`, amount,
  }));
}

const isZero = (amount) => amount === undefined || amount === null || amount === "" || Number(amount) === 0;
const eur = (amount) => `EUR ${Number(amount || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

// Bug 12 (2026-12-16): the payslip's Deductions table — only the lines actually deducted (employee ONSS after the
// social work bonus, the professional withholding with the fiscal work bonus already in it), the reductions as
// notes, then any unpaid-leave line and any remainder to the stored total, so the rows add up to Total deductions.
// The same rows as the PDF (belgium_payslip_pdf be_deduction_rows).
export function beDeductionRows(snapshot, totalDeductions, attendanceDeduction) {
  const s = snapshot || {};
  const rows = [];
  if (!isZero(s.be_employee_total)) {
    rows.push({
      label: "Employee ONSS (after social work bonus)", key: "be.payslip.employee.onss.total", amount: s.be_employee_total,
      note: isZero(s.be_social_work_bonus) ? "Employee social security (ONSS)"
        : `Employee ONSS ${eur(s.be_onss_employee)} less social work bonus ${eur(s.be_social_work_bonus)}`,
    });
  }
  if (!isZero(s.be_withholding)) {
    const parts = [];
    if (!isZero(s.be_withholding_regular)) {
      parts.push(`Regular ${eur(s.be_withholding_regular)}${isZero(s.be_fiscal_work_bonus) ? ""
        : ` (fiscal work bonus ${eur(s.be_fiscal_work_bonus)} already deducted)`}`);
    }
    Object.entries(s.be_withholding_exceptional || {}).sort(([a], [b]) => a.localeCompare(b)).forEach(([group, line]) => {
      if (!isZero(line?.withholding)) parts.push(`exceptional (${group.toLowerCase().replace(/_/g, " ")}) ${eur(line.withholding)}`);
    });
    rows.push({ label: "Professional withholding", key: "be.payslip.withholding", amount: s.be_withholding, note: parts.join("; ") });
  }
  if (!isZero(attendanceDeduction)) rows.push({ label: "Unpaid leave deduction", key: "be.payslip.unpaid_leave", amount: attendanceDeduction, note: "" });
  const cents = (v) => Math.round(Number(v || 0) * 100);
  const rest = cents(totalDeductions) - rows.reduce((sum, r) => sum + cents(r.amount), 0);
  if (totalDeductions !== undefined && totalDeductions !== null && rest !== 0) {
    rows.push({ label: "Other deductions", key: "be.payslip.other", amount: rest / 100, note: "" });
  }
  return rows;
}
