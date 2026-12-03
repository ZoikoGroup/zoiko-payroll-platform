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

if (failures.length) { console.error(`payslip-profile validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("payslip-profile validation passed");
