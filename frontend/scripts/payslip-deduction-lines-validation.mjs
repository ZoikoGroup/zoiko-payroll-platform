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

// QA bug 11 (2026-12-13): one money style per country on the payslip and in the run preview (same table as the PDF).
const money = await import(pathToFileURL(resolve(SRC, "utils/currency.js")).href);
check("NL: payslip money in the Dutch style", money.formatMoneyForCountry(3166.67, "EUR", "NL") === "€ 3.166,67");
check("NL: run preview money in the same style", money.createCurrencyFormatterForCode("EUR", "NL")(3166.67) === "€ 3.166,67");
check("IE: Irish style, not German", money.formatMoneyForCountry(3291.67, "EUR", "IE") === "€3,291.67");
check("DE: German style", money.createCurrencyFormatterForCode("EUR", "DE")(3291.67) === "3.291,67 €");
check("Another currency than the country's own keeps formatCurrency", money.formatMoneyForCountry(1583.33, "USD", "IN") === money.formatCurrency(1583.33, "USD"));

// 2026-12-23: one way to write money per country on the run, the payslip screen and every PDF. The backend test
// (tests/test_payslip_country_profile.py) reads this same table and checks money_format.format_money against it.
const MONEY_SAMPLES = [
  ["NL", "EUR", 123456.78, "€ 123.456,78"],
  ["DE", "EUR", 123456.78, "123.456,78 €"],
  ["FR", "EUR", 123456.78, "123 456,78 €"],
  ["IE", "EUR", 123456.78, "€123,456.78"],
  ["AT", "EUR", 123456.78, "€ 123.456,78"],
  ["PT", "EUR", 123456.78, "123.456,78 €"],
  ["ZA", "ZAR", 123456.78, "R 123 456,78"],
  ["IN", "INR", 123456.78, "₹1,23,456.78"],
  ["IN", "INR", 12345678.9, "₹1,23,45,678.90"],
  ["IN", "INR", 999.5, "₹999.50"],
  ["CH", "CHF", 123456.78, "CHF 123’456.78"],
  ["SE", "SEK", 123456.78, "123 456,78 kr"],
  ["PL", "PLN", 123456.78, "123 456,78 zł"],
  ["BR", "BRL", 123456.78, "R$ 123.456,78"],
  ["JP", "JPY", 123456.78, "¥ 123,457"],
  ["KY", "KYD", 123456.78, "KYD 123,456.78"],
  ["AU", "AUD", 123456.78, "A$123,456.78"],
  ["UK", "GBP", 123456.78, "£123,456.78"],
  ["MY", "MYR", 123456.78, "RM 123,456.78"],
  ["AE", "AED", 123456.78, "AED 123,456.78"],
  ["NL", "EUR", -12.5, "-€ 12,50"],
  ["DE", "EUR", -1250.5, "-1.250,50 €"],
  ["IN", "INR", -1250.5, "-₹1,250.50"],
  ["US", "USD", 0, "$0.00"],
];
for (const [country, code, amount, expected] of MONEY_SAMPLES) {
  const screen = money.formatMoneyForCountry(amount, code, country);
  const run = money.createCurrencyFormatterForCode(code, country)(amount);
  check(`${country} ${amount}: payslip "${screen}" and run "${run}" both read "${expected}"`, screen === expected && run === expected);
}
check("Run totals pass the row's country", /createCurrencyFormatterForCode\(row\.currency, row\.country\)/.test(
  readFileSync(resolve(SRC, "components/payroll/CountryTotalsTable.jsx"), "utf8")) && /createCurrencyFormatterForCode\(row\.currency, row\.country\)/.test(
  readFileSync(resolve(SRC, "components/payroll/RunCurrencyAmount.jsx"), "utf8")));
check("PayslipStub formats with the country's style", /formatMoneyForCountry\(n \|\| 0, currencyCode, payslip\.country/.test(stub));

check("F4: the proration banner states the LOP deduction, not an invented 'scaled down' percentage", /proration-banner/.test(stub) && !/% of full pay/.test(stub) && !/already scaled down/.test(stub));

if (failures.length) { console.error(`payslip-deduction-lines validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("payslip-deduction-lines validation passed");
