// Japan worker tax profile bulk import: template, parser (bad class, negative dependants, unknown employee, ambiguous dates) and wiring.
// The regression block below needs a zone east of UTC; pin it before any Date is created.
process.env.TZ = "Asia/Kolkata";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/Compliances/";
const jp = await import(pathToFileURL(resolve(SRC, `${dir}jpTaxProfileImport.js`)).href);
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

const employees = [{ id: 1, employeeCode: "JP001", name: "Taro" }, { id: 2, employeeCode: "JP002", name: "Hanako" }];
const tpl = jp.jpTemplateAoa(employees);
// The employee list the template is built from: only Japan employees, whichever country key the API uses, and every one of them.
const list = [{ id: 1, employeeCode: "JP001", name: "Taro", countryCode: "JP" }, { id: 2, employeeCode: "FR001", name: "Luc", countryCode: "FR" },
  { id: 3, employeeCode: "JP002", name: "Hanako", country_code: "JP" }, { id: 4, employeeCode: "JP003", name: "Ken", country: "JP" }];
check("japanEmployees keeps every Japan employee (any country key), nobody else", jp.japanEmployees(list).map((e) => e.employeeCode).join() === "JP001,JP002,JP003"
  && jp.japanEmployees({ items: list }).length === 3 && jp.japanEmployees(null).length === 0);
const filled = jp.jpTemplateAoa(jp.japanEmployees(list));
check("the template pre-fills one row per Japan employee with code and name", filled.length === 4 && filled[1][0] === "JP001" && filled[3][1] === "Ken");
const panelSource = read(`${dir}JPTaxProfileImportPanel.jsx`);
check("the panel reads useLoad as an array (an object destructure left the template empty)", /const \[employees, employeesError, employeesLoading\] = useLoad\(/.test(panelSource) && !/\{ data: employees \}/.test(panelSource));
check("the template download is blocked until the employees have loaded", /employeesLoading \|\| employeesError \|\| !employees\) return/.test(panelSource));
check("template: heading row + one row per Japan employee with ID and name", tpl.length === 3 && tpl[1][0] === "JP001" && tpl[1][1] === "Taro");
check("an untouched template is skipped silently", jp.parseJpTaxProfileAoa(tpl, employees).rows.length === 0 && jp.parseJpTaxProfileAoa(tpl, employees).errors.length === 0);

const good = jp.parseJpTaxProfileAoa([tpl[0], ["JP001", "Taro", "PRIMARY", "RESIDENT", "2", "2026-04-01", "2026-03-20", "13"], ["JP002", "Hanako", "乙", "non-resident", "0", "2026-04-01", "", ""]], employees);
check("valid rows become the API payload", good.errors.length === 0 && good.rows.length === 2
  && good.rows[0].payload.declaration_class === "PRIMARY" && good.rows[0].payload.dependants_count === 2 && good.rows[0].payload.residence_prefecture === "13"
  && good.rows[0].payload.declaration_received_on === "2026-03-20" && good.rows[0].employeeId === 1);
check("乙 means SECONDARY and 'non-resident' reads as NON_RESIDENT", good.rows[1].payload.declaration_class === "SECONDARY" && good.rows[1].payload.residency_status === "NON_RESIDENT");

const e = (row) => jp.parseJpTaxProfileAoa([tpl[0], row], employees).errors.join(" | ");
check("bad class names its row and column", /^Row 2, column Declaration class: "TERTIARY"/.test(e(["JP001", "", "TERTIARY", "RESIDENT", "1", "2026-04-01", "", ""])));
check("丙 (daily column) is refused as unsupported", /丙\) is not supported/.test(e(["JP001", "", "丙", "RESIDENT", "1", "2026-04-01", "", ""])));
check("negative dependants refused", /Row 2, column Dependants: cannot be negative/.test(e(["JP001", "", "PRIMARY", "RESIDENT", "-1", "2026-04-01", "", ""])));
check("non-numeric dependants refused", /column Dependants: "two" must be a whole number/.test(e(["JP001", "", "PRIMARY", "RESIDENT", "two", "2026-04-01", "", ""])));
check("unknown employee refused with the code", /Row 2, column Employee ID: no Japan employee "JP999"/.test(e(["JP999", "", "PRIMARY", "RESIDENT", "1", "2026-04-01", "", ""])));
check("bad residency refused", /column Residency/.test(e(["JP001", "", "PRIMARY", "TOURIST", "1", "2026-04-01", "", ""])));
check("a slash date is refused as ambiguous, nothing guessed", /^Row 2, column Effective from: .*ambiguous/.test(e(["JP001", "", "PRIMARY", "RESIDENT", "1", "04/01/2026", "", ""])));
check("prefecture outside 01-47 refused", /column Residence prefecture/.test(e(["JP001", "", "PRIMARY", "RESIDENT", "1", "2026-04-01", "", "48"])));
check("missing required column named", /Column "Dependants" is missing/.test(jp.parseJpTaxProfileAoa([["Employee ID", "Declaration class", "Residency", "Effective from"], ["JP001", "PRIMARY", "RESIDENT", "2026-04-01"]], employees).errors.join(" ")));
const dup = jp.parseJpTaxProfileAoa([tpl[0], ["JP001", "", "PRIMARY", "RESIDENT", "1", "2026-04-01", "", ""], ["JP001", "", "SECONDARY", "RESIDENT", "1", "2026-04-01", "", ""]], employees);
check("the same employee and date twice is flagged", dup.rows.length === 1 && /row 2/.test(dup.errors[0]));

const tab = read(`${dir}JPComplianceCentreTab.jsx`);
check("the Japan Compliance Centre shows the import panel", tab.includes("<JPTaxProfileImportPanel />"));
const panel = read(`${dir}JPTaxProfileImportPanel.jsx`);
check("the panel previews before saving and saves through the existing create call", panel.includes("jp-tax-profile-preview") && panel.includes("createJpTaxProfile") && panel.includes("as drafts"));

// Regression: a spreadsheet date cell is a Date at LOCAL midnight. East of UTC, toISOString() returns the PREVIOUS day (1 April read as 31 March).
// parseUnambiguousDate (shared) now reads it through the time-zone-safe normalizeDateValue.
const localMidnight = new Date(2026, 3, 1);
check("test setup: in this zone local midnight's UTC day is the previous day (the old off-by-one is reproducible)", localMidnight.toISOString().slice(0, 10) === "2026-03-31");
const dateRow = jp.parseJpTaxProfileAoa([tpl[0], ["JP001", "Taro", "PRIMARY", "RESIDENT", "2", localMidnight, new Date(2026, 2, 20), "13"]], employees);
check("JP: Date cells (Effective from, Declaration received on) at local midnight keep their calendar day", dateRow.errors.length === 0
  && dateRow.rows[0]?.payload.effective_from === "2026-04-01" && dateRow.rows[0]?.payload.declaration_received_on === "2026-03-20");
check("JP: a text date is unchanged and an ambiguous slash date is still refused", jp.parseJpTaxProfileAoa([tpl[0], ["JP001", "Taro", "PRIMARY", "RESIDENT", "2", "2026-04-01", "", "13"]], employees).rows[0]?.payload.effective_from === "2026-04-01"
  && /ambiguous/.test(jp.parseJpTaxProfileAoa([tpl[0], ["JP001", "Taro", "PRIMARY", "RESIDENT", "2", "04/01/2026", "", "13"]], employees).errors.join(" ")));

if (failures.length) { console.error("jp-tax-profile-import validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("jp-tax-profile-import validation passed");
