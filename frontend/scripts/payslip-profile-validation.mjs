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
check("India words line unchanged", p.netInWordsLine("IN", "Eighteen Thousand Four Hundred Fifty", "Indian Rupee") === "Eighteen Thousand Four Hundred Fifty Only.");
check("TT words line names the currency", p.netInWordsLine("TT", "Sixteen Thousand", "Trinidad and Tobago Dollar") === "Trinidad and Tobago Dollar Sixteen Thousand Only.");
check("the on-screen payslip uses the profile", stub.includes("earningLabels(") && stub.includes("netInWordsLine("));
check("no hard-coded Indian earnings labels remain on the generic branch",
  !stub.includes('{ label: "HRA", amount: payslip.hra }') && !stub.includes('{ label: "Special Allowance", amount: payslip.specialAllowance }'));

if (failures.length) { console.error(`payslip-profile validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("payslip-profile validation passed");
