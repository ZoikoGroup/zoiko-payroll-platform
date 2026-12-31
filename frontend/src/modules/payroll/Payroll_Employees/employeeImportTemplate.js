// The employee-import template for one country: its column headings, a sample row and the Instructions sheet.
// Plain JS (no JSX, no API client) so scripts/employee-import-template-validation.mjs can build the template for
// every registration country under Node (QA BUG-9). EmployeeBulkImportModal.jsx imports everything from here.
import { COUNTRIES, COUNTRY_FIELD_SPECS, complianceColumnHeader } from "./countryFieldSpecs.js";
import { acceptedComplianceHeadings, acceptedHeadings, normalizeHeader } from "./employeeImportHeaders.js";
import { getCurrencyForJurisdiction } from "../../../utils/currency.js";
import { EMPLOYMENT_TYPES, EMPLOYEE_STATUSES, DEPARTMENTS } from "../../../service/employeeConstants.js";
import { COMPLIANCE_SAMPLE_VALUES, complianceSampleFor } from "./employeeImportSamples.js";

export const EMPLOYEE_CODE_MAX_LENGTH = 20;
export const BANK_TEXT_MAX_LENGTH = 150;

export const COLUMN_MAP = {
  "Employee ID": "employeeCode",
  "Employee Name": "name",
  "Email": "email",
  "Phone": "phone",
  "Department": "department",
  "Designation": "designation",
  "Employment Type": "employmentType",
  "Status": "status",
  "Date of Joining (YYYY-MM-DD)": "dateOfJoining",
  "Date of Birth (YYYY-MM-DD)": "dateOfBirth",
  "CTC": "ctc",
  "Bank Name": "bankName",
  "Bank Account Number": "bankAccountNumber",
  "Account Holder Name": "accountHolderName",
  "Bank Branch": "bankBranch",
  "Country": "countryCode",
  "IFSC Code": "ifscCode",
  "PAN Number": "panNumber",
  "UAN": "uan",
  // India (2026-12-31): optional annual Basic / HRA; blank uses the Payroll Policy split. Special Allowance is the rest.
  "Annual Basic": "basic",
  "Annual HRA": "hra",
};

// Accepted alternative headings ("Emp Name", "Mobile No.", "D.O.J.", "PAN No",
// "Annual CTC"...) live in employeeImportHeaders.js, shared with the tests.

// Employees are imported one country at a time: the admin picks the
// country, downloads that country's template (its own statutory columns
// only), and every row in the file is an employee of that country. The
// template has no Country column — the import itself names the country —
// but a Country column in an older or exported sheet is still read, and a
// row for another country is flagged instead of imported.
//
// IFSC/PAN/UAN are India's dedicated columns, so only India's template has them.
export const IN_DEDICATED_HEADERS = ["IFSC Code", "PAN Number", "UAN", "Annual Basic", "Annual HRA"];
export const BASE_TEMPLATE_HEADERS = Object.keys(COLUMN_MAP)
  .filter((h) => h !== "Country")
  .filter((h) => !IN_DEDICATED_HEADERS.includes(h));
export const REQUIRED_BASE_HEADERS = ["Employee Name", "Email", "Designation", "Date of Joining (YYYY-MM-DD)", "CTC"];

// A sample employee per country, so each template reads like that
// country's own payroll (salary in its currency, a local bank).
export const COUNTRY_SAMPLES = {
  IN: { name: "Asha Rao", email: "asha.rao@example.com", phone: "+91 98765 43210", bank: "HDFC Bank", account: "123456789012", branch: "MG Road, Bengaluru", ctc: 1200000 },
  US: { name: "Jordan Lee", email: "jordan.lee@example.com", phone: "+1 415 555 0123", bank: "Chase", account: "000123456789", branch: "Market Street, San Francisco", ctc: 85000 },
  UK: { name: "Oliver Smith", email: "oliver.smith@example.com", phone: "+44 7700 900123", bank: "Barclays", account: "12345678", branch: "Oxford Street, London", ctc: 45000 },
};
// Phone samples carry the country code ("+..."): Excel keeps them as text, so
// the leading + and 0 are not lost the way a plain number cell loses them.
export const GENERIC_SAMPLE = { name: "Alex Morgan", email: "alex.morgan@example.com", phone: "+44 20 7946 0123", bank: "Example Bank", account: "12345678", branch: "Main Branch", ctc: 60000 };

export function countryName(countryCode) {
  return COUNTRIES.find((c) => c.code === countryCode)?.name || countryCode;
}

export function currencyCode(countryCode) {
  return getCurrencyForJurisdiction(countryCode)?.code || "";
}

// "CTC (annual, GBP)" — the parser strips the parenthetical, so it still maps to CTC.
export function ctcHeader(countryCode) {
  const currency = currencyCode(countryCode);
  return currency ? `CTC (annual, ${currency})` : "CTC";
}

// Sample values per statutory field (shared list + per-country samples with
// valid IDs and each country's own IBAN) live in employeeImportSamples.js.
export { COMPLIANCE_SAMPLE_VALUES };

export function countrySpecs(countryCode) {
  return (COUNTRY_FIELD_SPECS[countryCode] || []).map((spec) => ({ ...spec, country: countryCode }));
}

// Countries whose statutory columns already carry the date of birth (Hong Kong, South Africa): their template keeps
// that one column instead of a second "Date of Birth".
export function hasOwnDateOfBirthColumn(countryCode) {
  return countrySpecs(countryCode).some((spec) => spec.key === "date_of_birth");
}

export function templateHeadersFor(countryCode) {
  const base = (countryCode === "IN" ? [...BASE_TEMPLATE_HEADERS, ...IN_DEDICATED_HEADERS] : BASE_TEMPLATE_HEADERS)
    .filter((h) => h !== "Date of Birth (YYYY-MM-DD)" || !hasOwnDateOfBirthColumn(countryCode))
    .map((h) => (h === "CTC" ? ctcHeader(countryCode) : h));
  return [...base, ...countrySpecs(countryCode).map(complianceColumnHeader)];
}

export function sampleRowFor(countryCode) {
  const sample = COUNTRY_SAMPLES[countryCode] || GENERIC_SAMPLE;
  const row = {
    "Employee ID": "EMP001",
    "Employee Name": sample.name,
    "Email": sample.email,
    "Phone": sample.phone,
    "Department": DEPARTMENTS[0],
    "Designation": "Software Engineer",
    "Employment Type": EMPLOYMENT_TYPES[0],
    "Status": "Active",
    "Date of Joining (YYYY-MM-DD)": "2026-01-15",
    ...(hasOwnDateOfBirthColumn(countryCode) ? {} : { "Date of Birth (YYYY-MM-DD)": "1990-05-20" }),
    [ctcHeader(countryCode)]: sample.ctc,
    "Bank Name": sample.bank,
    "Bank Account Number": sample.account,
    "Account Holder Name": sample.name,
    "Bank Branch": sample.branch,
  };
  if (countryCode === "IN") {
    row["IFSC Code"] = "HDFC0001234";
    row["PAN Number"] = "ABCDE1234F";
    row["UAN"] = "101234567890";
    row["Annual Basic"] = 600000;              // 50% of the sample CTC
    row["Annual HRA"] = 240000;                // 20% of the sample CTC
  }
  for (const spec of countrySpecs(countryCode)) {
    const sample = complianceSampleFor(countryCode, spec);
    if (sample) row[complianceColumnHeader(spec)] = sample;
  }
  return row;
}

// One row per template column: whether it's required and what it accepts.
export function instructionRowsFor(countryCode) {
  const rows = templateHeadersFor(countryCode).map((header) => {
    const base = header.startsWith("CTC") ? "CTC" : header;
    const spec = countrySpecs(countryCode).find((sp) => complianceColumnHeader(sp) === header);
    let accepts = "";
    if (base === "CTC") accepts = `Annual cost to company in ${currencyCode(countryCode) || "local currency"}, e.g. 1200000, 12,00,000, ${currencyCode(countryCode) || ""} 1200000 or 12 lakh`.replace(/\s+/g, " ");
    else if (base === "Employment Type") accepts = `${EMPLOYMENT_TYPES.join(", ")} (also FT, PT, Permanent, Contractual, Trainee…)`;
    else if (base === "Status") accepts = `${EMPLOYEE_STATUSES.join(", ")} (also Working, Resigned, Left…)`;
    else if (base === "Date of Joining (YYYY-MM-DD)") accepts = ["US", "PR", "PH"].includes(countryCode)
      ? "Date, e.g. 2026-01-15, 01/15/2026 (month first) or Jan 15, 2026"
      : "Date, e.g. 2026-01-15, 15/01/2026 (day first) or 15-Jan-2026";
    else if (base === "Date of Birth (YYYY-MM-DD)") accepts = (["US", "PR", "PH"].includes(countryCode)
      ? "Optional. Date, e.g. 1990-05-20, 05/20/1990 (month first) or May 20, 1990"
      : "Optional. Date, e.g. 1990-05-20, 20/05/1990 (day first) or 20-May-1990")
      + ". Needed where tax or contributions depend on age (age bands, senior or youth relief)";
    else if (base === "Email") accepts = "A valid email address, e.g. name@company.com";
    else if (base === "Employee ID") accepts = `Your own employee ID - up to ${EMPLOYEE_CODE_MAX_LENGTH} letters, digits and - _ / . Leave blank and the system creates one. An ID that matches an existing employee skips that row`;
    else if (base === "Account Holder Name") accepts = `Name on the salary account, up to ${BANK_TEXT_MAX_LENGTH} characters`;
    else if (base === "Bank Branch") accepts = `The bank's branch, up to ${BANK_TEXT_MAX_LENGTH} characters`;
    else if (base === "Annual Basic") accepts = "Optional. ANNUAL Basic, e.g. 600000 or 6,00,000. Leave blank to use your Payroll Policy split (Basic % of Gross)";
    else if (base === "Annual HRA") accepts = "Optional. ANNUAL HRA, e.g. 240000. Basic + HRA can't be more than the CTC; Special Allowance is the rest. Leave blank to use your Payroll Policy split";
    else if (base === "Phone") accepts = "Digits with the country code, e.g. +44 7700 900123 (a number without + is read as a number of this country)";
    else if (spec?.choices && spec.choices.every((c) => ["true", "false"].includes(c.toLowerCase()))) accepts = "Yes or No";
    else if (spec?.choices) accepts = `${[...new Set(spec.choices)].join(", ")} (any capitalisation)`;
    else if (spec?.type === "date") accepts = "Date, e.g. 2026-01-15";
    else if (spec?.placeholder) accepts = `e.g. ${spec.placeholder}`;
    else if (spec?.showWhen) accepts = "Only when it applies (see column name)";
    const required = REQUIRED_BASE_HEADERS.includes(base) || spec?.required;
    const field = COLUMN_MAP[header] || (base === "CTC" ? "ctc" : null);
    const also = (spec ? acceptedComplianceHeadings(countryCode, spec) : acceptedHeadings(field))
      .filter((h) => normalizeHeader(h) !== normalizeHeader(header));
    return { Column: header, Required: required ? "Yes" : "No", "Accepted values": accepts,
      "Also accepted headings": also.join(", ") };
  });
  return [
    { Column: `Every employee in this file is paid in ${countryName(countryCode)} (${countryCode}).`, Required: "", "Accepted values": "", "Also accepted headings": "" },
    { Column: "Import other countries' employees separately, each with its own template.", Required: "", "Accepted values": "", "Also accepted headings": "" },
    { Column: "Leave a column that doesn't apply blank (N/A is fine too).", Required: "", "Accepted values": "", "Also accepted headings": "" },
    { Column: "Your own sheet's headings work too - capitals, dots, dashes and underscores don't matter (\"D.O.J.\", \"Date_of_Joining\", \"PAN No.\").", Required: "", "Accepted values": "", "Also accepted headings": "" },
    { Column: "ID numbers (Employee ID, account, PAN, UAN, ESI...) are Text cells in this template, so long numbers and leading zeros are kept. If you paste from another sheet, use Paste Special > Values.", Required: "", "Accepted values": "", "Also accepted headings": "" },
    { Column: "Saving as CSV? Choose \"CSV UTF-8\" so names and the currency symbol are kept.", Required: "", "Accepted values": "", "Also accepted headings": "" },
    { Column: "", Required: "", "Accepted values": "", "Also accepted headings": "" },
    ...rows,
  ];
}

