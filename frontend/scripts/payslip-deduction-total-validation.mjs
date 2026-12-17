// QA 2026-12-15 (payslip 1060): Provident Fund 1,800 + Professional Tax 200 were listed but Total Deductions said 3,000.
// Behaviour test of the real row builder: for payslips from several jurisdictions, the rows shown add up to the total,
// the LOP deduction and the employee LWF have their own rows, and an unexplained remainder gets its own row.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const rows = await import(pathToFileURL(resolve(SRC, "modules/payroll/PaySlips/deductionRows.js")).href);
const labels = await import(pathToFileURL(resolve(SRC, "utils/jurisdictionLabels.js")).href);
const stub = readFileSync(resolve(SRC, "modules/payroll/PaySlips/PayslipStub.jsx"), "utf-8");

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

// The same row list PayslipStub builds for a standard (non-snapshot) country, then reconciled against the stored total.
function shownRows(p) {
  const l = labels.getPayrollLabels(p.country);
  const base = [
    ...labels.getIncomeTaxLines(p).map(([label, amount]) => ({ label, amount })),
    { label: l.pf, amount: p.pf }, { label: l.esi, amount: p.esi }, { label: l.professionalTax, amount: p.professionalTax },
    { label: l.socialSecurity, amount: p.socialSecurity || 0 }, { label: l.medicare, amount: p.medicare || 0 },
    ...rows.leaveAndWelfareRows(p),
  ].filter((r) => Number(r.amount) > 0);
  return rows.reconcileDeductionRows(base, p.totalDeductions);
}

const payslips = {
  "IN 1060 (PF 1800 + PT 200 + LOP 1000)": { country: "IN", pf: 1800, esi: 0, professionalTax: 200, attendanceDeduction: 1000, unpaidLeaveDays: 1, tds: 0, totalDeductions: 3000 },
  "IN with Labour Welfare Fund": { country: "IN", pf: 1800, esi: 0, professionalTax: 200, employeeLwf: 20, tds: 500, totalDeductions: 2520 },
  "IN with an unknown component": { country: "IN", pf: 1800, esi: 0, professionalTax: 200, tds: 0, totalDeductions: 3000 },
  "US": { country: "US", socialSecurity: 620, medicare: 145, tds: 900, federalIncomeTax: 900, totalDeductions: 1665 },
  "UK": { country: "UK", tds: 400, niEmployee: 250, totalDeductions: 650, pf: 0, esi: 0, professionalTax: 0 },
  "HK no-pay leave": { country: "HK", attendanceDeduction: 500, unpaidLeaveDays: 2, pf: 1500, esi: 0, professionalTax: 0, totalDeductions: 2000 },
};
for (const [name, p] of Object.entries(payslips)) {
  const shown = shownRows(p);
  check(`${name}: rows add up to Total Deductions`, rows.sumRows(shown) === p.totalDeductions);
}
const in1060 = shownRows(payslips["IN 1060 (PF 1800 + PT 200 + LOP 1000)"]);
check("IN 1060: the 1,000 is the LOP deduction, shown with its day count",
  in1060.some((r) => /^LOP Deduction \(1 day\)$/.test(r.label) && r.amount === 1000) && !in1060.some((r) => r.unitemised));
check("IN: the employee LWF has its own row", shownRows(payslips["IN with Labour Welfare Fund"]).some((r) => /Welfare/.test(r.label) && r.amount === 20));
check("HK: shows 'No-pay Leave Deduction'", shownRows(payslips["HK no-pay leave"]).some((r) => /^No-pay Leave Deduction \(2 days\)$/.test(r.label)));
const unknown = shownRows(payslips["IN with an unknown component"]);
check("An unexplained remainder gets its own 'Other deductions' row", unknown.some((r) => r.label === "Other deductions" && r.amount === 1000 && r.unitemised));
check("When the rows already explain the total, no extra row is added", !shownRows(payslips.US).some((r) => r.unitemised));
check("PayslipStub builds its rows with the shared helpers",
  /leaveAndWelfareRows\(payslip\)/.test(stub) && /reconcileDeductionRows\(deductionRows, payslip\.totalDeductions\)/.test(stub));

if (failures.length) { console.error("payslip-deduction-total-validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("payslip-deduction-total-validation: ok");
