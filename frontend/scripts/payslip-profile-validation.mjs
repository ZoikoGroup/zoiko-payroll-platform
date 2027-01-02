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
check("India earnings: Basic pay, HRA, Special, Dearness and Overtime pay always, in the reference order",
  eq(inEarn.map((r) => r.label), ["Basic pay", "House rent allowance", "Special allowance", "Dearness allowance", "Overtime pay"])
  && inEarn[3].amount === 0 && inEarn[4].amount === 0);
check("a stored Dearness allowance fills its fixed row, other allowances follow",
  eq(inps.earningRows({ ...spec, allowanceItems: [{ key: "proj", label: "Project", amount: 5 }, { key: "da", label: "Dearness Allowance", amount: 7 }] })
    .map((r) => [r.label, r.amount]).slice(3), [["Dearness allowance", 7], ["Overtime pay", 0], ["Project", 5]]));
check("India deductions: PF, PT with its state, TDS, ESI and Other deductions always (zeros included)",
  eq(inDed.map((r) => r.label), ["Provident fund (EPF)", "Professional tax — Karnataka", "Income tax (TDS)", "Employee State Insurance", "Other deductions"])
  && inDed[4].amount === 0);
check("an unexplained part of the total goes in Other deductions, LOP follows",
  eq(inps.deductionRows({ ...spec, attendanceDeduction: 100, unpaidLeaveDays: 1, totalDeductions: 3600, netPay: 26400 }, "Karnataka")
    .map((r) => [r.label, r.amount]).slice(4), [["Other deductions", 300], ["LOP Deduction (1 day)", 100]]));
check("no logo: initials badge letters", inps.initials("Tester-India 2") === "TI" && inps.initials("Zoiko Industries Ltd") === "ZI"
  && inps.initials("2 Brothers Traders") === "BT" && inps.initials("") === "?");
check("pay period text matches the PDF", inps.payPeriodText("2026-11-01", "2026-11-30") === "01–30 Nov 2026"
  && inps.payPeriodText("2026-10-15", "2026-11-14") === "15 Oct–14 Nov 2026"
  && inps.payPeriodText("2026-12-15", "2027-01-14") === "15 Dec 2026–14 Jan 2027");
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
check("guardian label follows the relationship", eq(inps.guardianRow({ guardian_name: "R Mehta", guardian_relationship: "Spouse" }), ["Spouse's name", "R Mehta"])
  && inps.guardianRow({ guardian_name: "R Mehta" }) === null);
check("work location falls back to the organisation's registered state",
  inps.workLocation({}, { jurisdictionCountry: "IN", jurisdictionState: "Karnataka" }) === "Karnataka"
  && inps.workLocation({ workState: "Maharashtra" }, { jurisdictionCountry: "IN", jurisdictionState: "Karnataka" }) === "Maharashtra");
check("employer EPS split is never shown with the PF total",
  eq(inps.employerRows({ employerPf: 3000, employerEps: 2083, employerPfResidual: 917 }).map((r) => r.amount), [917, 2083]));
check("India payslips open the India view", stub.includes("<IndiaPayslipView payslip={payslip}"));

// Shared identity (2027-01-01): every payslip shows the organisation's own logo (or its initials), Zoiko Payroll only as "Powered by".
const brand = await import(pathToFileURL(resolve(SRC, "modules/payroll/PaySlips/payslipBranding.js")).href);
check("shared initials rule", brand.initials("Tester-India 2") === "TI" && brand.initials("") === "?" && inps.initials === brand.initials);
check("organisation logo: its own uploaded image only",
  brand.organisationLogo({ logo_data_uri: "data:image/png;base64,AAA" }) === "data:image/png;base64,AAA"
  && brand.organisationLogo({ logo_data_uri: "data:image/svg+xml;base64,AAA" }) === null && brand.organisationLogo(null) === null);
check("bank account masked to the last four", brand.maskedAccount("1234 5678 9012") === "****9012" && brand.maskedAccount("") === null);
const inView = readFileSync(resolve(SRC, "modules/payroll/PaySlips/IndiaPayslipView.jsx"), "utf-8");
check("India screen uses the shared masthead and footer", inView.includes("<OrgIdentity ") && inView.includes("<PoweredBy "));

// UK payslip (ZP-UK-PSL-001 wireframe, 2027-01-01): its own view, the same rows, masks and refusals as the UK PDF.
const ukps = await import(pathToFileURL(resolve(SRC, "modules/payroll/PaySlips/ukPayslip.js")).href);
const ukSpec = { basicPay: 3000, hra: 0, specialAllowance: 500, allowanceItems: [{ label: "Car allowance", amount: 250 }], overtime: 120,
  additionalCompensation: 0, salary: 3870, tds: 474.2, niEmployee: 165.6, employeePension: 96.75, studyLoanDeduction: 42,
  attendanceDeduction: 0, totalDeductions: 778.55, netPay: 3091.45 };
const gbp = (n) => `£${Number(n).toFixed(2)}`;
const ukAll = ukps.reconcile(ukps.earningRows(ukSpec), ukps.deductionRows(ukSpec), ukSpec, gbp);
check("UK earnings in the PDF's order", eq(ukAll.earnings.map((r) => r.label), ["Fixed monthly salary", "Car allowance", "Variable-time earnings"])
  && ukAll.earnings[0].amount === 3500);
check("UK deductions: PAYE, Class 1 NI, Pension always, then the student loan",
  eq(ukAll.deductions.map((r) => r.label), ["PAYE income tax", "Employee Class 1 NI", "Pension", "Student loan"]) && ukAll.problems.length === 0);
const ukShort = ukps.reconcile(ukps.earningRows(ukSpec), ukps.deductionRows(ukSpec), { ...ukSpec, salary: 3900, totalDeductions: 800, netPay: 3100 }, gbp);
check("UK shortfall named Other pay / Other deductions", ukShort.earnings.at(-1).label === "Other pay" && ukShort.earnings.at(-1).amount === 30
  && ukShort.deductions.at(-1).label === "Other deductions" && Math.abs(ukShort.deductions.at(-1).amount - 21.45) < 1e-9);
check("UK net that does not follow is refused", ukps.reconcile(ukps.earningRows(ukSpec), ukps.deductionRows(ukSpec), { ...ukSpec, netPay: 3000 }, gbp)
  .problems.some((m) => m.includes("but the net pay is £3000.00")));
check("UK NI masked", ukps.maskNino("QQ 12 34 56 C") === "*** ** ** 56 *" && ukps.maskNino("") === "Not provided");
check("UK regime from the tax code", ukps.regime("S1257L") === "SCOTLAND" && ukps.regime("C1257L") === "WALES" && ukps.regime("1257L") === "ENGLAND");
check("UK DRAFT only before approval", !ukps.isApproved("Draft") && !ukps.isApproved("Review") && ukps.isApproved("Approved") && ukps.isApproved("Paid"));
const ukView = readFileSync(resolve(SRC, "modules/payroll/PaySlips/UKPayslipView.jsx"), "utf-8");
check("UK view uses the organisation's logo and Powered by", ukView.includes("<OrgIdentity") && ukView.includes("<PoweredBy")
  && ukView.includes("organisationLogo(org)"));
check("UK payslip opens its own view", stub.includes("<UKPayslipView") && stub.includes('isUk && payslip.status !== "Failed"'));

// US payslip (ZP-US-PSL-001 wireframe, 2027-01-01): its own view, the same rows, disclosures and refusals as the US PDF; never the SSN.
const usps = await import(pathToFileURL(resolve(SRC, "modules/payroll/PaySlips/usPayslip.js")).href);
const usSpec = { basicPay: 6000, hra: 0, specialAllowance: 250, allowanceItems: [{ label: "Remote work stipend", amount: 100 }], overtime: 337.5,
  overtimeCalculation: { hourlyRate: "37.50", lines: [{ hours: "6.00", multiplier: "1.5", amount: "337.50" }] }, additionalCompensation: 0,
  salary: 6687.5, federalIncomeTax: 812.4, socialSecurity: 414.63, medicare: 96.97, stateIncomeTax: 401.25, localTax: 0,
  stateDisabilityInsurance: 80.25, stateProgramDeductions: 0, employeePension: 200, totalDeductions: 2005.5, netPay: 4682, ssn: "123-45-6789" };
const usd = (n) => `$${Number(n).toFixed(2)}`;
const usTax = usps.taxRows(usSpec, { workState: "CA" });
const usAll = usps.reconcile(usps.earningRows(usSpec), usTax, usps.deductionRows(usSpec), usSpec, usd);
check("US earnings with overtime hours and rate", eq(usAll.earnings.map((r) => r.label), ["Regular salary", "Remote work stipend", "Overtime (1.5×)"])
  && usAll.earnings[2].hours === 6 && usAll.earnings[2].rate === 56.25 && usAll.earnings[0].amount === 6250);
check("US taxes named with the work state", eq(usTax.map((r) => r.label),
  ["Federal income tax", "Social Security", "Medicare", "State income tax — CA", "State disability insurance — CA"]) && usAll.problems.length === 0);
check("US deductions", eq(usAll.deductions.map((r) => r.label), ["Retirement plan (employee)"]));
const usShort = usps.reconcile(usps.earningRows(usSpec), usTax, usps.deductionRows(usSpec), { ...usSpec, salary: 6700, totalDeductions: 2010, netPay: 4690 }, usd);
check("US shortfall named Other pay / Other deductions", usShort.earnings.at(-1).label === "Other pay" && usShort.deductions.at(-1).label === "Other deductions");
check("US net that does not follow is refused", usps.reconcile(usps.earningRows(usSpec), usTax, usps.deductionRows(usSpec), { ...usSpec, netPay: 4000 }, usd)
  .problems.some((m) => m.includes("but the net pay is $4000.00")));
check("US old combined withholding shows as federal", usps.taxRows({ tds: 900 }, {})[0].amount === 900);
check("US disclosures follow the data", usps.disclosures(usSpec, { workState: "CA" }).length === 1
  && usps.disclosures({}, { workState: "TX" })[0] === "Texas has no state income tax on wages." && usps.disclosures({}, { workState: "NY" }).length === 0);
const usView = readFileSync(resolve(SRC, "modules/payroll/PaySlips/USPayslipView.jsx"), "utf-8");
check("US view: organisation logo, Powered by, no SSN", usView.includes("<OrgIdentity") && usView.includes("<PoweredBy")
  && !/ssn|SSN/.test(usView.replace(/SSN is never shown/g, "")));
check("US payslip opens its own view", stub.includes("<USPayslipView"));

// Every other payslip screen (2027-01-01): the organisation's logo or initials badge, Zoiko Payroll only as "Powered by".
const mxView = readFileSync(resolve(SRC, "modules/payroll/PaySlips/MexicoRecibo.jsx"), "utf-8");
check("shared payslip screen shows the organisation's logo and Powered by", stub.includes("<OrgIdentity") && stub.includes("<PoweredBy")
  && stub.includes("organisationLogo(org)"));
check("Mexico recibo screen: the employer's identity, no Zoiko wordmark", mxView.includes("<OrgIdentity") && !mxView.includes(">zoiko<")
  && !mxView.includes("ZOIKO PAYROLL / GLOBAL DOCUMENT ENGINE") && mxView.includes("Powered by Zoiko Payroll"));

if (failures.length) { console.error(`payslip-profile validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("payslip-profile validation passed");
