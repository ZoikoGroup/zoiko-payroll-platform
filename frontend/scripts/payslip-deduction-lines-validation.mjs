// QA bug report 2026-11-18 / Bug 1: payslip & run deduction lines.
//   * Canada: federal / provincial / territorial are separate lines that add up
//     to the stored tds ("Federal Tax" used to hide the provincial part);
//   * Australia: the field holding the Medicare Levy SURCHARGE is labelled as such,
//     and the child-support/garnishee total has its own line.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const labels = await import(pathToFileURL(resolve(SRC, "utils/jurisdictionLabels.js")).href);
const stub = readFileSync(resolve(SRC, "modules/payroll/PaySlips/PayslipStub.jsx"), "utf-8");

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };
const sum = (lines) => Math.round(lines.reduce((s, [, a]) => s + (Number(a) || 0), 0) * 100) / 100;

const ca = { country: "CA", tds: 1320, federalIncomeTax: 900, stateIncomeTax: 400, localTax: 0 };
const caLines = labels.getIncomeTaxLines(ca);
check("CA: provincial tax is its own line", caLines.some(([l, a]) => l === "Provincial Income Tax" && a === 400));
check("CA: no line is labelled just 'Federal Tax' for the combined figure", !caLines.some(([l]) => l === "Federal Tax"));
check("CA: income-tax lines add up to tds (incl. TD1X extra 20)", sum(caLines) === 1320);
const caOld = labels.getIncomeTaxLines({ country: "CA", tds: 1000 });
check("CA: an old payslip with no split keeps one honest combined line", caOld.length === 1 && caOld[0][1] === 1000 && /federal \+ provincial/i.test(caOld[0][0]));

check("AU: the medicare field is labelled as the Surcharge", /Surcharge/.test(labels.getPayrollLabels("AU").medicare));
check("AU: PayslipStub lists the child-support/garnishee total", /auStatutoryDeductionsTotal/.test(stub));

// QA bugs 7/8 (2026-12-12): Poland ZUS + health, Ireland USC/PRSI etc. come from the server's snapshotDeductionLines
// (the same lines the PDF prints) — never a second, country-by-country copy that can drift from the PDF.
check("PayslipStub renders the server's snapshotDeductionLines", /payslip\.snapshotDeductionLines/.test(stub));
check("PayslipStub has no Sweden-only seDeductions copy (no line listed twice)", !/seDeductions/.test(stub));
check("MY: the payslip's routing row is labelled SWIFT / BIC (the account has its own row)",
  /=== "MY" \? "SWIFT \/ BIC"/.test(stub));
check("PayslipStub shows State Disability Insurance for every country (Puerto Rico SINOT)",
  /stateDisabilityInsurance/.test(stub) && !/=== "US"[^\n]*stateDisabilityInsurance/.test(stub));

if (failures.length) { console.error(`payslip-deduction-lines validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("payslip-deduction-lines validation passed");
