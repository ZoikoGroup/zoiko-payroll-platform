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
if (failures.length) { console.error(`employee-import header-collision validation FAILED (${failures.length}):\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log(`employee-import header-collision validation passed (${cf.COUNTRIES.length} countries)`);
