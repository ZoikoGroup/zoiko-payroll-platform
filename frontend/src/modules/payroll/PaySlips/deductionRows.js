// Every component that is part of a payslip's Total Deductions must be a row of its own (QA 2026-12-15, payslip 1060:
// Provident Fund 1,800 + Professional Tax 200 were listed, Total Deductions said 3,000).
//
// The engine's total_deductions = attendance (LOP) deduction + every statutory component. The on-screen payslip used to
// list only the statutory fields it knew by name, so the LOP deduction and the employee Labour Welfare Fund were summed
// into the total but never shown. They have rows now; `reconcileDeductionRows` is the safety net for any component a
// country adds later: whatever the named rows do not explain is shown as its own "Other deductions" row, so the rows
// always add up to the total.

const num = (v) => Number(v) || 0;
const cents = (v) => Math.round(num(v) * 100);

/** Rows for the two components that count in the total but had no row: LOP (unpaid leave) and the employee LWF. */
export function leaveAndWelfareRows(payslip, labels = {}) {
  const days = num(payslip.unpaidLeaveDays);
  const country = String(payslip.country || payslip.countryCode || "").toUpperCase();
  const lopBase = country === "HK" ? "No-pay Leave Deduction" : "LOP Deduction";
  const lopLabel = num(payslip.attendanceDeduction) > 0 && days > 0
    ? `${lopBase} (${days} day${days === 1 ? "" : "s"})` : lopBase;
  return [
    { label: lopLabel, amount: num(payslip.attendanceDeduction) },
    { label: labels.employeeLwf || "Labour Welfare Fund", amount: num(payslip.employeeLwf) },
  ];
}

/** Returns the rows plus, when the stored total is larger than the rows, one extra row for the difference. */
export function reconcileDeductionRows(rows, storedTotal) {
  const total = num(storedTotal);
  const shown = rows.reduce((s, r) => s + cents(r.amount), 0);
  const gap = cents(total) - shown;
  if (total > 0 && gap > 0) {
    return [...rows, { label: "Other deductions", amount: gap / 100, unitemised: true }];
  }
  return rows;
}

export const sumRows = (rows) => rows.reduce((s, r) => s + cents(r.amount), 0) / 100;
