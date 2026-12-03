// QA BUG-9: Employees > Import > "Download template" works for EVERY registration country, Mexico included.
// The import's country selector lists only countries found in COUNTRIES (countryFieldSpecs.js); MX and SA were
// missing, so a Mexico org saw "no active countries" although the API listed Mexico as ACTIVE.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/Payroll_Employees/";
const cf = await import(pathToFileURL(resolve(SRC, `${dir}countryFieldSpecs.js`)).href);
const tpl = await import(pathToFileURL(resolve(SRC, `${dir}employeeImportTemplate.js`)).href);
const XLSX = await import("xlsx");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");

const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

// The registration countries, as the registration page lists them.
const regSource = read("utils/registrationRegions.js");
const regBlock = regSource.split("export const REGISTRATION_COUNTRIES = [")[1].split("];")[0].replace(/\/\/[^\n]*/g, "");
const registration = [...regBlock.matchAll(/"([^"]+)"/g)].map((m) => m[1]);
check("the registration list was read (33 countries)", registration.length === 33);

const byName = new Map(cf.COUNTRIES.map((c) => [c.name, c.code]));
for (const name of registration) {
  const code = byName.get(name);
  check(`${name} is in COUNTRIES (so the import selector can list it)`, Boolean(code));
  if (!code) continue;
  const headers = tpl.templateHeadersFor(code);
  check(`${code}: template has headings`, headers.length > 8 && headers.includes("Employee Name"));
  const ownSpecs = (cf.COUNTRY_FIELD_SPECS[code] || []).map((s) => cf.complianceColumnHeader({ ...s, country: code }));
  check(`${code}: template carries that country's own statutory columns`, ownSpecs.every((h) => headers.includes(h)));
  check(`${code}: a sample row and instructions exist`, Object.keys(tpl.sampleRowFor(code)).length > 8 && tpl.instructionRowsFor(code).length > 8);
  // build the workbook exactly as the modal does, and read it back
  const ws = XLSX.utils.json_to_sheet([tpl.sampleRowFor(code)], { header: headers });
  const help = XLSX.utils.json_to_sheet(tpl.instructionRowsFor(code), { header: ["Column", "Required", "Accepted values", "Also accepted headings"] });
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, `${code} employees`);
  XLSX.utils.book_append_sheet(wb, help, "Instructions");
  const buffer = XLSX.write(wb, { type: "buffer", bookType: "xlsx" });
  const back = XLSX.read(buffer, { type: "buffer" });
  const firstRow = XLSX.utils.sheet_to_json(back.Sheets[`${code} employees`], { header: 1 })[0] || [];
  check(`${code}: the .xlsx round-trips with its headings`, back.SheetNames.length === 2 && headers.every((h) => firstRow.includes(h)));
}

// Mexico specifically: RFC, CURP, NSS, CLABE and an Instructions sheet
const mxHeaders = tpl.templateHeadersFor("MX");
for (const key of ["RFC", "CURP", "NSS", "CLABE"]) check(`MX template has ${key}`, mxHeaders.some((h) => h.startsWith(key) || h.includes(key)));
check("MX instructions name Mexico", tpl.instructionRowsFor("MX")[0].Column.includes("Mexico"));

// The modal: error state, retry, and the shared template module
const modal = read(`${dir}EmployeeBulkImportModal.jsx`);
check("the modal shows a real error state with Retry (not 'no active countries')", modal.includes("Couldn&apos;t load your countries") && modal.includes("entitlement.refresh()"));
check("the modal imports its template pieces from employeeImportTemplate", modal.includes('from "./employeeImportTemplate"'));
check("the entitled-countries failure is logged", read("modules/payroll/EntitledCountriesContext.jsx").includes("console.error"));

if (failures.length) { console.error(`employee-import-template validation FAILED (${failures.length}):\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log(`employee-import-template validation passed (${registration.length} countries)`);
