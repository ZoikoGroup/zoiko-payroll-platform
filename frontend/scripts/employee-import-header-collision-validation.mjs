// Real-browser finding (ZA, 2026-12-11): the ZA template's own "Employment Type" and "Employment type (ZA)" columns both auto-mapped to the ZA
// statutory field, so the importer refused the file until the operator hand-set one column to "Not used". For EVERY country: the headings of the
// downloaded template must each auto-map to a DIFFERENT target, and a generic template heading must keep filling its generic employee field.
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/Payroll_Employees/";
const cf = await import(pathToFileURL(resolve(SRC, `${dir}countryFieldSpecs.js`)).href);
const tpl = await import(pathToFileURL(resolve(SRC, `${dir}employeeImportTemplate.js`)).href);
const hd = await import(pathToFileURL(resolve(SRC, `${dir}employeeImportHeaders.js`)).href);

const fieldLookup = hd.buildFieldLookup();
const failures = [];
for (const country of cf.COUNTRIES) {
  const code = country.code;
  const specs = cf.countrySpecs ? cf.countrySpecs(code) : (cf.COUNTRY_FIELD_SPECS[code] || []);
  const own = hd.complianceLookupFor(code, specs);
  const headers = tpl.templateHeadersFor(code);
  const byTarget = {};
  for (const header of headers) {
    const n = hd.normalizeHeader(header);
    const target = own[n] ? `spec:${own[n].key}` : fieldLookup[n] ? `field:${fieldLookup[n]}` : "";
    if (target) (byTarget[target] = byTarget[target] || []).push(header);
  }
  for (const [target, hs] of Object.entries(byTarget)) {
    if (hs.length > 1) failures.push(`${code}: ${hs.map((h) => `"${h}"`).join(" and ")} both fill ${target}`);
  }
}
// ── Re-importing the Employees export (bug 2026-12-21): every statutory column is "Label (CC)". Imported into ANY country, an
// all-country export must give every column its own target: "IBAN (DE)" / "IBAN (FR)" stay apart, and "Bank account (BR)" /
// "Account number (ZA)" never claim the importing country's Bank Account Number.
const EXPORT_BASE = ["Employee ID", "Employee Name", "Email", "Phone", "Department", "Designation", "Employment Type", "Status",
  "Date of Joining (YYYY-MM-DD)", "Date of Birth (YYYY-MM-DD)", "CTC", "Bank Name", "Bank Account Number", "Account Holder Name", "Bank Branch", "Country",
  "IFSC Code", "PAN Number", "UAN"];
const { readFileSync } = await import("node:fs");
const listPage = readFileSync(resolve(SRC, `${dir}EmployeeListPage.jsx`), "utf8");
for (const h of EXPORT_BASE) if (!listPage.includes(`"${h}":`)) failures.push(`export heading "${h}" not in EmployeeListPage.jsx (keep this list in step)`);
const foreignLookup = {};
for (const spec of cf.COMPLIANCE_SPECS) foreignLookup[hd.normalizeHeader(spec.label)] = spec;
// Date of birth is exported once, as "Date of Birth (YYYY-MM-DD)" - never again as HK / ZA's own statutory column.
const allExport = [...EXPORT_BASE, ...cf.COMPLIANCE_SPECS.filter((sp) => sp.key !== "date_of_birth").map(cf.complianceColumnHeader)];
const targetsFor = (code, headers) => {
  const specs = cf.countrySpecs ? cf.countrySpecs(code) : (cf.COUNTRY_FIELD_SPECS[code] || []);
  const ctx = { importCountry: code, ownLookup: hd.complianceLookupFor(code, specs), fieldLookup, foreignLookup, allSpecs: cf.COMPLIANCE_SPECS };
  return Object.fromEntries(headers.map((h) => [h, hd.resolveHeadingTarget(h, ctx)]));
};
for (const country of cf.COUNTRIES) {
  const mapping = targetsFor(country.code, allExport);
  const filled = [Object.fromEntries(allExport.map((h) => [h, "x"]))];          // every column filled: the strictest case
  for (const d of hd.duplicateTargets(mapping, filled)) failures.push(`export into ${country.code}: ${d.headers.map((h) => `"${h}"`).join(" and ")} both fill ${d.target}`);
}
const inMap = targetsFor("IN", allExport);
const eq = (actual, expected, what) => { if (actual !== expected) failures.push(`${what}: got "${actual}", expected "${expected}"`); };
eq(inMap["Bank Account Number"], "field:bankAccountNumber", "IN: own Bank Account Number");
for (const h of allExport.filter((x) => /\((?!IN\))[A-Z]{2}\)$/.test(x))) {
  if (!inMap[h].startsWith("foreign:")) failures.push(`IN import: other-country column "${h}" -> "${inMap[h]}" (must stay that country's)`);
}
eq(targetsFor("DE", ["IBAN (DE)"])["IBAN (DE)"].startsWith("spec:"), true, "DE import: its own IBAN (DE) is its statutory column");
eq(targetsFor("IN", ["Tax Regime"])["Tax Regime"], "spec:tax_regime", "plain headings (no suffix) still match as before");
// Empty columns never block; a filled duplicate still does.
const dupMap = { "Bank Account Number": "field:bankAccountNumber", "A/C No": "field:bankAccountNumber" };
eq(hd.duplicateTargets(dupMap, [{ "Bank Account Number": "123", "A/C No": "" }]).length, 0, "an empty duplicate column is ignored");
eq(hd.duplicateTargets(dupMap, [{ "Bank Account Number": "123", "A/C No": "456" }]).length, 1, "two filled columns for one field still block");
eq(hd.headingCountry("IBAN (de)", new Set(["DE"])), "DE", "suffix read case-insensitively");
eq(hd.headingCountry("CTC (annual, INR)", new Set(["IN"])), "", "a note in brackets is not a country");
eq(hd.headingCountry("Sort code (GB)", new Set(["UK"])), "UK", "GB reads as UK");
// The export carries statutory columns only for the exported employees' countries.
eq(cf.exportComplianceSpecs(["in"]).every((sp) => sp.country === "IN") && cf.exportComplianceSpecs(["in"]).length > 0, true, "India-only export: India's columns only");
eq(cf.exportComplianceSpecs(["IN", "DE"]).some((sp) => sp.country === "DE"), true, "a German employee brings DE's columns");
eq(listPage.includes("exportComplianceSpecs(uniqueEmployees.map("), true, "the export uses exportComplianceSpecs");
const modal = readFileSync(resolve(SRC, `${dir}EmployeeBulkImportModal.jsx`), "utf8");
eq(modal.includes("resolveHeadingTarget(header") && modal.includes('nextHow[header] = "emptyForeign"') && modal.includes("columnIssues(nextMapping, table.rows)"), true,
  "the import uses the shared matching, sets empty other-country columns to Not used, and checks duplicates on values");

if (failures.length) { console.error(`employee-import header-collision validation FAILED (${failures.length}):\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log(`employee-import header-collision validation passed (${cf.COUNTRIES.length} countries)`);
