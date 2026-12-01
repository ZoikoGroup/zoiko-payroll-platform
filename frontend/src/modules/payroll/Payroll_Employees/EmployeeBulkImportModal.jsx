import React, { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Upload, Download, X, FileSpreadsheet, CheckCircle, AlertCircle } from "lucide-react";
import * as XLSX from "xlsx";
import { bulkCreateEmployees, EMPLOYMENT_TYPES, EMPLOYEE_STATUSES, DEPARTMENTS } from "../../../service/payrollService";
import { COUNTRIES, COUNTRY_FIELD_SPECS, COMPLIANCE_SPECS, DUPLICATE_ID_FIELDS, complianceColumnHeader, normalizeComplianceFields, validateComplianceFields } from "./countryFieldSpecs";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import { getCurrencyForJurisdiction } from "../../../utils/currency";
import PlanLimitMessage, { isPlanLimitError, PLAN_SELECTION_ROUTE } from "../../../components/PlanLimitMessage";
import { emailError, phoneError } from "../../../utils/contactValidation";
import {
  acceptedComplianceHeadings, acceptedHeadings, buildFieldLookup, complianceLookupFor, FIELD_LABELS,
  INDIA_ONLY_FIELDS, isIgnoredHeading, missingColumnHint, normalizeHeader, REQUIRED_FIELDS, suggestField,
} from "./employeeImportHeaders";
import { normalizeDateValue, normalizeEmploymentType, normalizeStatus, parseAmount } from "./employeeImportValues";
import { ACCEPT_ATTRIBUTE, applyTextFormat, fileTypeError, friendlyReadError, rowCountError, TEXT_BASE_HEADINGS } from "./employeeImportFile";
import { findHeaderRow, HEADER_SCAN_ROWS, hiddenRowIndexes, pickSheet, rowPreview, tableFromHeaderRow } from "./employeeImportSheet";
import ImportColumnMapping from "./ImportColumnMapping";

const COLUMN_MAP = {
  "Employee ID": "employeeCode",
  "Employee Name": "name",
  "Email": "email",
  "Phone": "phone",
  "Department": "department",
  "Designation": "designation",
  "Employment Type": "employmentType",
  "Status": "status",
  "Date of Joining (YYYY-MM-DD)": "dateOfJoining",
  "CTC": "ctc",
  "Bank Name": "bankName",
  "Bank Account Number": "bankAccountNumber",
  "Account Holder Name": "accountHolderName",
  "Bank Branch": "bankBranch",
  "Country": "countryCode",
  "IFSC Code": "ifscCode",
  "PAN Number": "panNumber",
  "UAN": "uan",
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
const IN_DEDICATED_HEADERS = ["IFSC Code", "PAN Number", "UAN"];
const BASE_TEMPLATE_HEADERS = Object.keys(COLUMN_MAP)
  .filter((h) => h !== "Country")
  .filter((h) => !IN_DEDICATED_HEADERS.includes(h));
const REQUIRED_BASE_HEADERS = ["Employee Name", "Email", "Designation", "Date of Joining (YYYY-MM-DD)", "CTC"];

// A sample employee per country, so each template reads like that
// country's own payroll (salary in its currency, a local bank).
const COUNTRY_SAMPLES = {
  IN: { name: "Asha Rao", email: "asha.rao@example.com", phone: "+91 98765 43210", bank: "HDFC Bank", account: "123456789012", branch: "MG Road, Bengaluru", ctc: 1200000 },
  US: { name: "Jordan Lee", email: "jordan.lee@example.com", phone: "+1 415 555 0123", bank: "Chase", account: "000123456789", branch: "Market Street, San Francisco", ctc: 85000 },
  UK: { name: "Oliver Smith", email: "oliver.smith@example.com", phone: "+44 7700 900123", bank: "Barclays", account: "12345678", branch: "Oxford Street, London", ctc: 45000 },
};
// Phone samples carry the country code ("+..."): Excel keeps them as text, so
// the leading + and 0 are not lost the way a plain number cell loses them.
const GENERIC_SAMPLE = { name: "Alex Morgan", email: "alex.morgan@example.com", phone: "+44 20 7946 0123", bank: "Example Bank", account: "12345678", branch: "Main Branch", ctc: 60000 };

// The company's own employee ID - same rule as the server (service.employee_code_error).
const EMPLOYEE_CODE_MAX_LENGTH = 20;
const EMPLOYEE_CODE_RE = /^[A-Za-z0-9][A-Za-z0-9\-_/.]*$/;
const BANK_TEXT_MAX_LENGTH = 150;

// PAN / IFSC / bank account - same rules as the server (bank_validation.py).
const PAN_PLACEHOLDER_RE = /^(N\s*\/?\s*\.?\s*A\.?|NIL|NONE|NULL|NOT\s+(AVAILABLE|APPLICABLE)|-+|0+)$/i;
const IFSC_RE = /^[A-Z]{4}0[A-Z0-9]{6}$/;
const ACCOUNT_SEPARATORS = /[\s-]+/g;
const accountKey = (value) => String(value ?? "").trim().replace(ACCOUNT_SEPARATORS, "");
// Excel keeps 15 significant digits: a number cell of 16+ digits has already
// lost its last digits (1682104000165578 is stored as 1682104000165570).
const excelDamagedNumber = (value) => typeof value === "number" && Number.isFinite(value) && Math.abs(value) >= 1e15;

function employeeCodeError(code) {
  if (!code) return null;
  if (code.length > EMPLOYEE_CODE_MAX_LENGTH) return `Employee ID "${code}" is longer than ${EMPLOYEE_CODE_MAX_LENGTH} characters`;
  if (!EMPLOYEE_CODE_RE.test(code)) return `Employee ID "${code}" may only use letters, digits and - _ / . (starting with a letter or digit)`;
  return null;
}

function countryName(countryCode) {
  return COUNTRIES.find((c) => c.code === countryCode)?.name || countryCode;
}

function currencyCode(countryCode) {
  return getCurrencyForJurisdiction(countryCode)?.code || "";
}

// "CTC (annual, GBP)" — the parser strips the parenthetical, so it still maps to CTC.
function ctcHeader(countryCode) {
  const currency = currencyCode(countryCode);
  return currency ? `CTC (annual, ${currency})` : "CTC";
}

// Sample values per statutory field, so each jurisdiction's template shows
// exactly how its own columns are meant to be filled.
const COMPLIANCE_SAMPLE_VALUES = {
  esi_number: "1234567890",
  tax_regime: "New",
  ssn: "123-45-6789",
  flsa_status: "Exempt",
  w4_filing_status: "Single",
  aba_routing_number: "123456789",
  state_tax_jurisdiction: "CA",
  nino: "AB123456C",
  paye_tax_code: "1257L",
  student_loan_plan: "Plan 1",
  auto_enrolment_pension: "true",
  sort_code: "12-34-56",
  tfn: "123456789",
  help_stsl_debt: "false",
  super_fund_usi: "123456789012",
  super_member_number: "12345",
  bsb_code: "123-456",
  sin: "123-456-789",
  td1_claim_amount: "15000",
  province: "ON",
  transit_number: "12345",
  financial_institution_number: "001",
  steuer_id: "12345678901",
  rv_nummer: "12345678A123",
  steuerklasse: "I",
  krankenkasse: "AOK",
  iban: "DE12345678901234567890",
  bic: "AARGDEFF",
  tamis_tin: "123456789",
  nis_number: "A1234567",
  nib_member_number: "A1234567",
  cedula: "001-1234567-8",
  gra_tin: "1234567",
  trn: "123456789",
  nib_number: "A1234567",
  bir_file_number: "123456789",
  nibtt_number: "A1234567",
};

function countrySpecs(countryCode) {
  return (COUNTRY_FIELD_SPECS[countryCode] || []).map((spec) => ({ ...spec, country: countryCode }));
}

function templateHeadersFor(countryCode) {
  const base = (countryCode === "IN" ? [...BASE_TEMPLATE_HEADERS, ...IN_DEDICATED_HEADERS] : BASE_TEMPLATE_HEADERS)
    .map((h) => (h === "CTC" ? ctcHeader(countryCode) : h));
  return [...base, ...countrySpecs(countryCode).map(complianceColumnHeader)];
}

function sampleRowFor(countryCode) {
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
  }
  for (const spec of countrySpecs(countryCode)) {
    const sample = COMPLIANCE_SAMPLE_VALUES[spec.key];
    if (sample) row[complianceColumnHeader(spec)] = sample;
  }
  return row;
}

// One row per template column: whether it's required and what it accepts.
function instructionRowsFor(countryCode) {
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
    else if (base === "Email") accepts = "A valid email address, e.g. name@company.com";
    else if (base === "Employee ID") accepts = `Your own employee ID - up to ${EMPLOYEE_CODE_MAX_LENGTH} letters, digits and - _ / . Leave blank and the system creates one. An ID that matches an existing employee skips that row`;
    else if (base === "Account Holder Name") accepts = `Name on the salary account, up to ${BANK_TEXT_MAX_LENGTH} characters`;
    else if (base === "Bank Branch") accepts = `The bank's branch, up to ${BANK_TEXT_MAX_LENGTH} characters`;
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

// The template for one country: its own statutory columns, a sample
// employee from that country, and an Instructions sheet.
function downloadTemplate(countryCode) {
  const headers = templateHeadersFor(countryCode);
  const ws = XLSX.utils.json_to_sheet([sampleRowFor(countryCode)], { header: headers });
  applyTextFormat(XLSX, ws, headers, [
    ...TEXT_BASE_HEADINGS,
    ...countrySpecs(countryCode).filter((sp) => sp.type === "text").map(complianceColumnHeader),
  ]);
  ws["!cols"] = headers.map((h) => ({ wch: Math.max(h.length, 18) }));
  const help = XLSX.utils.json_to_sheet(instructionRowsFor(countryCode), { header: ["Column", "Required", "Accepted values", "Also accepted headings"] });
  help["!cols"] = [{ wch: 60 }, { wch: 10 }, { wch: 70 }];
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, `${countryCode} employees`);
  XLSX.utils.book_append_sheet(wb, help, "Instructions");
  XLSX.writeFile(wb, `employee_import_template_${countryCode}.xlsx`);
}

// normalized heading -> employee field (template headings + accepted
// alternatives; see employeeImportHeaders.js).
const NORMALIZED_FIELD_LOOKUP = buildFieldLookup(Object.fromEntries(
  Object.values(COLUMN_MAP).map((field) => [field, [
    ...Object.entries(COLUMN_MAP).filter(([, f]) => f === field).map(([h]) => h),
    ...acceptedHeadings(field),
  ]]),
));

// Statutory columns of OTHER countries, to recognise a row that belongs to
// another country. Labels shared by several countries (IBAN, BIC, Account
// number...) are always resolved within the imported country first (see
// toRowObject), so a shared label never makes a row look foreign.
const COMPLIANCE_HEADER_LOOKUP = (() => {
  const lookup = {};
  for (const spec of COMPLIANCE_SPECS) {
    lookup[normalizeHeader(spec.label)] = spec;
  }
  return lookup;
})();

function normalizeCountryCode(value) {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  const match = COUNTRIES.find(
    (c) => c.code.toLowerCase() === raw.toLowerCase() || c.name.toLowerCase() === raw.toLowerCase()
  );
  // "GB" (ISO) is spelled "UK" on employee records.
  return match ? match.code : toEmployeeCountryCode(raw);
}

// Matches an uploaded value against an allowed list case/whitespace-
// insensitively and snaps it to the list's canonical casing (e.g. the
// template's "Full-time" vs. a user typing "Full-Time") — returns the
// original (untouched) value when nothing matches, so validateRow() can
// still flag it and show the user exactly what they entered.
function normalizeAgainstAllowedList(value, allowedList) {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  const match = allowedList.find((allowed) => allowed.toLowerCase() === raw.toLowerCase());
  return match || raw;
}

// What a column fills: "field:<name>" (an employee field), "spec:<key>"
// (this country's statutory column), "foreign:<CC>:<key>" (another
// country's statutory column - the row is flagged) or "" (not used).
function autoTarget(header, ownCompliance) {
  const normalized = normalizeHeader(header);
  if (ownCompliance[normalized]) return `spec:${ownCompliance[normalized].key}`;
  const field = NORMALIZED_FIELD_LOOKUP[normalized];
  if (field) return `field:${field}`;
  const spec = COMPLIANCE_HEADER_LOOKUP[normalized];
  return spec ? `foreign:${spec.country}:${spec.key}` : "";
}

// Choices made in the column step, remembered per country in this browser
// only (a convenience; nothing breaks when storage is unavailable).
const REMEMBER_KEY = (country) => `zp.employeeImport.columns.${country}`;
function loadRemembered(country) {
  try { return JSON.parse(window.localStorage.getItem(REMEMBER_KEY(country)) || "{}") || {}; } catch { return {}; }
}
function saveRemembered(country, choices) {
  try { window.localStorage.setItem(REMEMBER_KEY(country), JSON.stringify({ ...loadRemembered(country), ...choices })); } catch { /* storage off */ }
}

function columnIssues(mapping) {
  const used = Object.values(mapping);
  const missingFields = REQUIRED_FIELDS.filter((f) => !used.includes(`field:${f}`));
  const missingRequired = missingFields.map((f) => FIELD_LABELS[f]);
  const byTarget = {};
  for (const [header, target] of Object.entries(mapping)) {
    if (target) (byTarget[target] = byTarget[target] || []).push(header);
  }
  const duplicates = Object.entries(byTarget).filter(([, headers]) => headers.length > 1)
    .map(([target, headers]) => ({ label: targetLabel(target), headers }));
  return { missingRequired, missingFields, duplicates };
}

function targetLabel(target) {
  if (target.startsWith("field:")) return FIELD_LABELS[target.slice(6)] || target.slice(6);
  const [kind, a, b] = target.split(":");
  if (kind === "spec") return target.slice(5);
  if (kind === "foreign") return `${COMPLIANCE_SPECS.find((sp) => sp.country === a && sp.key === b)?.label || b} (${a})`;
  return target;
}

function toRowObject(rawRow, importCountry, mapping) {
  const row = {};
  const filledSpecs = [];
  const own = countrySpecs(importCountry);
  for (const [rawHeader, rawValue] of Object.entries(rawRow)) {
    const target = mapping[rawHeader] || "";
    if (target.startsWith("field:")) {
      row[target.slice(6)] = rawValue ?? "";
      continue;
    }
    if (String(rawValue ?? "").trim() === "") continue;
    if (target.startsWith("spec:")) {
      const spec = own.find((sp) => sp.key === target.slice(5));
      if (spec) filledSpecs.push([spec, rawValue]);
    } else if (target.startsWith("foreign:")) {
      const [, cc, key] = target.split(":");
      const spec = COMPLIANCE_SPECS.find((sp) => sp.country === cc && sp.key === key);
      if (spec) filledSpecs.push([spec, rawValue]);
    }
  }
  for (const field of Object.values(COLUMN_MAP)) {
    if (!(field in row)) row[field] = "";
  }

  // Email is compared and stored trimmed + lowercased (as the server does);
  // a phone typed as a number cell arrives as a number — read it as text.
  row.email = String(row.email ?? "").trim().toLowerCase();
  row.phone = String(row.phone ?? "").trim();
  row.dateOfJoining = normalizeDateValue(row.dateOfJoining, importCountry);
  // Department is free text — the uploaded value is used as-is (no whitelist).
  row.department = row.department || DEPARTMENTS[0];
  // "FT" / "Permanent" -> Full-time, "Resigned" -> Inactive, ... (employeeImportValues.js)
  row.employmentType = normalizeAgainstAllowedList(normalizeEmploymentType(row.employmentType), EMPLOYMENT_TYPES) || EMPLOYMENT_TYPES[0];
  row.status = normalizeAgainstAllowedList(normalizeStatus(row.status), EMPLOYEE_STATUSES) || "Active";
  // A blank Country is the import's country; one naming another country is
  // flagged by validateRow (each country is imported separately).
  row.countryCode = normalizeCountryCode(row.countryCode) || importCountry || "";
  row.bankName = row.bankName ? String(row.bankName).trim() : "";
  const damaged = [];
  if (excelDamagedNumber(row.bankAccountNumber)) damaged.push("Bank account number");
  // "322-121-169-930" -> "322121169930", as the server stores it.
  row.bankAccountNumber = accountKey(row.bankAccountNumber);
  row.accountHolderName = String(row.accountHolderName ?? "").trim();
  row.bankBranch = String(row.bankBranch ?? "").trim();
  // A number cell (1001) is read as text, as the server does.
  row.employeeCode = String(row.employeeCode ?? "").trim();
  // "12,00,000", "₹12,00,000/-", "12 lakh", "85k" -> a number; unreadable text stays as typed.
  row.ctc = row.ctc === "" ? "" : parseAmount(row.ctc);

  // PAN/IFSC/UAN are India's dedicated columns — clearing them for every
  // other jurisdiction mirrors EmployeeForm's handleSubmit so a row that
  // switches country away from India never carries stray Indian identifiers.
  const isIndia = row.countryCode === "IN";
  // "NA", "N/A", "Nil", "-" mean "no PAN" (PAN is optional), not a PAN.
  row.panNumber = isIndia && row.panNumber && !PAN_PLACEHOLDER_RE.test(String(row.panNumber).trim())
    ? String(row.panNumber).toUpperCase().trim() : "";
  row.ifscCode = isIndia && row.ifscCode ? String(row.ifscCode).toUpperCase().trim() : "";
  row.uan = isIndia ? row.uan : "";
  // Statutory columns belong to one country; another country's filled-in
  // columns mean the row (or file) is for that country, not this import.
  row.complianceFields = {};
  row.foreignColumns = [];
  for (const [spec, value] of filledSpecs) {
    if (excelDamagedNumber(value)) damaged.push(spec.label);
    if (spec.country === row.countryCode) row.complianceFields[spec.key] = value;
    else row.foreignColumns.push(spec);
  }
  // "No" -> "false", "Non-exempt" -> "Non-Exempt", "N/A" -> dropped, …
  row.complianceFields = normalizeComplianceFields(row.countryCode, row.complianceFields);
  row._excelDamaged = damaged;
  return row;
}

// True when the entitlement list has loaded and the row's (otherwise valid)
// country isn't one of the org's ACTIVE entitled countries — the server
// would reject it with a plan-limit block, so it is flagged before upload.
function isRowCountryNotEntitled(row, entitlement) {
  return (
    entitlement.loaded &&
    COUNTRIES.some((c) => c.code === row.countryCode) &&
    !entitlement.isEntitled(row.countryCode)
  );
}

function validateRow(row, entitlement, importCountry) {
  const errors = [];
  if (importCountry && row.countryCode && row.countryCode !== importCountry) {
    errors.push(
      `This row is for ${countryName(row.countryCode)} (${row.countryCode}), but you are importing ${countryName(importCountry)} employees — import it separately with the ${row.countryCode} template`
    );
    return errors;
  }
  if (row.foreignColumns?.length > 0) {
    const other = row.foreignColumns[0].country;
    errors.push(
      `Has ${countryName(other)} columns filled in (${row.foreignColumns.map((sp) => sp.label).slice(0, 3).join(", ")}) — this looks like a ${other} employee. Use the ${countryName(importCountry)} template, or import ${other} employees separately`
    );
    return errors;
  }
  if (!String(row.name || "").trim()) errors.push("Employee name is required");
  if (!String(row.email || "").trim()) errors.push("Email is required");
  else if (emailError(row.email)) errors.push(emailError(row.email));
  if (phoneError(row.phone)) errors.push(phoneError(row.phone));
  if (!String(row.designation || "").trim()) errors.push("Designation is required");
  const codeProblem = employeeCodeError(row.employeeCode);
  if (codeProblem) errors.push(codeProblem);
  if (row.accountHolderName.length > BANK_TEXT_MAX_LENGTH) errors.push(`Account holder name is longer than ${BANK_TEXT_MAX_LENGTH} characters`);
  if (row.bankBranch.length > BANK_TEXT_MAX_LENGTH) errors.push(`Bank branch is longer than ${BANK_TEXT_MAX_LENGTH} characters`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(row.dateOfJoining || "")) {
    errors.push(row.dateOfJoining ? `Date of joining "${row.dateOfJoining}" was not understood — e.g. 2026-01-15 or 15/01/2026` : "Date of joining is missing or invalid");
  }
  if (typeof row.ctc !== "number" || !(row.ctc > 0)) {
    errors.push(row.ctc === "" ? "CTC must be a positive number" : `CTC "${row.ctc}" is not a number — e.g. 1200000, 12,00,000 or 12 lakh`);
  }
  if (!row.countryCode) {
    errors.push("Country is required — it decides which country's payroll engine calculates this employee");
  } else if (!COUNTRIES.some((c) => c.code === row.countryCode)) {
    errors.push(`Country "${row.countryCode}" has no payroll engine — must be exactly one of: ${COUNTRIES.map((c) => c.code).join(", ")}`);
  } else if (isRowCountryNotEntitled(row, entitlement)) {
    errors.push(
      entitlement.entitledEmployeeCodes.length > 0
        ? `Country "${row.countryCode}" is not included in your plan — your organization can add employees in: ${entitlement.entitledEmployeeCodes.join(", ")}`
        : `Country "${row.countryCode}" is not included in your plan — your organization has no active countries yet`
    );
  }
  if (row.countryCode === "IN" && row.panNumber && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(row.panNumber)) {
    errors.push("PAN format looks incorrect (e.g. ABCDE1234F)");
  }
  if (row.countryCode === "IN" && row.ifscCode && !IFSC_RE.test(row.ifscCode)) {
    errors.push(`IFSC '${row.ifscCode}' looks incorrect - it is 11 characters: 4 letters, a zero, then 6 letters or digits (e.g. HDFC0001234). Check for a letter O typed instead of the zero`);
  }
  for (const label of row._excelDamaged || []) {
    errors.push(`${label} has 16 or more digits and Excel saved it as a number, which keeps only 15 - the last digits are lost. Format the column as Text, retype the number and upload again`);
  }
  if (!EMPLOYMENT_TYPES.includes(row.employmentType)) {
    errors.push(`Employment type "${row.employmentType || "(blank)"}" is not valid — must be exactly one of: ${EMPLOYMENT_TYPES.join(", ")}`);
  }
  if (!EMPLOYEE_STATUSES.includes(row.status)) {
    errors.push(`Status "${row.status || "(blank)"}" is not valid — must be exactly one of: ${EMPLOYEE_STATUSES.join(", ")}`);
  }
  // Jurisdiction-specific compliance fields (SSN, NINO, IBAN, sort code,
  // student loan plan, etc.) — mirrored here by countryFieldSpecs.js's
  // validateComplianceFields() from employee_validation.py so the preview
  // shows the exact causes before upload; the server re-validates anyway.
  errors.push(...validateComplianceFields(row.countryCode, row.complianceFields));
  return errors;
}

// Each employee's email and national ID must be unique: a second row with the
// same value would be refused by the server ("already exists") after the
// first one is created. Flag it in the preview instead, naming the row it
// repeats. Emails already on file are flagged too. (National IDs come back
// masked from the API, so only the server can check those against existing
// employees.)
function flagDuplicates(rows, existingEmails, existingAccounts = new Set()) {
  const idKey = (v) => String(v ?? "").replace(/[\s-]/g, "").toUpperCase();
  const seenEmail = new Map();
  const seenId = new Map();
  const seenCode = new Map();
  const seenAccount = new Map();
  rows.forEach(({ row, errors, sheetRow }, i) => {
    if (row._existingId) return;
    const rowLabel = `row ${sheetRow ?? i + 2}${row.name ? ` (${row.name})` : ""}`;
    const code = String(row.employeeCode || "").toUpperCase();
    if (code) {
      if (seenCode.has(code)) errors.push(`Same Employee ID as ${seenCode.get(code)} — every employee needs their own ID`);
      else seenCode.set(code, rowLabel);
    }
    // One bank account per employee: a copy-pasted account sends salary to the wrong person.
    const account = accountKey(row.bankAccountNumber);
    if (account) {
      if (seenAccount.has(account)) errors.push(`Same bank account as ${seenAccount.get(account)} — each employee needs their own account`);
      else if (existingAccounts.has(account)) errors.push(`Another employee already has bank account ending ${account.slice(-4)}`);
      else seenAccount.set(account, rowLabel);
    }
    const email = String(row.email || "").trim().toLowerCase();
    if (email) {
      if (seenEmail.has(email)) errors.push(`Same email as ${seenEmail.get(email)} — every employee needs their own email`);
      else if (existingEmails.has(email)) errors.push(`An employee with this email already exists`);
      else seenEmail.set(email, rowLabel);
    }
    const idField = row.countryCode === "IN" ? "panNumber" : DUPLICATE_ID_FIELDS[row.countryCode];
    const idValue = idField === "panNumber" ? row.panNumber : row.complianceFields?.[idField];
    const key = idKey(idValue);
    if (idField && key && !key.includes("*")) {
      const label = COUNTRY_FIELD_SPECS[row.countryCode]?.find((sp) => sp.key === idField)?.label || (idField === "panNumber" ? "PAN" : idField);
      const scoped = `${row.countryCode}:${key}`;
      if (seenId.has(scoped)) {
        errors.push(`Same ${label} as ${seenId.get(scoped)} — each employee needs their own ${label} (a placeholder like ${idValue} can only be used once)`);
      } else {
        seenId.set(scoped, rowLabel);
      }
    }
  });
  return rows;
}

export default function EmployeeBulkImportModal({ onClose, onImported, defaultCountryCode, existingEmployees = [] }) {
  const entitlement = useEntitledCountries();
  const primaryCountry = entitlement.primaryEmployeeCode || toEmployeeCountryCode(defaultCountryCode) || "";
  // The countries this org can import into (its ACTIVE plan countries),
  // primary first; before the list loads, just the primary country.
  const countryChoices = (() => {
    const codes = entitlement.loaded && entitlement.entitledEmployeeCodes.length > 0
      ? entitlement.entitledEmployeeCodes
      : [primaryCountry].filter(Boolean);
    const known = codes.filter((code) => COUNTRIES.some((c) => c.code === code));
    return [...new Set(known)].sort((a, b) => (a === primaryCountry ? -1 : b === primaryCountry ? 1 : 0));
  })();
  const [chosenCountry, setChosenCountry] = useState("");
  const importCountry = countryChoices.includes(chosenCountry) ? chosenCountry : countryChoices[0] || "";
  const importCountryName = countryName(importCountry);
  const fileInputRef = useRef(null);
  const [fileName, setFileName] = useState("");
  const [parsedRows, setParsedRows] = useState([]);
  const [parseError, setParseError] = useState("");
  const [planError, setPlanError] = useState(null);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState(null);
  // Column step (Phase 3): the sheet's rows, its columns and what each fills.
  const [rawRows, setRawRows] = useState([]);
  const [mapping, setMapping] = useState({});
  const [how, setHow] = useState({});
  const [step, setStep] = useState(null);           // null | "columns" | "preview"
  // Where the employees are in the workbook: every sheet as rows of cells,
  // the sheet + heading row being read, and each employee row's sheet row number.
  const [sheets, setSheets] = useState([]);
  const [sheetChoice, setSheetChoice] = useState(null); // { name, headerIndex }
  const [rawRowNumbers, setRawRowNumbers] = useState([]);
  const [skippedTotals, setSkippedTotals] = useState(0);
  // Hidden / filtered rows (often leavers) are skipped unless the admin includes them.
  const [skippedHidden, setSkippedHidden] = useState(0);
  const [includeHidden, setIncludeHidden] = useState(false);

  const validCount = parsedRows.filter((r) => r.errors.length === 0 && !r.row._existingId).length;
  const existingCount = parsedRows.filter((r) => r.row._existingId).length;
  const invalidCount = parsedRows.length - validCount - existingCount;

  function handleFileChange(e) {
    const file = e.target.files?.[0];
    if (!file) return;

    setFileName(file.name);
    setParseError("");
    setParsedRows([]);
    setStep(null);
    setResult(null);

    const typeProblem = fileTypeError(file.name, file.size);
    if (typeProblem) { setParseError(typeProblem); return; }

    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        const data = new Uint8Array(evt.target.result);
        // cellStyles: needed for SheetJS to report hidden / filtered rows.
        const workbook = XLSX.read(data, { type: "array", cellDates: true, cellStyles: true });
        if (!workbook.SheetNames.length) throw new Error("The file doesn't contain any sheets.");
        // Every sheet as rows of cells (blank rows kept, so row numbers match
        // the sheet). A hidden sheet is only read when chosen by hand.
        const sheetFlags = workbook.Workbook?.Sheets || [];
        const list = workbook.SheetNames.map((name, i) => {
          const sheet = workbook.Sheets[name];
          const ref = sheet?.["!ref"];
          return {
            name,
            hidden: !!sheetFlags[i]?.Hidden,
            firstRow: ref ? XLSX.utils.decode_range(ref).s.r + 1 : 1,
            hiddenRows: sheet ? hiddenRowIndexes(sheet, XLSX) : new Set(),
            aoa: sheet ? XLSX.utils.sheet_to_json(sheet, { header: 1, defval: "", blankrows: true, raw: true }) : [],
          };
        });
        setSheets(list);
        setIncludeHidden(false);
        // The employees may be on any sheet, under title rows: read the sheet
        // and heading row with the most recognised headings.
        const pick = pickSheet(list, headingScorer());
        readTable(list, pick.name, pick.headerIndex, false);
      } catch (err) {
        setParseError(friendlyReadError(err));
      }
    };
    reader.onerror = () => setParseError("Could not read this file. Please try again.");
    reader.readAsArrayBuffer(file);
  }

  // 1 when a heading is recognised (or was mapped before in this browser).
  function headingScorer() {
    const ownCompliance = complianceLookupFor(importCountry, countrySpecs(importCountry));
    const remembered = loadRemembered(importCountry);
    return (text) => (autoTarget(text, ownCompliance) || remembered[normalizeHeader(text)] ? 1 : 0);
  }

  // Reads the table under heading row `headerIndex` of sheet `name` and
  // matches its columns. headerIndex -1 = no heading row found yet.
  function readTable(list, name, headerIndex, withHidden = includeHidden) {
    const sheet = list.find((x) => x.name === name);
    setSheetChoice({ name, headerIndex });
    setParseError("");
    setParsedRows([]);
    const table = sheet && headerIndex >= 0
      ? tableFromHeaderRow(sheet.aoa, headerIndex, sheet.firstRow, { hiddenRows: sheet.hiddenRows, includeHidden: withHidden })
      : { headers: [], rows: [], rowNumbers: [], skippedTotals: 0, skippedHidden: 0 };
    const { headers } = table;
    const tooMany = rowCountError(table.rows.length);
    if (tooMany) { setParseError(tooMany); setStep(null); return; }

    // Every heading is listed; columns without a heading are ignored.
    const ownCompliance = complianceLookupFor(importCountry, countrySpecs(importCountry));
    const remembered = loadRemembered(importCountry);
    const nextMapping = {};
    const nextHow = {};
    for (const header of headers) {
      const auto = autoTarget(header, ownCompliance);
      const key = normalizeHeader(header);
      if (!auto && key in remembered) {
        nextMapping[header] = remembered[key];
        nextHow[header] = "remembered";
      } else if (!auto && isIgnoredHeading(header)) {
        // A serial-number column ("S.No."): not used, and needs no answer.
        nextMapping[header] = "";
        nextHow[header] = "ignored";
      } else {
        nextMapping[header] = auto;
        nextHow[header] = auto ? "auto" : "none";
      }
    }
    setRawRows(table.rows);
    setRawRowNumbers(table.rowNumbers);
    setSkippedTotals(table.skippedTotals);
    setSkippedHidden(table.skippedHidden);
    setMapping(nextMapping);
    setHow(nextHow);
    const issues = columnIssues(nextMapping);
    const unanswered = headers.some((x) => !nextMapping[x] && nextHow[x] !== "remembered" && nextHow[x] !== "ignored");
    if (!headers.length || !table.rows.length || issues.missingRequired.length || issues.duplicates.length || unanswered) {
      setStep("columns");
    } else {
      buildPreview(table.rows, nextMapping, table.rowNumbers);
    }
  }

  // Hidden rows in or out: the same sheet and heading row, read again.
  function toggleHidden(checked) {
    setIncludeHidden(checked);
    readTable(sheets, sheetChoice.name, sheetChoice.headerIndex, checked);
  }

  // Another sheet: find its heading row again.
  function chooseSheet(name) {
    const sheet = sheets.find((x) => x.name === name);
    readTable(sheets, name, sheet ? findHeaderRow(sheet.aoa, headingScorer()).index : -1);
  }

  // Rows -> checked preview. An Employee ID that matches an existing
  // employee marks the row as already imported (skipped); any other ID
  // becomes the new employee's code; a blank one is generated by the server.
  function buildPreview(sheetRows, columnMapping, rowNumbers = rawRowNumbers) {
    const existingCodes = new Set(existingEmployees.map((e) => String(e.employeeCode || "").trim().toUpperCase()).filter(Boolean));
    const rows = sheetRows.map((rawRow, i) => {
      const row = toRowObject(rawRow, importCountry, columnMapping);
      if (row.employeeCode && existingCodes.has(row.employeeCode.toUpperCase())) {
        row._existingId = row.employeeCode;
      }
      const errors = row._existingId ? [] : validateRow(row, entitlement, importCountry);
      return { row, errors, sheetRow: rowNumbers[i] };
    });
    const existingEmails = new Set(existingEmployees.map((e) => String(e.email || "").trim().toLowerCase()).filter(Boolean));
    // Masked accounts ("****1234", shown to roles without bank access) can't be compared here; the server checks them.
    const existingAccounts = new Set(existingEmployees.map((e) => accountKey(e.bankAccountNumber)).filter((a) => a && !/[*•]/.test(a)));
    setParsedRows(flagDuplicates(rows, existingEmails, existingAccounts));
    setStep("preview");
  }

  function changeColumn(header, target) {
    setMapping((m) => ({ ...m, [header]: target }));
    setHow((h) => ({ ...h, [header]: "manual" }));
  }

  function continueToPreview() {
    const choices = {};
    for (const [header, way] of Object.entries(how)) {
      if (way === "manual" || way === "remembered") choices[normalizeHeader(header)] = mapping[header] || "";
    }
    saveRemembered(importCountry, choices);
    buildPreview(rawRows, mapping);
  }

  // The column step's dropdown: employee fields, then this country's
  // statutory columns (plus any other country's column already detected).
  const ownSpecs = countrySpecs(importCountry);
  const columnOptions = [
    ...Object.keys(FIELD_LABELS)
      .filter((f) => importCountry === "IN" || !INDIA_ONLY_FIELDS.includes(f))
      .map((f) => ({ value: `field:${f}`, label: `${FIELD_LABELS[f]}${REQUIRED_FIELDS.includes(f) ? " *" : ""}`, group: "Employee" })),
    ...ownSpecs.map((sp) => ({ value: `spec:${sp.key}`, label: sp.label, group: `${importCountryName} statutory` })),
    ...[...new Set(Object.values(mapping).filter((t) => t.startsWith("foreign:")))]
      .map((t) => ({ value: t, label: `${targetLabel(t)} — another country`, group: "Other countries" })),
  ];
  const columnRows = Object.keys(mapping).map((header) => {
    const target = mapping[header] || "";
    const sample = rawRows.find((r) => String(r[header] ?? "").trim() !== "")?.[header] ?? "";
    let suggestion = null;
    if (!target && how[header] !== "ignored") {
      const s = suggestField(header);
      if (s && (importCountry === "IN" || !INDIA_ONLY_FIELDS.includes(s.field))) {
        suggestion = { value: `field:${s.field}`, label: FIELD_LABELS[s.field] };
      }
    }
    return { header, target, how: how[header], sample: sample instanceof Date ? normalizeDateValue(sample, importCountry) : sample, suggestion };
  });
  // Why the sheet gave nothing to import yet (shown instead of an empty table).
  const currentSheet = sheets.find((x) => x.name === sheetChoice?.name);
  const tableProblem = !sheetChoice ? ""
    : sheetChoice.headerIndex < 0 || Object.keys(mapping).length === 0
      ? `No column headings found on sheet “${sheetChoice.name}”. Choose the sheet and the row that holds the headings (Employee Name, Email, ...).`
      : rawRows.length === 0
        ? `No employee rows found under the headings on row ${(currentSheet?.firstRow || 1) + sheetChoice.headerIndex} of sheet “${sheetChoice.name}”.`
        : "";
  const issues = columnIssues(mapping);
  // Headings that fill nothing yet (serial-number columns left out): what a
  // missing required field could still be mapped from.
  const unusedHeaders = Object.keys(mapping).filter((x) => !mapping[x] && how[x] !== "ignored");
  const issuesForUi = {
    missingRequired: issues.missingRequired,
    // One line per missing required field: why, and what to do.
    missingHints: issues.missingFields.map((f) => ({ label: FIELD_LABELS[f], hint: missingColumnHint(f, unusedHeaders) })),
    duplicates: issues.duplicates.map((d) => ({ ...d, label: d.label in FIELD_LABELS ? d.label
      : (ownSpecs.find((sp) => sp.key === d.label)?.label || d.label) })),
  };

  async function handleImport() {
    const rowsToImport = parsedRows.filter((r) => r.errors.length === 0 && !r.row._existingId).map((r) => {
      // eslint-disable-next-line no-unused-vars
      const { _existingId, foreignColumns, _excelDamaged, ...rest } = r.row;
      return rest;
    });
    if (rowsToImport.length === 0) return;

    setImporting(true);
    setParseError("");
    setPlanError(null);
    try {
      const payload = rowsToImport.map((row) => ({
        ...row,
        panNumber: row.panNumber || "",
      }));
      const response = await bulkCreateEmployees(payload, importCountry);
      // response.created is a COUNT; the actual created employee records
      // (needed to add them to the list instantly, without waiting for a
      // refetch) are under response.employees.
      const createdEmployees = response?.employees || [];
      const failed = response?.failed || [];
      setResult({ importedCount: response?.created ?? createdEmployees.length, skippedCount: existingCount, failed });
      if (createdEmployees.length > 0) onImported?.(createdEmployees);
    } catch (err) {
      // No plan / plan-limit refusals get the "Choose a plan" link.
      if (isPlanLimitError(err)) setPlanError(err);
      else setParseError(err.message || "Import failed. No employees were added. Please try again.");
    } finally {
      setImporting(false);
    }
  }

  function clearWorkbook() {
    setSheets([]);
    setSheetChoice(null);
    setRawRowNumbers([]);
    setSkippedTotals(0);
    setSkippedHidden(0);
    setIncludeHidden(false);
  }

  function handleReupload() {
    setFileName("");
    setParsedRows([]);
    setRawRows([]);
    clearWorkbook();
    setMapping({});
    setStep(null);
    setParseError("");
    setPlanError(null);
    setResult(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
      fileInputRef.current.click();
    }
  }

  function reset() {
    setFileName("");
    setParsedRows([]);
    setRawRows([]);
    clearWorkbook();
    setMapping({});
    setStep(null);
    setParseError("");
    setPlanError(null);
    setResult(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  // A parsed file belongs to the country it was checked against — switching
  // country asks for the file again.
  function chooseCountry(code) {
    if (code === importCountry) return;
    setChosenCountry(code);
    reset();
  }

  function handleDragOver(e) {
    e.preventDefault();
    e.stopPropagation();
  }

  function handleDrop(e) {
    e.preventDefault();
    e.stopPropagation();
    const file = e.dataTransfer?.files?.[0];
    if (file) {
      if (fileInputRef.current) {
        const dt = new DataTransfer();
        dt.items.add(file);
        fileInputRef.current.files = dt.files;
      }
      handleFileChange({ target: { files: [file] } });
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/40 backdrop-blur-sm px-4" onClick={onClose}>
      <div
        className="max-h-[90vh] w-full max-w-3xl overflow-y-auto bg-surface rounded-[18px] shadow-[0_24px_48px_rgba(0,0,0,0.15)] p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-5 flex items-center justify-between">
          <h2 className="text-[18px] font-extrabold text-foreground">Import employees from Excel</h2>
          <button
            onClick={onClose}
            aria-label="Close"
            className="border border-border bg-surface-muted rounded-[12px] p-2 text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
          >
            <X size={15} />
          </button>
        </div>

        {result ? (
          <div>
            <div className="flex items-center gap-3 rounded-[12px] bg-primary/10 px-4 py-3.5 text-[13px] font-semibold text-primary border border-primary/20">
              <CheckCircle size={18} />
              {`Successfully imported ${result.importedCount} new ${importCountryName} employee${result.importedCount === 1 ? "" : "s"}.`}
              {result.skippedCount > 0 && (
                <span className="ml-1.5 text-info">Skipped {result.skippedCount} existing.</span>
              )}
            </div>

            {result.failed.length > 0 && (
              <div className="mt-4">
                <p className="mb-2 text-[13px] font-semibold text-error">
                  <AlertCircle size={14} className="inline mr-1 -mt-0.5" />
                  {result.failed.length} row{result.failed.length === 1 ? "" : "s"} could not be imported:
                </p>
                <div className="max-h-56 overflow-auto rounded-[12px] border border-error/20 bg-error/10">
                  <table className="w-full text-[13px]">
                    <thead className="sticky top-0 bg-error-light">
                      <tr className="text-left text-[12px] uppercase tracking-wide text-error">
                        <th className="px-4 py-2 font-bold">Row</th>
                        <th className="px-4 py-2 font-bold">Name</th>
                        <th className="px-4 py-2 font-bold">Email</th>
                        <th className="px-4 py-2 font-bold">Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.failed.map((f, i) => (
                        <tr key={i} className="border-t border-error/15 text-error text-error">
                          <td className="px-4 py-2 font-mono text-[12px]">{i + 1}</td>
                          <td className="px-4 py-2">{f.row?.name || "—"}</td>
                          <td className="px-4 py-2">{f.row?.email || "—"}</td>
                          <td className="px-4 py-2">
                            {isPlanLimitError(f) ? <PlanLimitMessage compact message={f.reason} trace={f.trace} /> : f.reason}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="mt-2 text-[12px] text-foreground-muted">
                  Fix these rows in your sheet and click &quot;Import another file&quot; to re-upload. Rows that were already imported
                  will come back as &quot;already exists&quot; — that&apos;s expected, just leave them in the sheet.
                </p>
              </div>
            )}

            <div className="mt-6 flex justify-end gap-3">
              <button
                onClick={reset}
                className="border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
              >
                Import another file
              </button>
              <button
                onClick={onClose}
                className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)]"
              >
                Done
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="mb-4">
              <label htmlFor="import-country" className="mb-2 block text-[13px] font-bold text-foreground">1. Country template — which country are these employees paid in?</label>
              {countryChoices.length === 0 ? (
                <p className="text-[13px] text-foreground-muted">
                  {entitlement.loaded ? "Your organization has no active countries yet — add one under Compliance → Countries." : "Loading your countries…"}
                </p>
              ) : (
                <select
                  id="import-country"
                  aria-label="Import country"
                  value={importCountry}
                  onChange={(e) => chooseCountry(e.target.value)}
                  className="w-full sm:w-96 rounded-[12px] border border-border bg-surface px-3.5 py-2.5 text-[13px] text-foreground focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
                >
                  {countryChoices.map((code) => (
                    <option key={code} value={code}>
                      {countryName(code)} ({code}{currencyCode(code) ? ` · ${currencyCode(code)}` : ""}){code === primaryCountry ? " — primary" : ""}
                    </option>
                  ))}
                </select>
              )}
              <p className="mt-2 text-[12px] text-foreground-muted">
                Only the countries selected in Compliance → Countries are listed. Each country is imported separately with its own template — its payroll engine, statutory fields and currency differ.
              </p>
            </div>

            <div
              className="border-2 border-dashed border-border rounded-[18px] p-8 text-center transition-all duration-200 hover:border-primary hover:bg-primary/5"
              onDragOver={handleDragOver}
              onDrop={handleDrop}
            >
              <Upload size={36} className="mx-auto mb-3 text-primary" />
              <p className="text-[13px] text-foreground-muted mb-4">
                {importCountry
                  ? <>2. Upload your <b className="text-foreground">{importCountryName}</b> employees — one per row. Your own column headings are fine; a row whose ID matches an existing employee is skipped.</>
                  : "Choose a country first."}
              </p>
              <div className="flex flex-col items-center gap-3 sm:flex-row sm:justify-center">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={ACCEPT_ATTRIBUTE}
                  disabled={!importCountry}
                  aria-label={`Upload ${importCountryName} employees file`}
                  onChange={handleFileChange}
                  className="block w-full text-[13px] text-foreground-muted file:mr-3 file:rounded-[12px] file:border-0 file:bg-primary file:px-4 file:py-2 file:text-[13px] file:font-bold file:text-white file:cursor-pointer file:transition-all duration-200 hover:file:bg-primary-hover sm:w-auto"
                />
              </div>
              {fileName && (
                <div className="mt-3 inline-flex items-center gap-2 rounded-[10px] bg-surface-muted px-3.5 py-2">
                  <FileSpreadsheet size={14} className="text-primary" />
                  <span className="text-[13px] text-foreground">{fileName}</span>
                </div>
              )}
              <div className="mt-4 pt-4 border-t border-border">
                <p className="text-[11px] text-foreground-muted mb-2">
                  The {importCountryName || "country"} template has {importCountryName || "that country"}&apos;s own statutory columns
                  {currencyCode(importCountry) ? ` and salaries in ${currencyCode(importCountry)}` : ""}; its Instructions sheet lists
                  what each column accepts. Every row is calculated by the {importCountryName || "chosen country"} payroll engine.
                  Excel (.xlsx, .xlsm, .xls), OpenDocument (.ods) or CSV UTF-8 - up to 5 MB and 5,000 employees.
                </p>
                <button
                  type="button"
                  disabled={!importCountry}
                  onClick={() => downloadTemplate(importCountry)}
                  className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-primary hover:text-primary-hover transition-colors duration-200 disabled:opacity-50"
                >
                  <Download size={14} />
                  Download {importCountryName ? `${importCountryName} (${importCountry})` : ""} template
                </button>
              </div>
            </div>

            {planError && <PlanLimitMessage error={planError} className="mt-4" />}

            {parseError && (
              <div className="mt-4 rounded-[12px] bg-error/10 px-4 py-3 text-[13px] text-error border border-error/20">
                {parseError}
              </div>
            )}

            {sheetChoice && (step === "columns" || step === "preview") && (
              <div className="mt-5 flex flex-wrap items-end gap-3 rounded-[14px] border border-border bg-surface-muted/50 px-3 py-2.5" aria-label="Where the employees are">
                <label className="flex flex-col gap-1 text-[11px] font-semibold text-foreground-muted">
                  Sheet
                  <select aria-label="Sheet" value={sheetChoice.name} onChange={(e) => chooseSheet(e.target.value)}
                    className="rounded-[10px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:border-primary focus:outline-none">
                    {sheets.map((x) => (
                      <option key={x.name} value={x.name}>{x.name}{x.hidden ? " (hidden)" : ""}</option>
                    ))}
                  </select>
                </label>
                <label className="flex min-w-0 flex-1 flex-col gap-1 text-[11px] font-semibold text-foreground-muted">
                  Headings on row
                  <select aria-label="Headings on row" value={sheetChoice.headerIndex}
                    onChange={(e) => readTable(sheets, sheetChoice.name, Number(e.target.value))}
                    className="w-full rounded-[10px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:border-primary focus:outline-none">
                    {sheetChoice.headerIndex < 0 && <option value={-1}>Choose the row with the headings</option>}
                    {(currentSheet?.aoa || []).slice(0, HEADER_SCAN_ROWS).map((cells, i) => (
                      <option key={i} value={i}>Row {(currentSheet?.firstRow || 1) + i}: {rowPreview(cells)}</option>
                    ))}
                  </select>
                </label>
                <p className="w-full text-[11px] text-foreground-muted">
                  {rawRows.length} employee row{rawRows.length === 1 ? "" : "s"} found under the headings
                  {skippedTotals > 0 ? ` · ${skippedTotals} total row${skippedTotals === 1 ? "" : "s"} skipped` : ""}
                  {skippedHidden > 0 ? ` · ${skippedHidden} hidden row${skippedHidden === 1 ? "" : "s"} skipped` : ""}.
                  {" "}Title rows above the headings are ignored.
                </p>
                {(skippedHidden > 0 || includeHidden) && (
                  <label className="flex w-full items-center gap-2 text-[12px] text-foreground">
                    <input type="checkbox" checked={includeHidden} onChange={(e) => toggleHidden(e.target.checked)}
                      aria-label="Include hidden rows" />
                    Include hidden rows
                    <span className="text-[11px] text-foreground-muted">
                      (rows hidden or filtered out in Excel - often employees who have left)
                    </span>
                  </label>
                )}
              </div>
            )}

            {step === "columns" && tableProblem && (
              <div className="mt-3">
                <div className="flex gap-2 rounded-[12px] border border-error/20 bg-error/10 px-3 py-2 text-[12px] text-error" role="alert">
                  <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
                  <span>{tableProblem}</span>
                </div>
                <button type="button" onClick={handleReupload} className="mt-3 text-[13px] font-semibold text-primary hover:text-primary-hover">
                  Upload a different file
                </button>
              </div>
            )}

            {step === "columns" && !tableProblem && (
              <ImportColumnMapping columns={columnRows} options={columnOptions} issues={issuesForUi}
                onChange={changeColumn} onContinue={continueToPreview} onReupload={handleReupload}
                countryName={importCountryName} />
            )}

            {step === "preview" && parsedRows.length > 0 && (
              <div className="mt-5">
                <div className="mb-3 flex items-center justify-between">
                  <p className="text-[13px] text-foreground">
                    <span className="font-bold text-primary">{validCount} ready to import</span>
                    {existingCount > 0 && (
                      <span className="ml-2 text-foreground-muted">· {existingCount} existing (will be skipped)</span>
                    )}
                    {invalidCount > 0 && (
                      <span className="ml-2 text-error">· {invalidCount} with errors</span>
                    )}
                  </p>
                  <div className="flex items-center gap-3">
                    <button
                      type="button"
                      onClick={() => setStep("columns")}
                      className="text-[13px] font-semibold text-primary hover:text-primary-hover transition-colors duration-200"
                    >
                      Check columns
                    </button>
                    <button
                      type="button"
                      onClick={handleReupload}
                      className="text-[13px] font-semibold text-primary hover:text-primary-hover transition-colors duration-200"
                    >
                      Re-upload
                    </button>
                  </div>
                </div>

                <div className="max-h-72 overflow-auto rounded-[18px] border border-border">
                  <table className="min-w-full divide-y divide-border text-[13px]">
                    <thead className="sticky top-0 bg-surface-muted">
                      <tr>
                        <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Name</th>
                        <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Email</th>
                        <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Department</th>
                        <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Country (payroll engine)</th>
                        <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">CTC</th>
                        <th className="px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {parsedRows.map(({ row, errors }, i) => (
                        <tr key={i} className={
                          row._existingId ? "bg-info/5"
                          : errors.length > 0 ? "bg-error/5"
                          : "hover:bg-background dark:hover:bg-surface-muted transition-all duration-150"
                        }>
                          <td className="px-3 py-2.5 text-[13px] text-foreground">
                            {row.name}
                            {row._existingId && (
                              <span className="ml-2 inline-flex items-center rounded-full bg-info/10 px-2 py-0.5 text-[10px] font-bold text-info">existing · will be skipped</span>
                            )}
                            {!row._existingId && (
                              <span className="mt-0.5 block text-[11px] text-foreground-muted">
                                {row.employeeCode ? <>Employee ID: <b>{row.employeeCode}</b> (yours)</> : "Employee ID: created by the system"}
                              </span>
                            )}
                            {errors.length > 0 && (
                              <ul className="mt-1 space-y-0.5">
                                {errors.map((e, j) => (
                                  <li key={j} className="text-[11px] text-error">• {e}</li>
                                ))}
                              </ul>
                            )}
                            {!row._existingId && isRowCountryNotEntitled(row, entitlement) && (
                              <Link to={PLAN_SELECTION_ROUTE} className="mt-0.5 inline-block text-[11px] font-bold text-primary hover:text-primary-hover hover:underline">
                                Upgrade plan to add this country →
                              </Link>
                            )}
                          </td>
                          <td className="px-3 py-2.5 text-[13px] text-foreground-muted">{row.email}</td>
                          <td className="px-3 py-2.5 text-[13px] text-foreground-muted">{row.department}</td>
                          <td className="px-3 py-2.5 text-[13px] text-foreground-muted">
                            {row.countryCode ? (
                              <span title="Payroll engine this employee will be calculated with">
                                {COUNTRIES.find((c) => c.code === row.countryCode)?.name || row.countryCode}
                                <span className="ml-1 text-[11px] opacity-70">({row.countryCode})</span>
                              </span>
                            ) : "—"}
                          </td>
                          <td className="px-3 py-2.5 text-[13px] text-foreground-muted">{row.ctc || "—"}</td>
                          <td className="px-3 py-2.5">
                            <span className={`inline-flex items-center rounded-full px-3 py-1 text-[11px] font-bold ${
                              row.status === "Active" ? "bg-primary/10 text-primary" :
                              row.status === "On Leave" ? "bg-warning/10 text-warning" :
                              "bg-error/10 text-error"
                            }`}>
                              {row.status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <div className="mt-6 flex justify-end gap-3 border-t border-border pt-5">
              <button
                onClick={onClose}
                className="border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
              >
                Cancel
              </button>
              <button
                onClick={handleImport}
                disabled={validCount === 0 || importing || step !== "preview"}
                className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-60 disabled:hover:translate-y-0"
              >
                {importing ? "Importing…" : `Import ${validCount || ""} ${importCountryName} employee${validCount === 1 ? "" : "s"}`.replace(/\s+/g, " ")}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
