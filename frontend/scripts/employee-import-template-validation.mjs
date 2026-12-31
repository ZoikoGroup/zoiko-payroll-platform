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
const hdr = await import(pathToFileURL(resolve(SRC, `${dir}employeeImportHeaders.js`)).href);
const split = await import(pathToFileURL(resolve(SRC, `${dir}salarySplit.js`)).href);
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

// India guardian (ZP-IN-PSL-001 zone C, 2026-12-31): only India's template has the two columns; both or neither.
const inHeaders = tpl.templateHeadersFor("IN");
check("India template has Guardian name and Relationship", inHeaders.includes("Guardian name (IN)") && inHeaders.includes("Relationship (IN)"));
check("other templates have no guardian columns", !tpl.templateHeadersFor("US").some((h) => h.startsWith("Guardian")) && !tpl.templateHeadersFor("UK").some((h) => h.startsWith("Relationship")));
check("guardian name without relationship is refused", cf.validateComplianceFields("IN", { guardian_name: "Rajesh Mehta" }).some((e) => e.includes("go together")));
check("relationship 'father' is normalized to Father", cf.normalizeComplianceFields("IN", { guardian_name: "R Mehta", guardian_relationship: "father" }).guardian_relationship === "Father");
check("a complete guardian passes", cf.validateComplianceFields("IN", { guardian_name: "Rajesh Mehta", guardian_relationship: "Spouse" }).length === 0);

if (failures.length) { console.error(`employee-import-template validation FAILED (${failures.length}):\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log(`employee-import-template validation passed (${registration.length} countries)`);

// India annual Basic / HRA (2026-12-31): optional India-only columns; a plain "Basic" heading stays a monthly pay column.
check("India template has Annual Basic and Annual HRA", tpl.templateHeadersFor("IN").includes("Annual Basic") && tpl.templateHeadersFor("IN").includes("Annual HRA"));
check("other templates have no Basic / HRA columns", !tpl.templateHeadersFor("US").includes("Annual Basic") && !tpl.templateHeadersFor("UK").includes("Annual HRA"));
check("India sample row carries Basic 50% / HRA 20% of the CTC", tpl.sampleRowFor("IN")["Annual Basic"] === 600000 && tpl.sampleRowFor("IN")["Annual HRA"] === 240000);
{
  const lookup = hdr.buildFieldLookup();
  const target = (h) => lookup[hdr.normalizeHeader(h)];
  check("'Annual Basic (IN)' and 'Basic per Annum' map to basic", target("Annual Basic (IN)") === "basic" && target("Basic per Annum") === "basic");
  check("'Annual HRA' maps to hra", target("Annual HRA") === "hra");
  check("a plain 'Basic' heading is not taken as annual Basic (it is monthly pay)", target("Basic") !== "basic" && hdr.isMonthlyPayHeading("Basic"));
  check("Basic / HRA are India-only fields", hdr.INDIA_ONLY_FIELDS.includes("basic") && hdr.INDIA_ONLY_FIELDS.includes("hra"));
}
check("policy split 50/20 of 9,60,000", JSON.stringify(split.splitFromPolicy(960000, 50, 20)) === JSON.stringify({ basic: 480000, hra: 192000 }));
check("Special Allowance is the rest of the CTC", split.specialAllowance(960000, 480000, 192000) === 288000);
check("Basic + HRA above the CTC is refused", Boolean(split.basicHraErrors(600000, 500000, 200000).hra));
check("Basic 0 is refused; HRA below 0 is refused", Boolean(split.basicHraErrors(600000, 0, 1).basic) && Boolean(split.basicHraErrors(600000, 1, -1).hra));
check("blank Basic / HRA is allowed (policy split)", Object.keys(split.basicHraErrors(600000, "", "")).length === 0);
check("only India has the Basic / HRA fields", split.hasBasicHraSplit("IN") && !split.hasBasicHraSplit("US"));
