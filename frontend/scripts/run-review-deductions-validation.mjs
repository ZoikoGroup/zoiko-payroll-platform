// QA BUG-001: the run review screen shows every deduction, for every country.
// For each country the employee import supports (the platform's country list) and for three
// shapes of preview row, Gross - income tax - every shown deduction column = Net, to the cent.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/PayRollRuns/";
const rd = await import(pathToFileURL(resolve(SRC, `${dir}reviewDeductions.js`)).href);
const cfs = await import(pathToFileURL(resolve(SRC, "modules/payroll/Payroll_Employees/countryFieldSpecs.js")).href);

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };
const cents = (v) => Math.round(v * 100) / 100;

// A preview row shaped like preview_payroll_run's result (the API contract), with the amounts given.
const row = (country, id, fields) => {
  const gross = fields.gross;
  const named = (fields.pf || 0) + (fields.esi || 0) + (fields.pt || 0) + (fields.ss || 0) + (fields.medicare || 0)
    + (fields.ni || 0) + (fields.pension || 0) + (fields.loan || 0) + (fields.lop || 0) + (fields.snapshotOnly || 0);
  const tax = fields.tax || 0;
  const e = {
    employeeId: id, country, monthlyGross: gross, monthlyTax: tax, monthlyContributions: cents(named),
    monthlyNet: cents(gross - tax - named), attendanceDeduction: fields.lop || 0,
    monthlyPf: fields.pf || 0, monthlyEsi: fields.esi || 0, monthlyPt: fields.pt || 0,
    monthlySocialSecurity: fields.ss || 0, monthlyMedicare: fields.medicare || 0, monthlyNi: fields.ni || 0,
    monthlyEmployeePension: fields.pension || 0, monthlyStudyLoanDeduction: fields.loan || 0,
  };
  return { id, country, monthlyGross: e.monthlyGross, monthlyTax: e.monthlyTax, monthlyContributions: e.monthlyContributions,
    monthlyNet: e.monthlyNet, blocked: false, raw: e };
};

const shapes = {
  "named generic fields": (c) => [row(c, 1, { gross: 20000, tax: 3125, ss: 678, pt: 33 }), row(c, 2, { gross: 8000, tax: 125, ss: 400, pt: 33 })],
  "snapshot-only deductions (no named field)": (c) => [row(c, 1, { gross: 5000, tax: 400, snapshotOnly: 612.35 })],
  "mixed with LOP and a loan": (c) => [row(c, 1, { gross: 4000, tax: 300, pf: 120, pension: 80, loan: 55.5, lop: 133.33, snapshotOnly: 20.1 }), row(c, 2, { gross: 4500, tax: 0 })],
};

let countries = 0;
for (const c of cfs.COUNTRIES) {
  countries += 1;
  for (const [shape, make] of Object.entries(shapes)) {
    const rows = rd.withDeductionColumns(make(c.code), c.code, () => []);
    const bad = rows.filter((r) => rd.reviewRowDifference(r) !== 0);
    check(`${c.code} / ${shape}: Gross - tax - shown deductions = Net`, bad.length === 0);
    check(`${c.code} / ${shape}: every column has a label`, rows[0].contribComponents.every((col) => col.label));
  }
}
check("the country list was read", countries >= 30);

// Trinidad and Tobago (the QA report): Anil Ramsaran 20,000 -> PAYE 3,125, NIS 678, Health Surcharge 33, net 16,164
const tt = rd.withDeductionColumns([row("TT", 651, { gross: 20000, tax: 3125, ss: 678, pt: 33 })], "TT", () => []);
const labels = tt[0].contribComponents.map((c) => c.label);
check("TT shows NIS", labels.includes("NIS"));
check("TT shows Health Surcharge", labels.includes("Health Surcharge"));
check("TT: 20,000 - 3,125 - 678 - 33 = 16,164", rd.reviewRowDifference(tt[0]) === 0 && tt[0].monthlyNet === 16164);
check("TT: no 'Other deductions' needed when every amount is named", !labels.includes("Other deductions"));

// Belgium (Bug 12): the residual is the employee ONSS after the social work bonus — named, not "Other deductions".
// Emma: gross 3,000 -> withholding 429.40, employee ONSS 281.56, net 2,289.04.
const be = rd.withDeductionColumns([row("BE", 1, { gross: 3000, tax: 429.4, snapshotOnly: 281.56 })], "BE", () => []);
const beLabels = be[0].contribComponents.map((c) => c.label);
check("BE names the ONSS column", beLabels.includes("Employee ONSS (after work bonus)") && !beLabels.includes("Other deductions"));
check("BE: 3,000 - 429.40 - 281.56 = 2,289.04", rd.reviewRowDifference(be[0]) === 0 && be[0].monthlyNet === 2289.04);

// Japan (Bug 13): every named deduction line the API sends is its own column, no "Other deductions".
// Daiki Mori: gross 753,333 -> withholding 55,020; health 36,375, pension 59,475, child support 862, EI 3,767; net 597,834.
const jpRow = row("JP", 8, { gross: 753333, tax: 55020, snapshotOnly: 100479 });
jpRow.raw.deductionLines = [
  { code: "snapshot_jp_health_employee", label: "Health Insurance", amount: 36375 },
  { code: "snapshot_jp_epi_employee", label: "Employees' Pension Insurance", amount: 59475 },
  { code: "snapshot_jp_child_support_employee", label: "Child-Support Contribution", amount: 862 },
  { code: "snapshot_jp_ei_employee", label: "Employment Insurance", amount: 3767 },
];
const jp = rd.withDeductionColumns([jpRow], "JP", () => []);
const jpLabels = jp[0].contribComponents.map((c) => c.label);
check("JP shows each named deduction", ["Health Insurance", "Employees' Pension Insurance", "Child-Support Contribution",
  "Employment Insurance"].every((l) => jpLabels.includes(l)));
check("JP: no 'Other deductions' when the lines add up", !jpLabels.includes("Other deductions"));
check("JP: 753,333 - 55,020 - 100,479 = 597,834", rd.reviewRowDifference(jp[0]) === 0 && jp[0].monthlyNet === 597834);

// France (Bug 19): each employee contribution is its own column with the payslip's name, no "Other deductions".
// Hugo Petit: gross 4 833,33 -> PAS 472,05; contributions 1 004,20 (10 lines); net 3 357,08.
const frLines = [["vieillesse_capped", "Old-Age Capped", 276.35], ["vieillesse_uncapped", "Old-Age Uncapped", 19.33],
  ["agirc_t1", "Agirc-Arrco T1", 126.16], ["agirc_t2", "Agirc-Arrco T2", 71.57], ["ceg_t1", "CEG T1", 34.44], ["ceg_t2", "CEG T2", 8.95],
  ["cet", "CET", 6.77], ["csg_deductible", "CSG Deductible", 322.92], ["csg_nondeductible", "CSG Non-Deductible", 113.97], ["crds", "CRDS", 23.74]];
const frRow = row("FR", 9, { gross: 4833.33, tax: 472.05, snapshotOnly: 1004.20 });
frRow.raw.deductionLines = frLines.map(([f, label, amount]) => ({ code: `snapshot_fr_${f}`, label, amount }));
const fr = rd.withDeductionColumns([frRow], "FR", () => []);
const frLabels = fr[0].contribComponents.map((c) => c.label);
check("FR shows each contribution with the payslip's name", frLines.every(([, l]) => frLabels.includes(l)));
check("FR: no 'Other deductions' when the lines add up", !frLabels.includes("Other deductions"));
check("FR: 4 833,33 - 472,05 - 1 004,20 = 3 357,08", rd.reviewRowDifference(fr[0]) === 0 && fr[0].monthlyNet === 3357.08);

// Germany (Bug 21): the four branches replace "Pension" / "Social Insurance", with the payslip's names; nothing counted twice.
// Florian Schmidt: gross 5 500,00 -> Lohnsteuer 890,08; RV 511,50, KV 481,25, AV 71,50, PV 132,00; net 3 413,67.
// payrollService.js imports the API client, so its DE list is read from the source (the same two entries).
const payrollServiceSrc = readFileSync(resolve(SRC, "service/payrollService.js"), "utf-8");
const deExplicit = [{ id: "pension", label: "Pension insurance (RV)", previewField: "monthlyPf", payslipField: "pf" },
  { id: "social", label: "Social Insurance (Health / Unemployment / Care)", previewField: "monthlyEsi", payslipField: "esi" }];
check("DE explicit columns in payrollService.js use the payslip's names", deExplicit.every((c) =>
  payrollServiceSrc.includes(`{ id: "${c.id}", label: "${c.label}", previewField: "${c.previewField}", payslipField: "${c.payslipField}" }`)));
const deRow = (id, withLines) => {
  const r = row("DE", id, { gross: 5500, tax: 890.08, snapshotOnly: 1196.25 });
  r.raw.monthlyPf = 511.5; r.raw.monthlyEsi = 684.75;
  if (withLines) r.raw.deductionLines = [["snapshot_de_rv", "Pension insurance (RV)", 511.5], ["snapshot_de_gkv", "Health insurance (KV)", 481.25],
    ["snapshot_de_alv", "Unemployment insurance (AV)", 71.5], ["snapshot_de_pv", "Long-term care insurance (PV)", 132]]
    .map(([code, label, amount]) => ({ code, label, amount, covers: ["monthlyPf", "monthlyEsi"] }));
  return r;
};
const de = rd.withDeductionColumns([deRow(10, true)], "DE", () => deExplicit);
const deLabels = de[0].contribComponents.map((c) => c.label);
check("DE shows the four branches with the payslip's names", ["Pension insurance (RV)", "Health insurance (KV)",
  "Unemployment insurance (AV)", "Long-term care insurance (PV)"].every((l) => deLabels.includes(l)));
check("DE: no combined Social Insurance / Other deductions column", !deLabels.some((l) => /Social Insurance|Other deductions/.test(l)));
check("DE: 5 500,00 - 890,08 - 1 196,25 = 3 413,67", rd.reviewRowDifference(de[0]) === 0 && de[0].monthlyNet === 3413.67);
const deOld = rd.withDeductionColumns([deRow(11, false)], "DE", () => deExplicit)[0];
check("DE without the breakdown: the same combined names as the payslip",
  deOld.contribComponents.map((c) => c.label).join("|") === "Pension insurance (RV)|Social Insurance (Health / Unemployment / Care)"
  && rd.reviewRowDifference(deOld) === 0);

// A country's explicit list is kept as is
const inRows = rd.withDeductionColumns([row("IN", 1, { gross: 50000, tax: 2000, pf: 1800, esi: 0, pt: 200 })], "IN",
  () => [{ id: "pf", label: "PF", previewField: "monthlyPf" }, { id: "esi", label: "ESI", previewField: "monthlyEsi" }, { id: "pt", label: "PT", previewField: "monthlyPt" }]);
check("explicit list kept (IN: PF, ESI, PT)", JSON.stringify(inRows[0].contribComponents.map((c) => c.label)) === JSON.stringify(["PF", "ESI", "PT"]));
check("explicit list still reconciles", rd.reviewRowDifference(inRows[0]) === 0);

// Blocked / not-calculated rows get no figures
const blocked = rd.withDeductionColumns([{ id: 9, country: "FR", blocked: true, monthlyGross: null }], "FR", () => []);
check("blocked row has no deduction values", blocked[0].contribComponents.every((c) => c.value === null));

// The screen is wired to the module
const detail = readFileSync(resolve(SRC, `${dir}RunDetailPage.jsx`), "utf-8");
check("RunDetailPage uses withDeductionColumns", detail.includes("withDeductionColumns(enrichedRows"));

// 2026-12-22: Total deductions beside the breakdown, Extra / Benefits only when used, parts on hover, toggle names its columns.
for (const c of cfs.COUNTRIES) {
  const rows = rd.withDeductionColumns(shapes["mixed with LOP and a loan"](c.code), c.code, () => []);
  for (const r of rows) {
    const total = rd.rowTotalDeductions(r);
    const parts = rd.deductionParts(r, "Income tax", true).reduce((sum, x) => sum + x.value, 0);
    check(`${c.code}: total deductions = Gross + Extra - Net`, total === cents(r.monthlyGross + rd.rowExtra(r) - r.monthlyNet));
    check(`${c.code}: hover parts add up to the total`, cents(parts) === total);
  }
}
const za = rd.withDeductionColumns([row("ZA", 1, { gross: 32500, tax: 5211.87, ss: 325 })], "ZA", () => []);
check("ZA hover parts name UIF/contribution and income tax",
  rd.deductionParts(za[0], "PAYE").map((x) => x.label).includes("PAYE") && rd.deductionParts(za[0], "PAYE").length === 2);
check("overtime: extra comes from monthlyExtra", rd.rowExtra({ monthlyExtra: 1250, bonus: 99 }) === 1250);
check("no extra pay: 0", rd.rowExtra({}) === 0);
check("blocked row: no total", rd.rowTotalDeductions({ blocked: true, monthlyGross: 1, monthlyNet: 1 }) === null);
check("toggle names its columns", rd.breakdownToggleLabel(["UIF", "PAYE"], false) === "Show breakdown (UIF, PAYE)");
check("toggle caps long lists", rd.breakdownToggleLabel(["A", "B", "C", "D", "E", "F"], false) === "Show breakdown (A, B, C, D, +2 more)");
check("toggle when showing", rd.breakdownToggleLabel(["UIF"], true) === "Hide breakdown");
const table = readFileSync(resolve(SRC, `${dir}RunsTable.jsx`), "utf-8");
check("Total Deductions header no longer swapped for Extra / Benefits", !table.includes('showBreakdown ? "Extra / Benefits" : "Total Deductions"'));
check("Extra / Benefits column only when a row has extra pay", table.includes("showExtra &&"));
check("Bug 48: unpaid overtime note shown on the row", table.includes('data-testid="overtime-note"') && table.includes("emp.overtimeNote"));
check("Bug 48: Extra / Benefits also shown beside an unpaid-overtime note", table.includes("rowExtra(emp) > 0 || emp.overtimeNote"));
check("Bug 48: preview overtimeNote reaches the row", detail.includes("overtimeNote: e.overtimeNote"));
check("toggle is in each country header", table.includes('data-testid="toggle-breakdown"') && table.indexOf('data-testid="toggle-breakdown"') > table.indexOf("employeesByCountry.entries()"));

if (failures.length) {
  console.error(`run-review-deductions validation FAILED (${failures.length}):\n- ${failures.join("\n- ")}`);
  process.exit(1);
}
console.log(`run-review-deductions validation passed (${countries} countries x ${Object.keys(shapes).length} shapes)`);
