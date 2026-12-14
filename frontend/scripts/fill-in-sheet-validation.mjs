// Part 2: the fill-in sheet (build + parse) and its hooks. The sheet has ONLY the missing columns, one row per affected employee, and the
// upload updates only those fields of the employees it names (empty cells never overwrite anything).
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/Payroll_Employees/";
const fi = await import(pathToFileURL(resolve(SRC, `${dir}fillInSheet.js`)).href);
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

const employees = [{ code: "E1", name: "Alice" }, { code: "E2", name: "Bob" }];
const aoa = fi.buildFillInAoa("FR", employees, ["cadre", "short_contract"]);
check("heading row: Employee ID, name, then ONLY the missing columns", aoa[0].length === 4 && aoa[0][0] === "Employee ID" && aoa[0][1] === "Employee name" && aoa[0][2] === "Cadre (FR)" && aoa[0][3] === "Short contract (FR)");
check("one row per affected employee, cells blank", aoa.length === 3 && aoa[1][0] === "E1" && aoa[1][1] === "Alice" && aoa[1][2] === "" && aoa[2][0] === "E2");
check("the sheet name is the marker the import recognises", fi.FILLIN_SHEET_NAME === "Fill-in sheet");
check("help lists what each column accepts", fi.buildFillInHelp("FR", ["cadre"])[0]["Accepted values"].includes("YES"));

const existing = [{ id: 11, employeeCode: "E1", name: "Alice" }, { id: 12, employeeCode: "E2", name: "Bob" }];
const filled = [aoa[0], ["E1", "Alice", "yes", "no"], ["E2", "Bob", "", ""], ["E9", "Ghost", "yes", "yes"], ["E1", "Alice", "maybe", ""]];
const parsed = fi.parseFillInAoa("FR", filled, existing);
check("fields present in the sheet are detected", JSON.stringify(parsed.fields) === JSON.stringify(["cadre", "short_contract"]));
check("values are normalised (yes -> YES, no -> NO) and keyed to the employee id", parsed.rows[0].id === 11 && parsed.rows[0].complianceFields.cadre === "YES" && parsed.rows[0].complianceFields.short_contract === "NO");
check("empty cells are NOT sent (nothing is overwritten)", parsed.rows[1].empty === true && Object.keys(parsed.rows[1].complianceFields).length === 0);
check("an unknown Employee ID is an error row", parsed.rows[2].errors.some((e) => e.includes("E9")) && parsed.rows[2].id === null);
check("an invalid value is an error row, not sent", parsed.rows[3].errors.length > 0 && !("cadre" in parsed.rows[3].complianceFields));
const s = fi.summarizeFillIn(parsed);
check("the summary counts updates, errors and unchanged", s.updates === 1 && s.errors === 2 && s.unchanged === 1);
check("no heading row is a clear error", fi.parseFillInAoa("FR", [["a", "b"]], existing).error.includes("Employee ID"));
check("a column that is not one of the country's fields is ignored", fi.parseFillInAoa("FR", [["Employee ID", "Salary"], ["E1", "5"]], existing).fields.length === 0);

const imp = read(`${dir}EmployeeBulkImportModal.jsx`);
check("the existing import recognises the sheet by name and UPDATES instead of importing", imp.includes("FILLIN_SHEET_NAME") && imp.includes("bulkUpdateEmployees") && imp.includes("FillInSheetPanel"));
check("a fill-in upload never goes through bulk CREATE", /applyFillIn[\s\S]{0,400}bulkUpdateEmployees/.test(imp));
const dlg = read(`${dir}ReadinessBulkEditDialog.jsx`);
check("bulk edit sends only checked employees and only fields with a value", dlg.includes("selected.has(e.employeeId)") && dlg.includes('raw === ""'));
check("suggestions only fill the form; Save is separate", dlg.includes("Not saved until you press Save") && dlg.includes("function useSuggestions"));
// Date of birth is a REAL employee column (FIELD_MAP dateOfBirth), not a compliance fact: it must round-trip and travel at the top level.
const zaAoa = fi.buildFillInAoa("ZA", [{ code: "Z1", name: "Zed" }, { code: "Z2", name: "Zoe" }, { code: "Z3", name: "Zan" }], ["date_of_birth", "tax_number"]);
check("ZA fill-in sheet has a Date of birth column", zaAoa[0][2] === "Date of birth (ZA)" && zaAoa[0][3] === "SARS income-tax number (ZA)");
const zaExisting = [{ id: 1, employeeCode: "Z1", name: "Zed" }, { id: 2, employeeCode: "Z2", name: "Zoe" }, { id: 3, employeeCode: "Z3", name: "Zan" }];
const zaParsed = fi.parseFillInAoa("ZA", [zaAoa[0], ["Z1", "Zed", "1990-01-31", "1234567890"], ["Z2", "Zoe", new Date(Date.UTC(1985, 5, 15)), ""], ["Z3", "Zan", "03/04/1990", ""]], zaExisting);
check("the Date of birth column is recognised on upload (it used to be ignored)", zaParsed.fields.includes("date_of_birth"));
check("a text date and a spreadsheet date cell are both read", zaParsed.rows[0].complianceFields.date_of_birth === "1990-01-31" && zaParsed.rows[1].complianceFields.date_of_birth === "1985-06-15");
check("an ambiguous day/month-first date is refused, never guessed", zaParsed.rows[2].errors.length > 0 && !("date_of_birth" in zaParsed.rows[2].complianceFields));
check("a real column goes at the top level, compliance facts under complianceFields", JSON.stringify(fi.bulkRowFor("ZA", 1, "Zed", { date_of_birth: "1990-01-31", tax_number: "1234567890" })) === JSON.stringify({ id: 1, name: "Zed", dateOfBirth: "1990-01-31", complianceFields: { tax_number: "1234567890" } }));
check("a date-of-birth-only row has NO complianceFields (an empty object would re-validate the employee's compliance set)", !("complianceFields" in fi.bulkRowFor("ZA", 1, "Zed", { date_of_birth: "1990-01-31" })));
check("compliance facts of other countries are unchanged", JSON.stringify(fi.bulkRowFor("AE", 2, "A", { nationality_category: "EXPATRIATE" })) === JSON.stringify({ id: 2, name: "A", complianceFields: { nationality_category: "EXPATRIATE" } }));
check("a calendar-impossible date is refused", fi.validateOneField(fi.specFor("ZA", "date_of_birth"), "1990-02-31").errors.length === 1);
check("the dialog and the sheet upload build their rows with bulkRowFor", dlg.includes("bulkRowFor(country, r.id, r.name, r.complianceFields)") && imp.includes("bulkRowFor(importCountry, r.id, r.name, r.complianceFields)"));
const wrap = read("modules/payroll/PayRollRuns/ReadinessPanelWithTools.jsx");
check("the run review uses the panel with tools", read("modules/payroll/PayRollRuns/RunDetailPage.jsx").includes("<ReadinessPanelWithTools"));
check("download builds a workbook with the fill-in sheet and an Instructions sheet", wrap.includes("FILLIN_SHEET_NAME") && wrap.includes('"Instructions"'));

// A fill-in sheet that would update nobody says WHY (the dialog applies fill-in sheets itself, so it never points elsewhere).
const deAoa = fi.buildFillInAoa("DE", [{ code: "E1", name: "Alice" }], ["steuerklasse"]);
const deBlank = fi.parseFillInAoa("DE", deAoa, existing);
const blankWhy = fi.diagnoseFillIn(deBlank, "DE");
check("all-blank sheet: recognised columns, reason ALL_BLANK, names the column, says fill in + upload again", blankWhy?.code === "ALL_BLANK" && /Steuerklasse/i.test(blankWhy.message) && blankWhy.message.includes("every cell") && blankWhy.message.includes("upload it again"));
const deWrongCountry = fi.parseFillInAoa("FR", [deAoa[0], ["E1", "Alice", "III"]], existing);
const wrongWhy = fi.diagnoseFillIn(deWrongCountry, "FR");
check("columns of another country: reason NO_COLUMNS_RECOGNISED, names the unmatched column and the selected country", wrongWhy?.code === "NO_COLUMNS_RECOGNISED" && wrongWhy.message.includes("Steuerklasse") && wrongWhy.message.includes("(FR)"));
check("the zero-update message never claims another upload button is required", !/instead/i.test(`${blankWhy.message} ${wrongWhy.message}`));
const deFilled = fi.parseFillInAoa("DE", [deAoa[0], ["E1", "Alice", "iii"]], existing);
check("a sheet that updates someone gets no diagnosis", fi.diagnoseFillIn(deFilled, "DE") === null);
check("a sheet with only row problems gets no diagnosis (the row errors are shown)", fi.diagnoseFillIn(fi.parseFillInAoa("DE", [deAoa[0], ["E9", "Ghost", "iii"]], existing), "DE") === null);
const panelSrc = read(`${dir}FillInSheetPanel.jsx`);
check("the panel shows the diagnosis, and the dialog passes it the import country", panelSrc.includes("diagnoseFillIn(parsed, country)") && panelSrc.includes('data-testid="fillin-nothing"') && read(`${dir}EmployeeBulkImportModal.jsx`).includes("country={importCountry}"));

// A whole organization's fill-in sheet (e.g. 449 Germany employees) is sent in batches, so it never runs past the proxy timeout.
const svc = read("service/payrollService.js");
const bulkFn = svc.slice(svc.indexOf("export const bulkUpdateEmployees"), svc.indexOf("return merged;", svc.indexOf("export const bulkUpdateEmployees")));
check("bulk update sends at most BULK_UPDATE_BATCH_SIZE (100) rows per request", /export const BULK_UPDATE_BATCH_SIZE = 100;/.test(svc) && bulkFn.includes("list.slice(i, i + BULK_UPDATE_BATCH_SIZE)"));
check("bulk update merges the batches into one { updated, employees, failed } answer", bulkFn.includes("merged.updated +=") && bulkFn.includes("merged.employees.push") && bulkFn.includes("merged.failed.push"));
check("a later batch failing lists its rows as failed (earlier batches stay saved) instead of throwing", bulkFn.includes("if (i === 0) throw err;") && bulkFn.includes("Not saved:"));

if (failures.length) { console.error(`fill-in-sheet validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("fill-in-sheet validation passed");
