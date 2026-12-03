// QA BUG 5: the Australian run review shows STSL and child support as their own columns and an expandable, plain-English breakdown.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const bd = await import(pathToFileURL(resolve(SRC, "modules/payroll/PayRollRuns/auBreakdown.js")).href);
const dd = await import(pathToFileURL(resolve(SRC, "modules/payroll/PayRollRuns/reviewDeductions.js")).href);

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };
const money = (v) => `A$${Number(v).toFixed(2)}`;

const row = {
  monthlyGross: 10000, monthlyTax: 2000, monthlyMedicare: 100, monthlyStudyLoanDeduction: 250, monthlyAuStatutoryDeductions: 300,
  monthlyContributions: 650, monthlyNet: 7350,
  auDeductionBreakdown: [
    { code: "payg", label: "PAYG Withholding", amount: 2000, status: "APPLICABLE", basis: "Scale 2" },
    { code: "medicare_levy", label: "Medicare Levy", amount: null, status: "INCLUDED", basis: "inside PAYG" },
    { code: "medicare_levy_surcharge", label: "Medicare Levy Surcharge", amount: 100, status: "APPLICABLE", basis: "" },
    { code: "stsl", label: "Study and Training Support Loan (STSL)", amount: 0, status: "NOT_DECLARED", basis: "No loan declared." },
    { code: "statutory", label: "Child Support / Garnishee Orders", amount: 300, status: "APPLICABLE", basis: "" },
  ],
};
const lines = bd.auBreakdownLines({ raw: row }, money);
check("five lines", lines.length === 5);
check("applied amount is formatted", lines[0].value === "A$2000.00");
check("included levy shows words, not an amount", lines[1].value === "Included in PAYG");
check("not-declared STSL says so", lines[3].value === "A$0.00 (Not declared)");
check("no internal code reaches the text", !/APPLICABLE|NOT_DECLARED|INCLUDED|SCALE_|STSL_/.test(JSON.stringify(lines.map((l) => [l.label, l.value]))));
check("other countries have no breakdown", bd.auBreakdownLines({ raw: { monthlyGross: 1 } }, money).length === 0);

// the AU columns are explicit: STSL and child support are named, and nothing is left for "Other deductions".
// (payrollService.js pulls in the API client, which Node cannot load, so the AU list is read from its source.)
const auBlock = read("service/payrollService.js").match(/AU: \[([\s\S]*?)\n {2}\],/)?.[1] || "";
const explicit = [...auBlock.matchAll(/\{ id: "([^"]+)", label: "([^"]+)", previewField: "([^"]+)"/g)]
  .map((m) => ({ id: m[1], label: m[2], previewField: m[3] }));
check("AU list has MLS, STSL and child support", ["medicare-levy", "stsl", "au-statutory"].every((id) => explicit.some((c) => c.id === id)));
const cols = dd.deductionColumnsFor("AU", [{ raw: row, monthlyGross: 10000 }], explicit);
check("columns resolve to the three AU deductions", cols.length === 3);
check("no residual 'Other deductions' when every deduction is named", !cols.some((c) => c.id === dd.OTHER_DEDUCTIONS_ID));
check("gross - PAYG - columns = net", row.monthlyGross - row.monthlyTax - cols.reduce((s, c) => s + c.value({ raw: row }), 0) === row.monthlyNet);
check("table renders the breakdown", read("modules/payroll/PayRollRuns/RunsTable.jsx").includes("au-breakdown"));

if (failures.length) { console.error("au-deduction-breakdown validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("au-deduction-breakdown validation passed");
