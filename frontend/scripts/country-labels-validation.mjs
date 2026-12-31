import { readFileSync, readdirSync, statSync } from "node:fs";
// No label leakage (2026-12-04): a France / UAE / New Zealand / Japan payroll screen must not show another country's statutory
// names (India's TDS / PAN / PF / ESI / Professional Tax, HK "Salaries Tax" on the UAE, UK Workplace Pension / National Insurance),
// and right-to-left or shared-symbol currencies are shown with their ISO code.
import { getPayrollLabels, getIdentityField } from "../src/utils/jurisdictionLabels.js";
import { formatCurrency, createCurrencyFormatterForCode } from "../src/utils/currency.js";

let failed = 0;
const check = (name, ok) => { if (!ok) { failed++; console.error("FAIL", name); } };
const LEAKS = /\b(TDS|PAN|PF|ESI|Provident|Professional Tax|Workplace Pension|National Insurance|Salaries Tax|Employee State)\b/;

for (const c of ["FR", "AE", "NZ", "JP"]) {
  const labels = getPayrollLabels(c);
  for (const [k, v] of Object.entries(labels)) {
    if (typeof v === "string") check(`${c}.${k} leaks: ${v}`, !LEAKS.test(v));
  }
  check(`${c} identity label is not PAN`, getIdentityField({ country: c, complianceFields: {} }).label !== "PAN");
}
check("FR income tax is PAS", getPayrollLabels("FR").incomeTax.startsWith("PAS"));
// Singapore (Bug 14A): the SHG fund is "SHG Contribution" (as on the PDF), and there is no "TDS" column (no withholding).
check("SG SHG is SHG Contribution", getPayrollLabels("SG").professionalTax === "SHG Contribution");
check("SG has no payroll income tax", getPayrollLabels("SG").noPayrollIncomeTax === true && !LEAKS.test(getPayrollLabels("SG").incomeTax));
// Bug 14B: the payslip screen lists the SHG per fund from the server's sgShgLines (the same lines as the PDF).
check("SG payslip uses the SHG fund lines", readFileSync(new URL("../src/modules/payroll/PaySlips/PayslipStub.jsx", import.meta.url), "utf8")
  .includes("payslip.sgShgLines.map(({ label, amount }) => ({ label, amount }))"));
check("AE has no payroll income tax", getPayrollLabels("AE").noPayrollIncomeTax === true && !/Salaries/.test(getPayrollLabels("AE").incomeTax));
// Cayman Islands / Bahamas (2026-12-11): no income tax, so never India's "TDS"; Cayman's pension is not the UK Workplace Pension.
for (const c of ["KY", "BS"]) {
  check(`${c} has no payroll income tax`, getPayrollLabels(c).noPayrollIncomeTax === true && !LEAKS.test(getPayrollLabels(c).incomeTax));
}
check("KY pension is the mandatory pension", getPayrollLabels("KY").employeePension === "Mandatory Pension (Employee)"
  && getPayrollLabels("KY").employerPension === "Mandatory Pension (Employer)");
check("CA tax column is not titled just Federal Tax (it is federal + provincial)", getPayrollLabels("CA").incomeTax === "Income Tax (federal + provincial)");
check("KYD shows the ISO code, not a US-looking $", formatCurrency(5000, "KYD").startsWith("KYD"));
check("IN keeps its own wording", getPayrollLabels("IN").incomeTax === "TDS" && getPayrollLabels("IN").pf === "Provident Fund (PF)");
check("UK keeps its own wording", getPayrollLabels("UK").niEmployee === "National Insurance");

check("AED shows the ISO code", formatCurrency(1234.5, "AED") === "AED 1,234.50");
check("SAR shows the ISO code", formatCurrency(10, "SAR").startsWith("SAR "));
check("JPY shows JPY, not the shared yen sign", formatCurrency(1000, "JPY").startsWith("JPY "));
check("AED formatter shows the ISO code", createCurrencyFormatterForCode("AED")(5).startsWith("AED"));
check("EUR keeps its symbol", formatCurrency(5, "EUR").includes("€"));

// Country names, not nationality words (2026-12-30): a screen says "Belgium payslip" / "Switzerland Employer Profile",
// never "Belgian payslip" / "Swiss Employer Profile". Nationality words stay only where they describe a person, a
// currency or an official name (Swiss resident, Swedish Kronor, South African ID), which never sit before these nouns.
const NATIONALITY_BEFORE_NOUN = /\b(Belgian|Swiss|Polish|Malaysian|Mexican|Saudi|South African|Dutch|German|Irish|Brazilian|Italian|Swedish|Spanish|French|Canadian|Australian|Japanese|Singaporean) (payroll|payslip|Payslip|Employer Profile|employer profile|IBAN|tenant|organisation|organization|statutory|Statutory|compliance|Compliance|employer|Employer|tax pack|pack|setup|Setup|classification|GOSI)\b/;
const srcRoot = new URL("../src/", import.meta.url);
const walk = (dir) => readdirSync(dir).flatMap((name) => {
  const url = new URL(name, dir);
  if (statSync(url).isDirectory()) return walk(new URL(`${name}/`, dir));
  return /\.(jsx?|tsx?)$/.test(name) && !name.endsWith(".generated.js") ? [url] : [];
});
for (const file of walk(srcRoot)) {
  let inBlock = false;
  readFileSync(file, "utf8").split(/\r?\n/).forEach((line, i) => {
    const t = line.trim();
    if (inBlock) { if (t.includes("*/")) inBlock = false; return; }
    if (t.startsWith("/*")) { inBlock = !t.includes("*/"); return; }
    if (t.startsWith("//") || t.startsWith("*") || t.startsWith("{/*")) return;
    const code = line.replace(/\s\/\/\s.*$/, "");
    const m = code.match(NATIONALITY_BEFORE_NOUN);
    check(`${file.pathname.split("/src/")[1]}:${i + 1} says "${m && m[0]}" — use the country name`, !m);
  });
}

if (failed) process.exit(1);
console.log("country-labels validation passed");
