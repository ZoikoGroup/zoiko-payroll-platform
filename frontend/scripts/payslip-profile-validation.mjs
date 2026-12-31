// QA BUG-004: on-screen payslip wording per country; India unchanged.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const p = await import(pathToFileURL(resolve(SRC, "utils/payslipProfile.js")).href);
const stub = readFileSync(resolve(SRC, "modules/payroll/PaySlips/PayslipStub.jsx"), "utf-8").replace(/\r\n/g, "\n");

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

check("India keeps its labels", eq(p.earningLabels("IN"), { basic: "Basic Pay", hra: "HRA", special: "Special Allowance" }));
check("no country defaults to India", eq(p.earningLabels(undefined), p.earningLabels("IN")));
for (const c of ["TT", "US", "DE", "AU", "CA", "SG", "BB"]) {
  check(`${c}: Basic Salary / Housing Allowance / Other Allowances`,
    eq(p.earningLabels(c), { basic: "Basic Salary", hra: "Housing Allowance", special: "Other Allowances" }));
}
check("India words line unchanged", p.netInWordsLine("IN", "Eighteen Thousand Four Hundred Fifty", 18450, "INR") === "Eighteen Thousand Four Hundred Fifty Only.");
check("TT: whole amount", p.netInWordsText(16164, "TTD") === "Sixteen Thousand One Hundred Sixty-Four Trinidad and Tobago Dollars Only");
check("TT: with cents", p.netInWordsText(16164.5, "TTD") === "Sixteen Thousand One Hundred Sixty-Four Trinidad and Tobago Dollars and Fifty Cents Only");
check("singular for one", p.netInWordsText(1, "USD") === "One US Dollar Only" && p.netInWordsText(1.01, "USD") === "One US Dollar and One Cent Only");
check("yen has no minor unit", p.netInWordsText(1234567.89, "JPY") === "One Million Two Hundred Thirty-Four Thousand Five Hundred Sixty-Eight Japanese Yen Only");
check("pence / kronor / dirhams", p.netInWordsText(0.5, "GBP") === "Zero Pounds Sterling and Fifty Pence Only"
  && p.netInWordsText(-12.25, "SEK") === "Minus Twelve Swedish Kronor and Twenty-Five Ore Only" && p.netInWordsText(21, "AED") === "Twenty-One UAE Dirhams Only");
check("no lakh / crore for another country", !/Lakh|Crore/.test(p.netInWordsText(12345678, "USD")));
check("netInWordsLine uses the new text for TT", p.netInWordsLine("TT", "ignored", 16164, "TTD") === p.netInWordsText(16164, "TTD"));
check("the on-screen payslip uses the profile", stub.includes("earningLabels(") && stub.includes("netInWordsLine("));
check("no hard-coded Indian earnings labels remain on the generic branch",
  !stub.includes('{ label: "HRA", amount: payslip.hra }') && !stub.includes('{ label: "Special Allowance", amount: payslip.specialAllowance }'));

// India payslip (ZP-IN-PSL-001, 2026-12-31): its own view, the same rows and words as the India PDF.
const inps = await import(pathToFileURL(resolve(SRC, "modules/payroll/PaySlips/indiaPayslip.js")).href);
const spec = { basicPay: 25000, hra: 5000, specialAllowance: 0, overtime: 0, allowanceItems: [], salary: 30000,
  pf: 3000, professionalTax: 200, tds: 0, esi: 0, totalDeductions: 3200, netPay: 26800 };
const inEarn = inps.earningRows(spec);
const inDed = inps.deductionRows(spec, "Karnataka");
check("India earnings show Overtime at 0.00", inEarn.some((r) => r.label === "Overtime" && r.amount === 0));
check("India deductions show PF, PT with its state, TDS and ESI (zeros included)",
  eq(inDed.map((r) => r.label), ["Provident Fund (PF)", "Professional Tax — Karnataka", "Income Tax (TDS)", "Employee State Insurance (ESI)"]));
check("spec example adds up (net 26,800)", inps.totalsProblems(inEarn, inDed, spec).length === 0);
check("a total mismatch is reported, not adjusted", inps.totalsProblems(inEarn, inDed, { ...spec, netPay: 26000 }).length === 1);
{
  const noSplit = { ...spec, employee: "Aarav Mehta", basicPay: 0, hra: 0, specialAllowance: 0, salary: 80000, pf: 0, totalDeductions: 200, netPay: 79800 };
  const noSplitEarn = inps.earningRows(noSplit);
  const msgs = inps.totalsProblems(noSplitEarn, inps.deductionRows(noSplit, "Karnataka"), noSplit);
  check("no split: the warning names Basic, HRA and Special Allowance with the amounts",
    msgs.length === 1 && msgs[0] === "Basic, HRA and Special Allowance are not set for Aarav Mehta: they are all \u20b90.00, but the gross salary is \u20b980000.00.");
  const fix = inps.totalsFix(noSplitEarn, noSplit);
  check("no split: the fix points to the employee (Employees \u2192 Aarav Mehta \u2192 Edit \u2192 Salary structure), not Payroll Policy",
    fix.startsWith("Open Employees \u2192 Aarav Mehta \u2192 Edit \u2192 Salary structure.") && !fix.includes("Payroll Policy") && fix === inps.splitFix("Aarav Mehta"));
  check("net mismatch only: the fix is to recalculate", inps.totalsFix(inEarn, { ...spec, netPay: 26000 }) === inps.LINES_FIX);
}
check("amount in words", inps.amountInWords(26800) === "Rupees Twenty-Six Thousand Eight Hundred Only"
  && inps.amountInWords(0) === "Rupees Zero Only" && inps.amountInWords(1.01) === "Rupees One and Paise One Only"
  && inps.amountInWords(123456.78) === "Rupees One Lakh Twenty-Three Thousand Four Hundred Fifty-Six and Paise Seventy-Eight Only");
check("guardian label follows the relationship", eq(inps.guardianRow({ guardian_name: "R Mehta", guardian_relationship: "Spouse" }), ["Spouse's Name", "R Mehta"])
  && inps.guardianRow({ guardian_name: "R Mehta" }) === null);
check("work location falls back to the organisation's registered state",
  inps.workLocation({}, { jurisdictionCountry: "IN", jurisdictionState: "Karnataka" }) === "Karnataka"
  && inps.workLocation({ workState: "Maharashtra" }, { jurisdictionCountry: "IN", jurisdictionState: "Karnataka" }) === "Maharashtra");
check("employer EPS split is never shown with the PF total",
  eq(inps.employerRows({ employerPf: 3000, employerEps: 2083, employerPfResidual: 917 }).map((r) => r.amount), [917, 2083]));
check("India payslips open the India view", stub.includes("<IndiaPayslipView payslip={payslip}"));

if (failures.length) { console.error(`payslip-profile validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("payslip-profile validation passed");
