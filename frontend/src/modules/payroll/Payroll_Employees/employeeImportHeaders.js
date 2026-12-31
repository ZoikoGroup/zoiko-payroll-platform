// Flexible column headings for the employee bulk import.
//
// A company's own HR sheet rarely uses our exact template headings
// ("Emp Name", "Mobile No.", "D.O.J.", "Date_of_Joining", "PAN No",
// "Annual CTC"...). Every heading is cleaned the same way (normalizeHeader)
// and matched against the accepted names below — no fuzzy guessing: a
// heading either equals an accepted name after cleaning or it is not used.
//
// Deliberately NOT accepted (too vague, a wrong match is worse than none):
// "id", "code", "number", "account" on their own, and "salary" / "gross
// salary" for CTC (often a MONTHLY figure — CTC here is annual).

// Words that mean the same in a heading: "PAN No" = "PAN Number" = "PAN #".
const NUMBER_WORDS = new Set(["no", "num", "nbr", "number"]);
// Filler words: "Date of Joining" = "Joining Date"-style variants match below.
const FILLER_WORDS = new Set(["of", "the"]);

export function normalizeHeader(header) {
  const tokens = String(header ?? "")
    .replace(/\(.*?\)/g, " ")          // "CTC (annual, INR)" -> "CTC"; "IBAN (DE)" -> "IBAN"
    .toLowerCase()
    .replace(/#/g, " no ")             // "Emp #" -> "emp no"
    .replace(/&/g, " and ")
    .replace(/[._\-/\\:*?'’"`,;|]+/g, " ")   // "D.O.J." "Date_of_Joining" "E-mail" "A/C" "Name*"
    .split(/\s+/)
    .filter(Boolean)
    .map((t) => (NUMBER_WORDS.has(t) ? "no" : t))
    .filter((t) => !FILLER_WORDS.has(t));
  // "d o j" (from "D.O.J.") -> "doj", "a c no" (from "A/C No") -> "ac no":
  // runs of single letters are joined back into one word.
  const out = [];
  let run = "";
  for (const t of tokens) {
    if (t.length === 1 && /[a-z]/.test(t)) { run += t; continue; }
    if (run) { out.push(run); run = ""; }
    out.push(t);
  }
  if (run) out.push(run);
  return out.join(" ");
}

// Accepted headings per employee field (the template's own heading is
// always accepted too). Keys are the import's internal field names.
export const FIELD_ALIASES = {
  name: [
    "Employee Name", "Name", "Emp Name", "Full Name", "Employee", "Staff Name", "Name of Employee",
    "Employee Full Name",
    "Employee's Name", "Emp Full Name", "Associate Name", "Worker Name", "Member Name", "Resource Name", "Person Name", "Team Member", "Staff",
  ],
  email: [
    "Email", "E-mail", "Email ID", "Email Address", "Mail ID", "Official Email", "Work Email", "Office Email",
    "Official Email ID",
    "Emp Email", "Employee Email", "Employee Email ID", "Company Email", "Corporate Email", "Business Email", "Official Mail", "Official Mail ID", "Work Mail", "E-mail ID",
  ],
  phone: [
    "Phone", "Phone Number", "Mobile", "Mobile No", "Mobile Number", "Contact", "Contact No", "Contact Number",
    "Cell", "Cell Phone",
    "Mobile Phone", "Mob", "Mob No", "Telephone", "Tel", "Tel No", "Cell No", "Cellphone", "WhatsApp No", "Contact Mobile", "Personal Mobile",
  ],
  department: [
    "Department", "Dept", "Division", "Team", "Function",
    "Dept Name", "Department Name", "Division Name", "Team Name", "Function Name", "Business Unit", "BU", "Vertical", "Practice",
  ],
  designation: [
    "Designation", "Job Title", "Title", "Role", "Position", "Job Role",
    "Job Designation", "Designation Name", "Current Designation", "Job Position", "Post", "Role Title", "Occupation",
  ],
  employmentType: [
    "Employment Type", "Emp Type", "Employee Type", "Type of Employment", "Contract Type", "Engagement Type",
    "Employment Category", "Employee Category", "Nature of Employment", "Employment Nature", "Worker Type", "Staff Type", "Job Type", "Hire Type", "Employment Basis",
  ],
  status: [
    "Status", "Employee Status", "Emp Status", "Employment Status",
    "Current Status", "Active Status", "Working Status", "Employee Active Status", "Active/Inactive",
  ],
  // Date of birth (2026-12-24): optional, but several countries need it for age bands and age-based relief.
  dateOfBirth: [
    "Date of Birth (YYYY-MM-DD)", "Date of Birth", "DOB", "D.O.B.", "Birth Date", "Birthdate", "Date Of Birth",
    "Birth Day", "Birthday", "Born On", "Born", "Dt of Birth", "Date of Brith",
  ],
  dateOfJoining: [
    "Date of Joining (YYYY-MM-DD)", "Date of Joining", "Joining Date", "DOJ", "Start Date", "Hire Date",
    "Date Joined", "Joined On",
    "Joining", "Date of Join", "Join Date", "Joined Date", "Joining Dt", "Date of Hire", "Hiring Date", "Hired On", "Employment Start Date", "Commencement Date", "Date of Appointment", "Appointment Date", "Service Start Date", "Onboarding Date",
  ],
  ctc: [
    "CTC", "Annual CTC", "CTC per Annum", "CTC PA", "Cost to Company", "Annual Salary", "Annual Package", "Package",
    "CTC Annual", "Yearly CTC", "CTC Yearly", "Total CTC", "Gross CTC", "CTC in INR", "Annual Gross Salary", "Gross Annual Salary", "Annual Gross", "Yearly Salary", "Salary per Annum", "Salary PA", "Annual Compensation", "Total Annual Compensation", "Annual Remuneration", "Package PA",
  ],
  bankName: [
    "Bank Name", "Bank", "Name of Bank",
    "Salary Bank", "Beneficiary Bank", "Bank Name Salary Account",
  ],
  bankAccountNumber: [
    "Bank Account Number", "Account Number", "Account No", "A/C No", "Bank A/C", "Bank A/C No", "Acct No",
    "Bank Ac No", "Bank Account",
    "Bank Acc No", "Acc No", "Ac No", "Salary Account No", "Salary A/C No", "SB Account No", "Savings Account No", "Beneficiary Account No",
  ],
  accountHolderName: [
    "Account Holder Name", "A/C Holder Name", "A/C Holder", "Account Holder", "Acc Holder Name",
    "Bank Account Holder Name", "Account Name", "Bank Account Name", "Name as per Bank",
    "Name as per Bank Account", "Name in Bank", "Beneficiary Name", "Payee Name",
    // "Holder" makes it the holder's name, not the bank's ("A/C Holder Bank Name" in Indian salary sheets).
    "A/C Holder Bank Name", "Account Holder Bank Name",
  ],
  // "Branch" alone is NOT accepted: in HR sheets it often means the company's office.
  bankBranch: ["Bank Branch", "Bank Branch Name", "Branch Name", "Bank Branch Location", "Branch Location", "Branch City"],
  countryCode: [
    "Country", "Country Code", "Jurisdiction",
    "Country Name", "Work Country", "Country of Employment", "Payroll Country",
  ],
  ifscCode: [
    "IFSC Code", "IFSC", "Bank IFSC", "IFSC No",
    "IFS Code", "Bank IFSC Code", "Branch IFSC",
  ],
  panNumber: [
    "PAN Number", "PAN", "PAN No", "PAN Card", "PAN Card No", "Permanent Account Number",
    "PAN ID", "Employee PAN", "Income Tax PAN", "PAN of Employee",
  ],
  uan: [
    "UAN", "UAN No", "UAN Number", "PF UAN", "Universal Account Number",
    "EPF UAN", "PF UAN No", "UAN ID", "Universal Account No",
  ],
  // India: ANNUAL Basic / HRA only. A plain "Basic" / "Basic Salary" heading is a MONTHLY pay column (MONTHLY_PAY_KEYS)
  // and plain "HRA" is ambiguous, so neither is accepted here.
  basic: ["Annual Basic", "Basic Annual", "Basic per Annum", "Basic PA", "Yearly Basic", "Annual Basic Salary", "Basic Salary per Annum"],
  hra: ["Annual HRA", "HRA Annual", "HRA per Annum", "HRA PA", "Yearly HRA", "Annual House Rent Allowance"],
  // The company's own employee ID: kept as the employee's code; blank ->
  // the platform generates one; an ID that matches an existing employee
  // marks the row as already imported (skipped, never created twice).
  employeeCode: [
    "Employee ID", "ID", "Emp ID", "Emp No", "Emp #", "Employee Code", "Employee No", "Emp Code",
    "Staff ID", "Staff No", "Associate ID", "Personnel No", "Payroll ID", "Payroll No", "Employee Reference", "Emp Ref",
  ],
};

// Extra accepted headings for statutory columns, per country and field key
// (each column's own label is always accepted). Matched only within the
// country being imported, so shared labels (IBAN, BIC...) never collide.
export const COMPLIANCE_ALIASES = {
  IN: {
    esi_number: [
      "ESI No", "ESIC No", "ESIC Number", "ESI IP No", "IP Number", "Insurance Number", "ESI",
      "ESIC IP Number", "ESIC Insurance No", "ESI Insurance No", "Employee ESI No",
    ],
    tax_regime: [
      "Regime", "Income Tax Regime", "IT Regime",
      "Tax Regime Opted", "Regime Opted", "Opted Regime", "Tax Option", "Old/New Regime", "New/Old Regime", "IT Regime Opted",
    ],
    guardian_name: [
      "Guardian", "Guardian Name", "Father Name", "Father's Name", "Fathers Name", "Father / Spouse Name", "Father/Husband Name",
      "Parent / Spouse Name", "Parent Name", "Relation Name", "Relative Name",
    ],
    guardian_relationship: ["Relation", "Relationship", "Guardian Relationship", "Relation Type", "Relationship Type", "Relation with Employee"],
  },
  US: { ssn: ["Social Security Number", "Social Security No"] },
  UK: {
    nino: ["NI Number", "NI No", "National Insurance Number", "National Insurance No"],
    paye_tax_code: ["Tax Code", "PAYE Code"],
    sort_code: ["Sort Code"],
  },
  AU: { tfn: ["Tax File Number"], bsb_code: ["BSB"] },
  CA: { sin: ["Social Insurance Number"] },
  DE: { steuer_id: ["Steuer ID", "Steueridentifikationsnummer", "Tax ID"] },
};

// normalized heading -> field, for the base employee fields. Throws if two
// fields would claim the same heading (a data mistake caught by the tests).
export function buildFieldLookup(aliases = FIELD_ALIASES) {
  const lookup = {};
  for (const [field, names] of Object.entries(aliases)) {
    for (const name of names) {
      const key = normalizeHeader(name);
      if (lookup[key] && lookup[key] !== field) {
        throw new Error(`Heading "${name}" would match both ${lookup[key]} and ${field}`);
      }
      lookup[key] = field;
    }
  }
  return lookup;
}

// normalized heading -> statutory spec, for ONE country's columns.
export function complianceLookupFor(countryCode, specs) {
  const lookup = {};
  const extra = COMPLIANCE_ALIASES[countryCode] || {};
  for (const spec of specs || []) {
    for (const name of [spec.label, ...(extra[spec.key] || [])]) {
      lookup[normalizeHeader(name)] = spec;
    }
  }
  return lookup;
}

// The country a heading names with a trailing "(CC)", as the Employees export writes every statutory column
// ("IBAN (DE)", "Bank account (BR)"): "" when there is none or the code is not one of `knownCodes`. "GB" reads "UK".
export function headingCountry(header, knownCodes) {
  const m = String(header ?? "").match(/\(\s*([A-Za-z]{2})\s*\)\s*$/);
  if (!m) return "";
  const code = m[1].toUpperCase() === "GB" ? "UK" : m[1].toUpperCase();
  return knownCodes && knownCodes.has(code) ? code : "";
}

// What a column fills, for a sheet imported into `importCountry`:
//   "spec:<key>"             this country's statutory column
//   "field:<name>"           an employee field
//   "foreign:<CC>:<key>"     another country's statutory column (a row filling it is flagged)
//   ""                       not recognised
// A heading that names ANOTHER country ("IBAN (DE)" in an India import) is that country's column and never one of this
// country's or the employee's own fields, so the export's "Bank account (BR)" can't claim India's Bank Account Number and the
// IBAN columns of DE / FR / IE ... stay apart. ctx = { importCountry, ownLookup, fieldLookup, foreignLookup, allSpecs }.
export function resolveHeadingTarget(header, ctx) {
  const n = normalizeHeader(header);
  const { importCountry, ownLookup = {}, fieldLookup = {}, foreignLookup = {}, allSpecs = [] } = ctx;
  const cc = headingCountry(header, new Set(allSpecs.map((sp) => sp.country)));
  if (cc && cc !== importCountry) {
    const spec = allSpecs.find((sp) => sp.country === cc && acceptedComplianceHeadings(cc, sp).some((h) => normalizeHeader(h) === n));
    if (spec) return `foreign:${spec.country}:${spec.key}`;
  }
  if (ownLookup[n]) return `spec:${ownLookup[n].key}`;
  if (fieldLookup[n]) return `field:${fieldLookup[n]}`;
  const spec = foreignLookup[n];
  return spec ? `foreign:${spec.country}:${spec.key}` : "";
}

// A column with no value in any row (blank / spaces only).
export function isEmptyColumn(header, rows) {
  return !(rows || []).some((r) => String(r?.[header] ?? "").trim() !== "");
}

// Two or more columns filling the same target, counting only columns that hold a value: an empty column changes nothing,
// so it never blocks the import. -> [{ target, headers }]
export function duplicateTargets(mapping, rows) {
  const byTarget = {};
  for (const [header, target] of Object.entries(mapping || {})) {
    if (target && !isEmptyColumn(header, rows)) (byTarget[target] = byTarget[target] || []).push(header);
  }
  return Object.entries(byTarget).filter(([, headers]) => headers.length > 1).map(([target, headers]) => ({ target, headers }));
}

// Column-step states that need no answer from the admin: a serial-number column, or another country's column that is empty in
// every row (the all-country Employees export carries one per country).
export const NOT_ASKED = new Set(["ignored", "emptyForeign"]);

// Serial-number columns ("S.No.", "Sr. No.", "Sl No", "#"...): never an
// employee field. They are shown as "Not used" automatically, so they don't
// force the column step; the admin can still map one by hand.
export const IGNORED_HEADINGS = ["S No", "SNo", "Sr No", "SrNo", "Sl No", "Serial No", "Serial", "Sr", "Sl", "#"];
const IGNORED_KEYS = new Set(IGNORED_HEADINGS.map(normalizeHeader));

export function isIgnoredHeading(header) {
  return IGNORED_KEYS.has(normalizeHeader(header));
}

// Names shown in the column-matching step.
export const FIELD_LABELS = {
  name: "Employee Name", email: "Email", phone: "Phone", department: "Department", designation: "Designation",
  employmentType: "Employment Type", status: "Status", dateOfJoining: "Date of Joining", dateOfBirth: "Date of Birth", ctc: "CTC (annual)",
  bankName: "Bank Name", bankAccountNumber: "Bank Account Number", accountHolderName: "Account Holder Name",
  bankBranch: "Bank Branch", countryCode: "Country",
  ifscCode: "IFSC Code", panNumber: "PAN Number", uan: "UAN", employeeCode: "Employee ID",
  basic: "Annual Basic", hra: "Annual HRA",
};
// Without these the employee cannot be created (the column step asks for them).
export const REQUIRED_FIELDS = ["name", "email", "designation", "dateOfJoining", "ctc"];
// India's own employee columns; hidden for other countries.
export const INDIA_ONLY_FIELDS = ["ifscCode", "panNumber", "uan", "basic", "hra"];

function editDistance(a, b) {
  const row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    let prev = row[0];
    row[0] = i;
    for (let j = 1; j <= b.length; j += 1) {
      const tmp = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = tmp;
    }
  }
  return row[b.length];
}

// A likely field for a heading nobody recognised ("Desgination",
// "Emial"): within 2 typing mistakes of an accepted heading of 5+ letters.
// Only ever SHOWN as a suggestion — the admin confirms it.
export function suggestField(header, aliases = FIELD_ALIASES) {
  const key = normalizeHeader(header);
  if (key.length < 4) return null;
  let best = null;
  for (const [field, names] of Object.entries(aliases)) {
    if (field === "employeeCode") continue;
    for (const name of names) {
      const candidate = normalizeHeader(name);
      if (candidate.length < 5) continue;
      const distance = editDistance(key, candidate);
      if (distance === 0) return null;
      const limit = candidate.length >= 8 ? 2 : 1;
      if (distance <= limit && (!best || distance < best.distance)) best = { field, name, distance };
    }
  }
  return best;
}

// Accepted headings to list in the template's Instructions sheet.
// Pay columns that are (almost always) MONTHLY. CTC here is annual, so these
// are never matched to it; when CTC is missing, the hint names them so the
// admin knows why the sheet's pay column wasn't used.
const MONTHLY_PAY_KEYS = new Set([
  "salary", "gross", "gross salary", "gross pay", "net salary", "net pay", "take home", "take home pay",
  "basic", "basic salary", "total earnings", "earnings", "gross earnings",
].map(normalizeHeader));

export function isMonthlyPayHeading(header) {
  const key = normalizeHeader(header);
  return MONTHLY_PAY_KEYS.has(key) || /\bmonthly\b/.test(key) || /\bper month\b/.test(key);
}

// What to tell the admin when a REQUIRED field has no column.
// unusedHeaders: the sheet's headings that fill nothing yet.
export function missingColumnHint(field, unusedHeaders = []) {
  const label = FIELD_LABELS[field] || field;
  // A typo'd heading ("Joinining Date") already offers a one-click fix.
  const near = unusedHeaders.find((x) => suggestField(x)?.field === field);
  if (near) return `“${near}” looks like ${label} — click “Use it” next to it in the table below.`;
  if (field === "ctc") {
    const monthly = unusedHeaders.filter(isMonthlyPayHeading);
    const base = "Add a column with each employee's ANNUAL cost to company (e.g. 12,00,000 or 12 lakh).";
    return monthly.length
      ? `${monthly.map((x) => `“${x}”`).join(", ")} look${monthly.length === 1 ? "s" : ""} like a monthly amount, so ${monthly.length === 1 ? "it isn't" : "they aren't"} used as annual CTC. ${base}`
      : `Your sheet has no annual CTC column. ${base}`;
  }
  if (field === "email") {
    return "Your sheet has no Email column. Add one with each employee's own email address — every employee needs a unique email.";
  }
  if (unusedHeaders.length) return `Your sheet has no ${label} column. If one of the columns below holds it, choose ${label} for it; otherwise add the column.`;
  return `Your sheet has no ${label} column — add it to the sheet.`;
}

export function acceptedHeadings(field) {
  return [...new Set(FIELD_ALIASES[field] || [])];
}

export function acceptedComplianceHeadings(countryCode, spec) {
  return [...new Set([spec.label, ...((COMPLIANCE_ALIASES[countryCode] || {})[spec.key] || [])])];
}
