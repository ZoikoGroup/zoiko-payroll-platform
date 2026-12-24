// Employee bulk import — flexible column headings (employeeImportHeaders.js).
// Runs the real matching code against real-world HR-sheet headings.
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const DIR = "modules/payroll/Payroll_Employees/";
const h = await import(pathToFileURL(resolve(SRC, `${DIR}employeeImportHeaders.js`)).href);
const v = await import(pathToFileURL(resolve(SRC, `${DIR}employeeImportValues.js`)).href);
const mapping = readFileSync(resolve(SRC, `${DIR}ImportColumnMapping.jsx`), "utf-8");
// The template builder moved out of the modal into employeeImportTemplate.js (QA BUG-9, so it can be tested for every
// country); these text checks look at both files.
const modal = readFileSync(resolve(SRC, `${DIR}EmployeeBulkImportModal.jsx`), "utf-8")
  + "\n" + readFileSync(resolve(SRC, `${DIR}employeeImportTemplate.js`), "utf-8");
const f = await import(pathToFileURL(resolve(SRC, `${DIR}employeeImportFile.js`)).href);
const XLSX = await import("xlsx");

let passed = 0;
const failures = [];
function check(name, ok) {
  if (ok) passed += 1;
  else failures.push(name);
}

// ── cleaning ────────────────────────────────────────────────────────────
const same = (a, b) => h.normalizeHeader(a) === h.normalizeHeader(b);
check("case, spaces and brackets don't matter", same("  EMPLOYEE   name ", "Employee Name") && same("CTC (annual, INR)", "ctc"));
check("dots, dashes, underscores, asterisks don't matter",
  same("Date_of_Joining", "Date of Joining") && same("D.O.J.", "DOJ") && same("E-mail", "E mail") && same("Name*", "Name"));
check("No / Number / Num / # are the same word", same("PAN No.", "PAN Number") && same("PAN #", "PAN Num") && same("Emp #", "Emp No"));
check("A/C is read as 'ac'", h.normalizeHeader("Bank A/C No") === "bank ac no");
check("'of' / 'the' are ignored", same("Name of the Employee", "Name Employee"));

// ── matching real-world headings ────────────────────────────────────────
const lookup = h.buildFieldLookup();
const field = (heading) => lookup[h.normalizeHeader(heading)];
const expect = {
  name: ["Employee Name", "Emp Name", "EMP_NAME", "Full Name", "Name of Employee", "Name*", "Staff Name",
    "Employee's Name", "Emp Full Name", "Associate Name", "Worker Name", "Member Name", "Resource Name", "Person Name", "Team Member", "Staff"],
  email: ["Email", "E-mail", "Email ID", "Email-ID", "EMAIL ADDRESS", "Official Email", "Mail Id",
    "Emp Email", "Employee Email", "Employee Email ID", "Company Email", "Corporate Email", "Business Email", "Official Mail", "Official Mail ID", "Work Mail", "E-mail ID"],
  phone: ["Mobile No.", "Mobile Number", "Contact No", "Phone Number", "Cell",
    "Mobile Phone", "Mob", "Mob No", "Telephone", "Tel", "Tel No", "Cell No", "Cellphone", "WhatsApp No", "Contact Mobile", "Personal Mobile"],
  department: ["Dept", "Dept.", "Department", "Division",
    "Dept Name", "Department Name", "Division Name", "Team Name", "Function Name", "Business Unit", "BU", "Vertical", "Practice"],
  designation: ["Designation", "Job Title", "Role", "Position",
    "Job Designation", "Designation Name", "Current Designation", "Job Position", "Post", "Role Title", "Occupation"],
  employmentType: ["Employment Type", "Emp Type", "Type of Employment",
    "Employment Category", "Employee Category", "Nature of Employment", "Employment Nature", "Worker Type", "Staff Type", "Job Type", "Hire Type", "Employment Basis"],
  status: ["Status", "Employee Status",
    "Current Status", "Active Status", "Working Status", "Employee Active Status", "Active/Inactive"],
  dateOfJoining: ["Date of Joining (YYYY-MM-DD)", "Date_of_Joining", "D.O.J.", "DOJ", "Joining Date", "Start Date", "Hire Date",
    "Joining", "Date of Join", "Join Date", "Joined Date", "Joining Dt", "Date of Hire", "Hiring Date", "Hired On", "Employment Start Date", "Commencement Date", "Date of Appointment", "Appointment Date", "Service Start Date", "Onboarding Date"],
  ctc: ["CTC", "CTC (annual, INR)", "Annual CTC", "CTC P.A.", "Cost to Company", "Annual Package",
    "CTC Annual", "Yearly CTC", "CTC Yearly", "Total CTC", "Gross CTC", "CTC in INR", "Annual Gross Salary", "Gross Annual Salary", "Annual Gross", "Yearly Salary", "Salary per Annum", "Salary PA", "Annual Compensation", "Total Annual Compensation", "Annual Remuneration", "Package PA"],
  bankName: ["Bank Name", "Bank", "Name of Bank",
    "Salary Bank", "Beneficiary Bank", "Bank Name Salary Account"],
  bankAccountNumber: ["Bank Account Number", "Account No.", "A/C No", "Bank A/C No.", "Acct No",
    "Bank Acc No", "Acc No", "Ac No", "Salary Account No", "Salary A/C No", "SB Account No", "Savings Account No", "Beneficiary Account No"],
  countryCode: ["Country Name", "Work Country", "Country of Employment", "Payroll Country"],
  ifscCode: ["IFSC", "IFSC Code", "Bank IFSC",
    "IFS Code", "Bank IFSC Code", "Branch IFSC"],
  panNumber: ["PAN", "PAN No.", "PAN Number", "PAN Card No",
    "PAN ID", "Employee PAN", "Income Tax PAN", "PAN of Employee"],
  uan: ["UAN", "UAN No.", "PF UAN",
    "EPF UAN", "PF UAN No", "UAN ID", "Universal Account No"],
  employeeCode: ["Staff ID", "Staff No", "Associate ID", "Personnel No", "Payroll ID", "Payroll No", "Employee Reference", "Emp Ref"],
};
for (const [f, headings] of Object.entries(expect)) {
  const wrong = headings.filter((x) => field(x) !== f);
  check(`${f}: ${wrong.length ? `not matched: ${wrong.join(" | ")}` : "all headings matched"}`, wrong.length === 0);
}
const neverAccepted = ["Number", "Code", "Account", "Salary", "Gross Salary", "Amount", "Date",
  "Monthly CTC", "Monthly Gross", "CTC in Lakhs", "LPA", "Fixed CTC", "PF No", "PF Account No",
  "Personal Email", "Emergency Contact", "Father Name", "Branch", "Type", "Is Active"];
check("vague / risky headings are NOT guessed", neverAccepted.every((x) => field(x) === undefined));
check("monthly-looking 'Salary' never becomes annual CTC", field("Salary") !== "ctc" && field("Gross Salary") !== "ctc"
  && field("Monthly CTC") !== "ctc" && field("Monthly Gross") !== "ctc" && field("CTC in Lakhs") !== "ctc"
  && field("LPA") !== "ctc" && field("Fixed CTC") !== "ctc");
check("no heading claims two fields (would break the import page)", (() => {
  try { h.buildFieldLookup(); return true; } catch { return false; }
})());
check("a conflicting alias is caught", (() => {
  try { h.buildFieldLookup({ a: ["Name"], b: ["NAME"] }); return false; } catch { return true; }
})());

// The import page merges its template headings (COLUMN_MAP) with these
// aliases when it loads - the merge must never throw.
const columnMap = Object.fromEntries([...modal.slice(modal.indexOf("const COLUMN_MAP = {"), modal.indexOf("};", modal.indexOf("const COLUMN_MAP = {")))
  .matchAll(/"([^"]+)":\s*"([^"]+)"/g)].map((m) => [m[1], m[2]]));
check("template headings were read", Object.keys(columnMap).length >= 15 && columnMap["Employee Name"] === "name");
check("template headings + aliases merge without conflict (page loads)", (() => {
  try {
    const merged = h.buildFieldLookup(Object.fromEntries(Object.values(columnMap).map((f) => [f, [
      ...Object.entries(columnMap).filter(([, x]) => x === f).map(([k]) => k), ...h.acceptedHeadings(f)]])));
    return Object.entries(columnMap).every(([heading, f]) => merged[h.normalizeHeader(heading)] === f);
  } catch { return false; }
})());

// ── statutory columns: matched within the imported country ──────────────
const de = h.complianceLookupFor("DE", [{ key: "iban", label: "IBAN" }, { key: "steuer_id", label: "Steuer-ID" }]);
check("Germany: IBAN and Steuer-ID resolve to Germany's own columns",
  de[h.normalizeHeader("IBAN (DE)")]?.key === "iban" && de[h.normalizeHeader("Tax ID")]?.key === "steuer_id");
const inn = h.complianceLookupFor("IN", [{ key: "esi_number", label: "ESI number" }, { key: "tax_regime", label: "Tax regime" }]);
check("India: ESI and regime aliases", ["ESI No.", "ESIC No", "ESI IP No", "ESI number (IN)",
  "ESIC IP Number", "ESIC Insurance No", "ESI Insurance No", "Employee ESI No"]
  .every((x) => inn[h.normalizeHeader(x)]?.key === "esi_number")
  && ["Regime", "Tax Regime Opted", "Regime Opted", "Opted Regime", "Tax Option", "Old/New Regime", "New/Old Regime", "IT Regime Opted"]
    .every((x) => inn[h.normalizeHeader(x)]?.key === "tax_regime"));

// ── the import page uses it ─────────────────────────────────────────────
check("import page uses the shared matcher", modal.includes('from "./employeeImportHeaders"')
  && modal.includes("buildFieldLookup(") && !modal.includes("const HEADER_ALIASES = {"));
{
  const n = h.normalizeHeader;
  const ctx = { importCountry: "XX", ownLookup: { [n("Shared")]: { key: "own_key" } }, fieldLookup: { [n("Shared")]: "name", [n("Email")]: "email" },
    foreignLookup: { [n("Shared")]: { country: "YY", key: "k" }, [n("Email")]: { country: "YY", key: "k2" } }, allSpecs: [] };
  check("own country's statutory columns are matched first", modal.includes("complianceLookupFor(importCountry, countrySpecs(importCountry))")
    && modal.includes("resolveHeadingTarget(header, {") && h.resolveHeadingTarget("Shared", ctx) === "spec:own_key"
    && h.resolveHeadingTarget("Email", ctx) === "field:email");
}
check("Instructions sheet lists the accepted headings", modal.includes('"Also accepted headings"')
  && modal.includes('header: ["Column", "Required", "Accepted values", "Also accepted headings"]'));

// ── Phase 3: typo suggestions (shown, never applied) ─────────────────────
check("typo suggestions", h.suggestField("Desgination")?.field === "designation" && h.suggestField("Departmnet")?.field === "department"
  && h.suggestField("Date of Joinig")?.field === "dateOfJoining");
check("no suggestion for unrelated or tiny headings", h.suggestField("Blood Group") === null && h.suggestField("Age") === null
  && h.suggestField("Employee Name") === null);

// ── Phase 6: values ─────────────────────────────────────────────────────
const d = v.normalizeDateValue;
check("dates: ISO and day-first (India / UK)", d("2026-01-15", "IN") === "2026-01-15" && d("15/01/2026", "IN") === "2026-01-15"
  && d("15-01-2026", "UK") === "2026-01-15" && d("15.01.26", "IN") === "2026-01-15");
check("dates: ambiguous 05/01/2026 follows the country (IN day-first, US month-first)",
  d("05/01/2026", "IN") === "2026-01-05" && d("05/01/2026", "US") === "2026-05-01");
check("dates: unambiguous order is detected either way", d("01/15/2026", "IN") === "2026-01-15" && d("15/01/2026", "US") === "2026-01-15");
check("dates: month names", d("15-Jan-2026", "IN") === "2026-01-15" && d("15 January 2026", "IN") === "2026-01-15"
  && d("Jan 15, 2026", "US") === "2026-01-15");
check("dates: spreadsheet date cells keep their day in any time zone",
  d(new Date(Date.UTC(2026, 0, 15)), "IN") === "2026-01-15" && d(new Date(2026, 0, 15), "IN") === "2026-01-15");
check("dates: impossible or unreadable dates are left as typed", d("31/02/2026", "IN") === "31/02/2026" && d("soon", "IN") === "soon");
const a = v.parseAmount;
check("amounts: Indian and international formats", a("12,00,000") === 1200000 && a("₹12,00,000/-") === 1200000
  && a("INR 1200000") === 1200000 && a("Rs. 12,00,000") === 1200000 && a("$85,000.00") === 85000 && a(1200000) === 1200000);
check("amounts: lakh / crore / k / LPA / per annum", a("12 lakh") === 1200000 && a("12.5 L") === 1250000 && a("1.2 Cr") === 12000000
  && a("85k") === 85000 && a("12 LPA") === 1200000 && a("12,00,000 p.a.") === 1200000 && a("1200000 per annum") === 1200000);
check("amounts: unreadable text is left as typed (and fails the CTC check)", a("twelve lakh") === "twelve lakh" && a("12 apples") === "12 apples");
check("employment type synonyms", v.normalizeEmploymentType("FT") === "Full-time" && v.normalizeEmploymentType("Permanent") === "Full-time"
  && v.normalizeEmploymentType("part time") === "Part-time" && v.normalizeEmploymentType("Contractual") === "Contract"
  && v.normalizeEmploymentType("Trainee") === "Intern" && v.normalizeEmploymentType("Freelance") === "Freelance");
check("status synonyms", v.normalizeStatus("Working") === "Active" && v.normalizeStatus("on leave") === "On Leave"
  && v.normalizeStatus("Resigned") === "Inactive" && v.normalizeStatus("") === "");

// ── Phase 3: the import page's column step ─────────────────────────────
check("column step is shown when something needs attention", modal.includes("<ImportColumnMapping")
  && modal.includes('setStep("columns")') && modal.includes("issues.missingRequired.length || issues.duplicates.length || unanswered"));
check("every heading is listed, none dropped silently", modal.includes("for (const header of headers)")
  && mapping.includes("Not used") && mapping.includes("not recognised"));
check("required columns and duplicates block the preview", mapping.includes("disabled={blocked}")
  && mapping.includes("issues.missingRequired.length > 0 || issues.duplicates.length > 0"));
check("typo suggestions need a click", mapping.includes("Did you mean") && mapping.includes("onChange(c.header, c.suggestion.value)"));
check("choices remembered in this browser, safely", modal.includes("zp.employeeImport.columns.")
  && /try \{ return JSON\.parse\(window\.localStorage/.test(modal) && /catch \{ \/\* storage off \*\/ \}/.test(modal));
check("an Employee ID skips a row only for an existing employee",
  modal.includes("existingCodes.has(row.employeeCode.toUpperCase())") && modal.includes("row._existingId = row.employeeCode"));
check("display-only markers never reach the server; the Employee ID does",
  modal.includes("const { _existingId, foreignColumns, _excelDamaged, ...rest } = r.row;") && !modal.includes("unmatchedId"));

// ── B2: Employee ID + account holder name + bank branch ─────────────────
check("Employee ID headings", ["Employee ID", "Emp ID", "Emp Code", "Employee Code", "ID", "Emp #"]
  .every((x) => field(x) === "employeeCode"));
check("account holder headings", ["Account Holder Name", "A/C Holder Name", "A/C Holder", "Acc. Holder Name",
  "Name as per Bank", "Beneficiary Name", "Payee Name", "Bank Account Name"].every((x) => field(x) === "accountHolderName"));
check("bank branch headings", ["Bank Branch", "Branch Name", "Bank Branch Name", "Branch City", "Branch Location"]
  .every((x) => field(x) === "bankBranch"));
check("'Branch' alone (often the company office) is not taken as the bank branch", field("Branch") === undefined);
check("template: Employee ID is the first column, holder + branch follow the account number",
  Object.keys(columnMap)[0] === "Employee ID" && columnMap["Employee ID"] === "employeeCode"
  && Object.keys(columnMap).indexOf("Account Holder Name") === Object.keys(columnMap).indexOf("Bank Account Number") + 1
  && columnMap["Bank Branch"] === "bankBranch" && modal.includes('.filter((h) => h !== "Country")'));
check("template sample + Instructions explain the Employee ID", modal.includes('"Employee ID": "EMP001"')
  && modal.includes("Leave blank and the system creates one"));
check("Employee ID rule matches the server (20 chars; letters, digits, - _ / .)",
  modal.includes("EMPLOYEE_CODE_MAX_LENGTH = 20") && modal.includes("/^[A-Za-z0-9][A-Za-z0-9\\-_/.]*$/"));
check("Employee ID repeated in the file is an error", modal.includes("Same Employee ID as"));
check("preview says whose Employee ID it is", modal.includes("(yours)") && modal.includes("Employee ID: created by the system"));
check("holder name and branch are trimmed and length-checked", modal.includes("row.accountHolderName = String(")
  && modal.includes("row.bankBranch = String(") && modal.includes("BANK_TEXT_MAX_LENGTH = 150"));
check("CTC and date must really be readable", modal.includes('typeof row.ctc !== "number"')
  && modal.includes("was not understood") && modal.includes("parseAmount(row.ctc)") && modal.includes("normalizeDateValue(row.dateOfJoining, importCountry)"));
check("import only from the checked preview", modal.includes('step !== "preview"'));

// ── B3: employee screens carry account holder name + bank branch ─────────
const readScreen = (f) => readFileSync(resolve(SRC, `${DIR}${f}`), "utf-8");
const form = readScreen("EmployeeForm.jsx");
const detail = readScreen("EmployeeDetailPanel.jsx");
const bulkEdit = readScreen("EmployeeBulkEditPanel.jsx");
const list = readScreen("EmployeeListPage.jsx");
const sendTemplate = readScreen("SendTemplateBuilder.jsx");
check("form: both fields start empty, are edited and saved trimmed (blank -> null)",
  form.includes('accountHolderName: "",') && form.includes('bankBranch: "",')
  && form.includes('update("accountHolderName"') && form.includes('update("bankBranch"')
  && form.includes('accountHolderName: (form.accountHolderName || "").trim() || null')
  && form.includes('bankBranch: (form.bankBranch || "").trim() || null'));
check("form: inputs never get a null value and stop at 150 characters",
  form.includes('value={form.accountHolderName || ""}') && form.includes('value={form.bankBranch || ""}')
  && (form.match(/maxLength=\{150\}/g) || []).length >= 2);
check("detail panel shows both", detail.includes('label="Account holder" value={employee.accountHolderName}')
  && detail.includes('label="Bank branch" value={employee.bankBranch}'));
check("bulk edit offers both", bulkEdit.includes('{ key: "accountHolderName", label: "Account holder name", type: "text" }')
  && bulkEdit.includes('{ key: "bankBranch", label: "Bank branch", type: "text" }'));
check("export uses the import template's headings (re-imports cleanly)", list.includes('"Employee ID": emp.employeeCode')
  && list.includes('"Account Holder Name": emp.accountHolderName') && list.includes('"Bank Branch": emp.bankBranch')
  && ["Employee ID", "Account Holder Name", "Bank Branch"].every((x) => columnMap[x]));
check("Send Template (employee self-service) is unchanged", sendTemplate.includes(
  'const SELF_SERVICE_KEYS = ["bankName", "bankAccountNumber", "ifscCode", "panNumber", "uan"];'));

// ── B5: file-type hardening + Text-format template cells ────────────────
check("fileTypeError accepts supported extensions (case-insensitive)", [".xlsx", ".XLSM", ".xls", ".csv", ".ods"].every((ext) => f.fileTypeError(`file${ext}`, 100) === null));
check("fileTypeError rejects unsupported or missing extensions", [".pdf", ".docx", ".png", "employees"].every((name) => typeof f.fileTypeError(name, 100) === "string"));
check("fileTypeError enforces 5 MB limit", f.fileTypeError("big.xlsx", 5 * 1024 * 1024) === null && /5 MB/.test(f.fileTypeError("big.xlsx", 5 * 1024 * 1024 + 1) || ""));
check("rowCountError enforces 5000 rows", f.rowCountError(5000) === null && /5,000/.test(f.rowCountError(5001) || ""));
check("friendlyReadError handles password-protected files", /password-protected/.test(f.friendlyReadError(new Error("File is password-protected")))
  && /password-protected/.test(f.friendlyReadError(new Error("Encryption not supported"))));
check("friendlyReadError falls back to original message", f.friendlyReadError(new Error("Broken workbook")) === "Broken workbook");

{
  const headers = ["Employee ID", "Bank Account Number", "Name"];
  const ws = XLSX.utils.json_to_sheet([{ "Employee ID": "001", "Bank Account Number": "12345678901234567", "Name": "A" }], { header: headers });
  f.applyTextFormat(XLSX, ws, headers, ["Employee ID", "Bank Account Number"], 10);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Sheet1");
  const buf = XLSX.write(wb, { type: "array", bookType: "xlsx" });
  // sheetStubs: blank cells that only carry the Text format are returned too.
  const back = XLSX.read(buf, { type: "array", cellNF: true, sheetStubs: true });
  const sheet = back.Sheets[back.SheetNames[0]];
  check("Text cells keep leading zero and 17-digit account number", sheet.A2?.v === "001" && sheet.A2?.t === "s" && sheet.B2?.v === "12345678901234567");
  check("Text cells apply @ format to blank rows below data", sheet.A5?.z === "@" && sheet.B5?.z === "@");
  check("Non-ID column is not forced to Text format", sheet.C2?.z !== "@");
  const ref = XLSX.utils.decode_range(sheet["!ref"]);
  check("!ref covers preformatted blank rows", ref.e.r >= 11);
  // Read exactly as the import page does: the pre-formatted blank rows are not employees.
  const asImported = XLSX.read(buf, { type: "array", cellDates: true });
  check("an untouched template imports only its filled rows (no 500 empty employees)",
    XLSX.utils.sheet_to_json(asImported.Sheets[asImported.SheetNames[0]], { defval: "" }).length === 1);
}

check("modal uses shared file checks and Text formatting", modal.includes("accept={ACCEPT_ATTRIBUTE}")
  && modal.includes("fileTypeError(file.name, file.size)")
  && modal.includes("rowCountError(table.rows.length)")
  && modal.includes("friendlyReadError(err)")
  && modal.includes("applyTextFormat(XLSX, ws, headers,"));
check("template instructions mention Text cells and CSV UTF-8", modal.includes("ID numbers (Employee ID, account, PAN, UAN, ESI...) are Text cells in this template")
  && modal.includes('Saving as CSV? Choose \\"CSV UTF-8\\" so names and the currency symbol are kept.'));
check("upload hint mentions accepted types and limits", modal.includes("Excel (.xlsx, .xlsm, .xls), OpenDocument (.ods) or CSV UTF-8 - up to 5 MB and 5,000 employees."));

// ── C1: find the employee table (sheet + heading row) ──────────────────────
const s = await import(pathToFileURL(resolve(SRC, `${DIR}employeeImportSheet.js`)).href);
const score = (t) => (field(t) ? 1 : 0);
// Same reading as the import page: write a real file, read it back, every sheet as rows of cells.
function readBook(sheetsSpec, bookType = "xlsx") {
  const wb = XLSX.utils.book_new();
  for (const [name, aoa] of sheetsSpec) XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(aoa), name);
  const hiddenNames = sheetsSpec.filter(([, , hidden]) => hidden).map(([name]) => name);
  if (hiddenNames.length) {
    wb.Workbook = { Sheets: wb.SheetNames.map((name) => ({ name, Hidden: hiddenNames.includes(name) ? 1 : 0 })) };
  }
  const back = XLSX.read(XLSX.write(wb, { type: "array", bookType }), { type: "array", cellDates: true });
  const flags = back.Workbook?.Sheets || [];
  return back.SheetNames.map((name, i) => {
    const sh = back.Sheets[name];
    return { name, hidden: !!flags[i]?.Hidden, firstRow: sh["!ref"] ? XLSX.utils.decode_range(sh["!ref"]).s.r + 1 : 1,
      aoa: XLSX.utils.sheet_to_json(sh, { header: 1, defval: "", blankrows: true, raw: true }) };
  });
}
// The layout of a real Indian salary workbook (dummy people): a hidden sheet and
// a summary sheet in front; on the salary tab a title + "Employees Details" band
// on row 1, headings on row 2, a blank row, and a Grand Total at the end.
const SAL_HEAD = ["S.No.", "Employee ID", "Name", "Joinining Date", "Department", "Designation", "PAN",
  "A/C Holder Bank Name", "Account No", "IFSC Code", "Bank Branch"];
const salaryBook = readBook([
  ["Macros", [["", ""], ["", "x"]], true],
  ["Summary", [["Payroll summary"], ["Total payout", 250000]]],
  ["Aug-2026", [
    ["Salary Sheet for the Month of Aug-2026", "", "", "", "", "Employees Details"],
    SAL_HEAD,
    [1, "ZG/IN0000008", "Test Person One", "02-05-2023", "Digital Marketing", "Officer", "ABCDE1234F", "Test Person One", "11300292116", "SBIN0007504", "Test Branch"],
    [],
    [2, "ZG/IN0000010", "Test Person Two", "09-05-2023", "IT", "Developer", "ABCDE1235F", "Test Person Two", "344010100051970", "UTIB0000344", "Axis Bank"],
    ["Grand Total", "", "", "", "", "", "", "", "", "", ""],
  ]],
  ["Instructions", [["Column", "Required"], ["Employee Name", "Yes"]]],
], "xlsm");
const pick = s.pickSheet(salaryBook, score);
check("salary workbook: the employee tab is found (not the hidden or summary sheet in front)", pick?.name === "Aug-2026");
check("salary workbook: the title + band row is skipped; headings found on row 2", pick?.headerIndex === 1);
const aug = salaryBook.find((x) => x.name === "Aug-2026");
const table = s.tableFromHeaderRow(aug.aoa, pick.headerIndex, aug.firstRow);
check("salary workbook: every heading of row 2 is read", table.headers.join("|") === SAL_HEAD.join("|"));
check("salary workbook: blank and Grand Total rows are skipped", table.rows.length === 2 && table.skippedTotals === 1
  && table.rows[1]["Name"] === "Test Person Two");
check("salary workbook: sheet row numbers are kept for messages", table.rowNumbers.join(",") === "3,5");
check("salary workbook: Employee ID with '/' is kept as typed", table.rows[0]["Employee ID"] === "ZG/IN0000008");
check("a template-style sheet still reads row 1", s.pickSheet(readBook([["Sheet1", [["Employee Name", "Email"], ["A", "a@example.com"]]]]), score)?.headerIndex === 0);
check("hidden sheets are not picked automatically", s.pickSheet(readBook([
  ["Calc", [["Employee Name", "Email", "Designation", "CTC"], ["x", "y", "z", 1]], true],
  ["Staff", [["Name", "Email"], ["A", "a@example.com"]]]]), score)?.name === "Staff");
check("no heading row -> -1 (page says 'No column headings found')",
  s.pickSheet(readBook([["Data", [["Aug 2026"], [1, 2, 3], [4, 5, 6]]]]), score)?.headerIndex === -1
  && modal.includes("No column headings found on sheet"));
const dup = s.tableFromHeaderRow([["Name", "Amount", "Amount"], ["A", 1, 2]], 0);
check("a repeated heading is kept as 'Amount (2)'", dup.headers.join("|") === "Name|Amount|Amount (2)" && dup.rows[0]["Amount (2)"] === 2);
check("Total / Sub-total / Totals: rows, but not a name like 'Totaram'", s.isTotalRow(["Total", 5]) && s.isTotalRow(["", "Sub-Total"])
  && s.isTotalRow(["Totals:"]) && !s.isTotalRow(["Totaram Singh", "x@example.com"]));
check("import page reads every sheet and lets the sheet + heading row be changed",
  modal.includes("pickSheet(list, headingScorer())") && modal.includes('aria-label="Sheet"')
  && modal.includes('aria-label="Headings on row"') && modal.includes("tableFromHeaderRow(sheet.aoa, headerIndex, sheet.firstRow, {"));
check("error messages name the real sheet row", modal.includes("row ${sheetRow ?? i + 2}") && modal.includes("sheetRow: rowNumbers[i]"));

// ── C2: hidden / filtered rows (often leavers) ──────────────────────────
{
  // Title on row 1, headings on row 2, employees on rows 3-7; rows 4 and 6 hidden in Excel.
  const ws = XLSX.utils.aoa_to_sheet([
    ["Salary Sheet for the Month of Aug-2026"],
    ["S.No.", "Employee ID", "Name", "Designation"],
    [1, "E1", "Visible One", "Dev"], [2, "E2", "Hidden Leaver", "Dev"], [3, "E3", "Visible Two", "QA"],
    [4, "E4", "Filtered Out", "QA"], [5, "E5", "Visible Three", "Ops"],
  ]);
  ws["!rows"] = [];
  ws["!rows"][3] = { hidden: true };
  ws["!rows"][5] = { hidden: true };
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, "Aug");
  const buf = XLSX.write(wb, { type: "array", bookType: "xlsx" });
  // Read exactly as the import page does.
  const sh = XLSX.read(buf, { type: "array", cellDates: true, cellStyles: true }).Sheets.Aug;
  const aoa = XLSX.utils.sheet_to_json(sh, { header: 1, defval: "", blankrows: true, raw: true });
  const hiddenRows = s.hiddenRowIndexes(sh, XLSX);
  check("hidden rows are reported from the sheet", [...hiddenRows].sort().join(",") === "3,5");
  const skipped = s.tableFromHeaderRow(aoa, 1, 1, { hiddenRows });
  check("hidden rows are skipped by default and counted", skipped.rows.map((r) => r.Name).join("|") === "Visible One|Visible Two|Visible Three"
    && skipped.skippedHidden === 2 && skipped.rowNumbers.join(",") === "3,5,7");
  const all = s.tableFromHeaderRow(aoa, 1, 1, { hiddenRows, includeHidden: true });
  check("'Include hidden rows' brings them back", all.rows.length === 5 && all.skippedHidden === 0);
  check("without cellStyles no hidden rows are seen (why the page reads with it)",
    s.hiddenRowIndexes(XLSX.read(buf, { type: "array" }).Sheets.Aug, XLSX).size === 0);
}
// ── C3: headings from real salary sheets ────────────────────────────────
check("'A/C Holder Bank Name' is the account holder's name (not the bank)",
  field("A/C Holder Bank Name") === "accountHolderName" && field("Account Holder Bank Name") === "accountHolderName");
check("serial-number columns are ignored automatically", ["S.No.", "S No", "SNo", "Sr. No.", "SrNo", "Sl. No.", "Serial No",
  "Serial Number", "Sr", "#"].every((x) => h.isIgnoredHeading(x)));
check("an ignored heading is never an employee field, and real ID headings are not ignored",
  h.IGNORED_HEADINGS.every((x) => field(x) === undefined)
  && ["Emp #", "Employee No", "Emp No", "Staff No", "Employee ID"].every((x) => !h.isIgnoredHeading(x) && field(x) === "employeeCode"));
check("'Joinining Date' (typo) gets a click-to-confirm suggestion, not a silent match",
  field("Joinining Date") === undefined && h.suggestField("Joinining Date")?.field === "dateOfJoining");
{
  // The salary sheet's row 2: after C3 only the typo needs an answer; S.No. is ignored.
  const inn2 = h.complianceLookupFor("IN", [{ key: "esi_number", label: "ESI number" }, { key: "tax_regime", label: "Tax regime" }]);
  const needsAnswer = SAL_HEAD.filter((x) => !field(x) && !inn2[h.normalizeHeader(x)] && !h.isIgnoredHeading(x));
  check("salary sheet headings: only 'Joinining Date' still needs an answer", needsAnswer.join("|") === "Joinining Date");
}
check("import page treats ignored columns as answered (no forced column step for S.No.)",
  modal.includes('nextHow[header] = "ignored"') && modal.includes("!NOT_ASKED.has(nextHow[x])")
  && modal.includes("if (!target && !NOT_ASKED.has(how[header]))") && h.NOT_ASKED.has("ignored") && h.NOT_ASKED.has("emptyForeign"));
check("column table shows ignored columns as 'serial number · not used', without the warning colour",
  mapping.includes('ignored: { text: "serial number · not used"') && mapping.includes("!NOT_ASKED.has(c.how)")
  && mapping.includes('c.target || NOT_ASKED.has(c.how) ? "" : "bg-warning/5"')
  && mapping.includes('emptyForeign: { text: "another country · empty · not used"'));
// ── C4: PAN placeholder, IFSC, bank account (mirrors backend bank_validation.py) ──
{
  // The page's own rules, read from its source (JSX can't be imported in node).
  const literal = (name) => {
    const m = modal.match(new RegExp(`const ${name} = (\\/.+\\/[a-z]*);`));
    return m ? (0, eval)(m[1]) : null;
  };
  const PAN_RE = literal("PAN_PLACEHOLDER_RE");
  const IFSC = literal("IFSC_RE");
  check("PAN placeholders mean 'no PAN' (same list as the server)", !!PAN_RE
    && ["NA", "na", "N/A", "N.A.", "n a", "Nil", "NONE", "-", "--", "Not Available", "not applicable"].every((x) => PAN_RE.test(x))
    && ["ABCDE1234F", "NAPPA1234B", "NAN"].every((x) => !PAN_RE.test(x)));
  check("IFSC: valid codes pass (same cases as the server)", !!IFSC
    && ["HDFC0001234", "SBIN0007504", "IDIB000T006"].every((x) => IFSC.test(x)));
  check("IFSC: the salary sheet's bad codes are caught", !!IFSC
    && ["HDFC000473", "UBINO532762", "BARBOMALAKP", "091-409-843", "HDFC00012345"].every((x) => !IFSC.test(x)));
  const damaged = (0, eval)(`(${modal.match(/const excelDamagedNumber = (\(value\) => [^;]+);/)?.[1]})`);
  check("a 16+ digit number cell is flagged as damaged by Excel; text and short numbers are not",
    damaged(1682104000165570) && damaged(1e16) && !damaged("1682104000165578")
    && !damaged(11300292116) && !damaged(999999999999999));
}
check("import page: PAN placeholder cleared, IFSC checked for India, account separators removed",
  modal.includes("!PAN_PLACEHOLDER_RE.test(String(row.panNumber).trim())")
  && modal.includes('row.countryCode === "IN" && row.ifscCode && !IFSC_RE.test(row.ifscCode)')
  && modal.includes("row.bankAccountNumber = accountKey(row.bankAccountNumber);"));
check("import page: same bank account twice (in the file or already on file) is an error",
  modal.includes("Same bank account as ${seenAccount.get(account)}") && modal.includes("Another employee already has bank account ending")
  && modal.includes("flagDuplicates(rows, existingEmails, existingAccounts)"));
check("import page: Excel-damaged numbers are errors and the marker never reaches the server",
  modal.includes("Excel saved it as a number, which keeps only 15")
  && modal.includes("const { _existingId, foreignColumns, _excelDamaged, ...rest } = r.row;"));
// ── C5: missing required columns explained ──────────────────────────────
{
  const unused = ["Joinining Date", "Gross Salary", "Net Pay", "Remarks"];
  const ctcHint = h.missingColumnHint("ctc", unused);
  check("missing CTC: names the monthly pay columns and asks for an ANNUAL column",
    ctcHint.includes("“Gross Salary”, “Net Pay” look like a monthly amount") && ctcHint.includes("ANNUAL cost to company"));
  check("missing CTC with no pay column at all: says so", h.missingColumnHint("ctc", ["Remarks"]).startsWith("Your sheet has no annual CTC column."));
  check("missing Email: asks for a column of each employee's own email",
    h.missingColumnHint("email", unused).startsWith("Your sheet has no Email column."));
  check("missing Date of Joining with a typo'd heading: points at the one-click suggestion",
    h.missingColumnHint("dateOfJoining", unused).startsWith("“Joinining Date” looks like Date of Joining"));
  check("monthly pay headings recognised", ["Salary", "Gross Salary", "Monthly CTC", "Monthly Gross", "Net Pay", "Basic",
    "Salary per month", "Total Earnings"].every((x) => h.isMonthlyPayHeading(x))
    && ["Annual CTC", "CTC", "Yearly Salary", "Employee Name"].every((x) => !h.isMonthlyPayHeading(x)));
  check("no monthly pay heading is ever matched to CTC", ["Salary", "Gross Salary", "Monthly CTC", "Monthly Gross", "Net Pay",
    "Basic", "Total Earnings"].every((x) => field(x) !== "ctc"));
}
check("column step lists a hint per missing field", modal.includes("missingColumnHint(f, unusedHeaders)")
  && modal.includes("missingHints: issues.missingFields.map(") && mapping.includes("issues.missingHints.map((m) =>")
  && mapping.includes('aria-label="How to fix the missing columns"'));
check("import page reads hidden rows and offers 'Include hidden rows'",
  modal.includes("cellDates: true, cellStyles: true") && modal.includes("hiddenRows: sheet ? hiddenRowIndexes(sheet, XLSX)")
  && modal.includes('aria-label="Include hidden rows"') && modal.includes("hidden row${skippedHidden === 1"));

// ── country list + per-country template samples (2026-12-03) ─────────────
// Saudi Arabia and Mexico had field specs and a backend validator but were
// missing from COUNTRIES, so the import page dropped them (no template, no
// upload). Every country with specs must be listed, and — when the backend
// source is next to this repo — every backend employee country too.
{
  const specs = await import(pathToFileURL(resolve(SRC, `${DIR}countryFieldSpecs.js`)).href);
  const samples = await import(pathToFileURL(resolve(SRC, `${DIR}employeeImportSamples.js`)).href);
  const listed = new Set(specs.COUNTRIES.map((c) => c.code));
  const unlisted = Object.keys(specs.COUNTRY_FIELD_SPECS).filter((code) => !listed.has(code));
  check(`every country with field specs is in COUNTRIES (missing: ${unlisted.join(", ") || "none"})`, unlisted.length === 0);
  check("Saudi Arabia and Mexico can be imported", listed.has("SA") && listed.has("MX"));

  const backendFile = resolve(__dirname, "..", "..", "backend", "app", "modules", "payroll", "employee_validation.py");
  let backendSource = null;
  try { backendSource = readFileSync(backendFile, "utf-8"); } catch { /* frontend-only checkout */ }
  if (backendSource) {
    const registryBlocks = [...backendSource.matchAll(/^(?:_STRATEGIES = \{|_STRATEGIES\.update\(\{|_DORMANT_STRATEGIES = \{)([\s\S]*?)^\}/gm)]
      .map((m) => m[1]).join("\n");
    const backendCodes = [...registryBlocks.matchAll(/^\s*"([A-Z]{2})":/gm)].map((m) => m[1]);
    const missing = backendCodes.filter((code) => !listed.has(code));
    check(`backend registry parsed (${backendCodes.length} countries)`, backendCodes.length >= 30);
    check(`every backend employee country is in COUNTRIES (missing: ${missing.join(", ") || "none"})`, missing.length === 0);
  }

  // Each country's template sample row must pass that country's own rules —
  // the same validator the import preview runs — so copying the sample row
  // never produces a row that fails. (Required dropdowns use their first choice.)
  for (const { code } of specs.COUNTRIES) {
    const fields = {};
    for (const spec of specs.COUNTRY_FIELD_SPECS[code] || []) {
      const value = samples.complianceSampleFor(code, spec);
      if (value) fields[spec.key] = value;
    }
    const problems = specs.validateComplianceFields(code, fields);
    check(`${code} template sample row passes ${code}'s own field rules${problems.length ? `: ${problems.join(" | ")}` : ""}`,
      problems.length === 0);
  }
  check("no non-German IBAN column gets the German sample IBAN",
    specs.COUNTRIES.every(({ code }) => (specs.COUNTRY_FIELD_SPECS[code] || []).every((spec) =>
      spec.key !== "iban" || String(samples.complianceSampleFor(code, spec) || code).startsWith(code === "UK" ? "GB" : code))));
  // Irish IBAN is 22 characters (the rule used to demand 24, refusing every
  // real one); Saudi National ID / Iqama carry a mod-10 check digit.
  const ieErrors = (iban) => specs.validateComplianceFields("IE", { ...Object.fromEntries((specs.COUNTRY_FIELD_SPECS.IE || [])
    .map((sp) => [sp.key, samples.complianceSampleFor("IE", sp)]).filter(([, v]) => v)), iban });
  check("a real Irish IBAN is accepted", ieErrors("IE29 AIBK 9311 5212 3456 78").length === 0);
  check("a 24-character 'Irish IBAN' is refused", ieErrors("IE29AIBK9311521234567800").length === 1);
  check("an Irish IBAN with wrong check digits is refused", ieErrors("IE30AIBK93115212345678").length === 1);
  const saErrors = (identity_type, national_id_iqama) =>
    specs.validateComplianceFields("SA", { identity_type, national_id_iqama, iban: "SA0380000000608010167519" });
  check("a Saudi National ID with a valid check digit is accepted", saErrors("NATIONAL_ID", "1012345672").length === 0);
  check("a Saudi National ID with a wrong check digit is refused", saErrors("NATIONAL_ID", "1012345678").length === 1);
  check("an Iqama number under identity type NATIONAL_ID is refused", saErrors("NATIONAL_ID", "2012345670").length === 1);
  // The template is built in employeeImportTemplate.js (shared with the modal since QA BUG-9).
  const templateSrc = readFileSync(resolve(SRC, `${DIR}employeeImportTemplate.js`), "utf-8");
  check("the import template takes its samples from employeeImportSamples.js",
    templateSrc.includes('import { COMPLIANCE_SAMPLE_VALUES, complianceSampleFor } from "./employeeImportSamples.js"')
    && templateSrc.includes("complianceSampleFor(countryCode, spec)")
    && !templateSrc.includes("export const COMPLIANCE_SAMPLE_VALUES") && !modal.includes("const COMPLIANCE_SAMPLE_VALUES"));
}

// ── QA Bug 3: labels shared by several countries (IBAN, BIC, Employer
//    Reference...) must resolve inside the IMPORTED country first ──────────
{
  const cf = await import(pathToFileURL(resolve(SRC, `${DIR}countryFieldSpecs.js`)).href);
  const globalLast = {};                                  // the old, buggy lookup: last country wins
  for (const sp of cf.COMPLIANCE_SPECS) globalLast[h.normalizeHeader(sp.label)] = sp;
  // same order as autoTarget(): own country's column first, other countries only as "foreign"
  const resolveHeader = (header, cc) => {
    const own = h.complianceLookupFor(cc, (cf.COUNTRY_FIELD_SPECS[cc] || []).map((s) => ({ ...s, country: cc })));
    const n = h.normalizeHeader(header);
    if (own[n]) return { kind: "own", spec: own[n] };
    return globalLast[n] ? { kind: "foreign", spec: globalLast[n] } : { kind: "none" };
  };
  {
    // The order now lives in employeeImportHeaders.resolveHeadingTarget: own country, then employee field, then another country.
    const src = readFileSync(resolve(SRC, `${DIR}employeeImportHeaders.js`), "utf-8");
    const body = src.slice(src.indexOf("export function resolveHeadingTarget("));
    const own = body.indexOf("if (ownLookup[n])"), field = body.indexOf("if (fieldLookup[n])"), foreign = body.indexOf("foreignLookup[n]");
    check("autoTarget keeps own-country-first order in the modal",
      modal.includes("ownLookup: ownCompliance, fieldLookup: NORMALIZED_FIELD_LOOKUP") && modal.includes("foreignLookup: COMPLIANCE_HEADER_LOOKUP")
      && own > -1 && own < field && field < foreign);
  }
  let collisions = 0;
  for (const c of cf.COUNTRIES) {
    const specs = cf.COUNTRY_FIELD_SPECS[c.code] || [];
    const bad = [];
    for (const sp of specs) {
      const header = cf.complianceColumnHeader({ ...sp, country: c.code });
      const r = resolveHeader(header, c.code);
      if (globalLast[h.normalizeHeader(sp.label)]?.country !== c.code) collisions += 1;   // would have been mis-read before
      if (r.kind !== "own" || r.spec.key !== sp.key) bad.push(`${header} -> ${r.kind}`);
    }
    check(`${c.code}: its own template columns all map to its own fields (no foreign)`, bad.length === 0 || (console.error(c.code, bad), false));
  }
  check("test is meaningful: shared labels exist across countries", collisions > 0);
  check("DE file: IBAN and BIC resolve to Germany even though BE/SE declare them",
    resolveHeader("IBAN (DE)", "DE").spec?.country === "DE" && resolveHeader("BIC (DE)", "DE").spec?.country === "DE");
  check("IE file: Employer Reference resolves to Ireland", resolveHeader("Employer Reference (IE)", "IE").spec?.country === "IE");
  {
    const deLabels = new Set((cf.COUNTRY_FIELD_SPECS.DE || []).map((s) => h.normalizeHeader(s.label)));
    const other = cf.COMPLIANCE_SPECS.find((s) => s.country === "FR" && !deLabels.has(h.normalizeHeader(s.label)));
    check("a real foreign column (a France-only column in a DE file) is still flagged foreign",
      other && resolveHeader(cf.complianceColumnHeader(other), "DE").kind === "foreign");
  }
}

// Date of birth (2026-12-24): optional column, read like the joining date, checked for a sensible age.
check("date of birth headings map to dateOfBirth",
  ["Date of Birth (YYYY-MM-DD)", "DOB", "D.O.B.", "Birth Date", "Date_of_Birth"].every((x) => field(x) === "dateOfBirth"));
check("date of birth is optional", !h.REQUIRED_FIELDS.includes("dateOfBirth"));
check("import modal normalises and checks the date of birth",
  modal.includes("normalizeDateValue(row.dateOfBirth, importCountry)") && modal.includes("dateOfBirthError(row.dateOfBirth)"));

if (failures.length) {
  console.error(`employee-import-headers validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`employee-import-headers validation: ${passed} checks passed`);
