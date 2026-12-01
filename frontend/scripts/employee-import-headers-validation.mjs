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
  name: ["Employee Name", "Emp Name", "EMP_NAME", "Full Name", "Name of Employee", "Name*", "Staff Name"],
  email: ["Email", "E-mail", "Email ID", "Email-ID", "EMAIL ADDRESS", "Official Email", "Mail Id"],
  phone: ["Mobile No.", "Mobile Number", "Contact No", "Phone Number", "Cell"],
  department: ["Dept", "Dept.", "Department", "Division"],
  designation: ["Designation", "Job Title", "Role", "Position"],
  employmentType: ["Employment Type", "Emp Type", "Type of Employment"],
  status: ["Status", "Employee Status"],
  dateOfJoining: ["Date of Joining (YYYY-MM-DD)", "Date_of_Joining", "D.O.J.", "DOJ", "Joining Date", "Start Date", "Hire Date"],
  ctc: ["CTC", "CTC (annual, INR)", "Annual CTC", "CTC P.A.", "Cost to Company", "Annual Package"],
  bankName: ["Bank Name", "Bank", "Name of Bank"],
  bankAccountNumber: ["Bank Account Number", "Account No.", "A/C No", "Bank A/C No.", "Acct No"],
  ifscCode: ["IFSC", "IFSC Code", "Bank IFSC"],
  panNumber: ["PAN", "PAN No.", "PAN Number", "PAN Card No"],
  uan: ["UAN", "UAN No.", "PF UAN"],
};
for (const [f, headings] of Object.entries(expect)) {
  const wrong = headings.filter((x) => field(x) !== f);
  check(`${f}: ${wrong.length ? `not matched: ${wrong.join(" | ")}` : "all headings matched"}`, wrong.length === 0);
}
check("vague headings are NOT guessed", ["Number", "Code", "Account", "Salary", "Gross Salary", "Amount", "Date"]
  .every((x) => field(x) === undefined));
check("monthly-looking 'Salary' never becomes annual CTC", field("Salary") !== "ctc" && field("Gross Salary") !== "ctc");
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
check("India: ESI and regime aliases", ["ESI No.", "ESIC No", "ESI IP No", "ESI number (IN)"]
  .every((x) => inn[h.normalizeHeader(x)]?.key === "esi_number") && inn[h.normalizeHeader("Regime")]?.key === "tax_regime");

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
check("an ID column skips a row only for an existing employee", modal.includes("existingCodes.has(id.toUpperCase())")
  && modal.includes("row.unmatchedId = id") && modal.includes("is not an existing employee"));
check("display-only markers never reach the server", modal.includes("const { _existingId, foreignColumns, unmatchedId, ...rest } = r.row;"));
check("CTC and date must really be readable", modal.includes('typeof row.ctc !== "number"')
  && modal.includes("was not understood") && modal.includes("parseAmount(row.ctc)") && modal.includes("normalizeDateValue(row.dateOfJoining, importCountry)"));
check("import only from the checked preview", modal.includes('step !== "preview"'));

if (failures.length) {
  console.error(`employee-import-headers validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`employee-import-headers validation: ${passed} checks passed`);
