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
const modal = readFileSync(resolve(SRC, `${DIR}EmployeeBulkImportModal.jsx`), "utf-8");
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
check("own country's statutory columns are matched first", modal.includes("complianceLookupFor(importCountry, countrySpecs(importCountry))")
  && modal.indexOf("const ownSpec = ownCompliance[normalized]") < modal.indexOf("const field = NORMALIZED_FIELD_LOOKUP[normalized]"));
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
check("every heading is listed, none dropped silently", modal.includes("Object.keys(rawRows[0]).filter(")
  && mapping.includes("Not used") && mapping.includes("not recognised"));
check("required columns and duplicates block the preview", mapping.includes("disabled={blocked}")
  && mapping.includes("issues.missingRequired.length > 0 || issues.duplicates.length > 0"));
check("typo suggestions need a click", mapping.includes("Did you mean") && mapping.includes("onChange(c.header, c.suggestion.value)"));
check("choices remembered in this browser, safely", modal.includes("zp.employeeImport.columns.")
  && /try \{ return JSON\.parse\(window\.localStorage/.test(modal) && /catch \{ \/\* storage off \*\/ \}/.test(modal));
check("an Employee ID skips a row only for an existing employee",
  modal.includes("existingCodes.has(row.employeeCode.toUpperCase())") && modal.includes("row._existingId = row.employeeCode"));
check("display-only markers never reach the server; the Employee ID does",
  modal.includes("const { _existingId, foreignColumns, ...rest } = r.row;") && !modal.includes("unmatchedId"));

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
  && modal.includes("rowCountError(rawRows.length)")
  && modal.includes("friendlyReadError(err)")
  && modal.includes("applyTextFormat(XLSX, ws, headers,"));
check("template instructions mention Text cells and CSV UTF-8", modal.includes("ID numbers (Employee ID, account, PAN, UAN, ESI...) are Text cells in this template")
  && modal.includes('Saving as CSV? Choose \\"CSV UTF-8\\" so names and the currency symbol are kept.'));
check("upload hint mentions accepted types and limits", modal.includes("Excel (.xlsx, .xlsm, .xls), OpenDocument (.ods) or CSV UTF-8 - up to 5 MB and 5,000 employees."));

if (failures.length) {
  console.error(`employee-import-headers validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`employee-import-headers validation: ${passed} checks passed`);
