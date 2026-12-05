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
const wrap = read("modules/payroll/PayRollRuns/ReadinessPanelWithTools.jsx");
check("the run review uses the panel with tools", read("modules/payroll/PayRollRuns/RunDetailPage.jsx").includes("<ReadinessPanelWithTools"));
check("download builds a workbook with the fill-in sheet and an Instructions sheet", wrap.includes("FILLIN_SHEET_NAME") && wrap.includes('"Instructions"'));

if (failures.length) { console.error(`fill-in-sheet validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("fill-in-sheet validation passed");
