// India Forms 122 / 124 / 123: the import workbook and its reader. Plain JS (no JSX, no API) so
// scripts/report-template-ui-validation.mjs can run it under Node.
// The reader only maps headings to fields, skips untouched rows and makes dates unambiguous. Every value
// (amounts, PAN, TAN, types, employee, tax year) is checked by the server row by row, the same checks as
// the per-employee window, so the rules live in one place.

import { parseUnambiguousDate } from "../EmployerStatutory/pasDates.js";

// kind -> sheet name, columns [heading, field, required], date fields.
export const IN_IMPORT_SHEETS = {
  declarations: {
    sheet: "Form 122 declarations",
    label: "Form 122 — previous employer",
    columns: [
      ["Employee ID", "employee_code", true],
      ["Employee name (not read)", null, false],
      ["Tax year (blank = current)", "tax_year", false],
      ["Previous salary", "prior_employer_salary", true],
      ["Previous TDS", "prior_employer_tds_deducted", true],
      ["Other income", "other_income", false],
      ["House-property loss", "house_property_loss", false],
      ["Previous employer name", "prev_employer_name", false],
      ["Previous employer TAN", "prev_employer_tan", false],
      ["Previous employer address", "prev_employer_address", false],
      ["Employed from", "prev_employment_from", false],
      ["Employed to", "prev_employment_to", false],
    ],
    dates: ["prev_employment_from", "prev_employment_to"],
  },
  claims: {
    sheet: "Form 124 claims",
    label: "Form 124 — claims",
    columns: [
      ["Employee ID", "employee_code", true],
      ["Employee name (not read)", null, false],
      ["Tax year (blank = current)", "tax_year", false],
      ["Claim type", "claim_type", true],
      ["Claimed amount", "claimed_amount", true],
      ["Evidence reference", "evidence_reference", true],
      ["Description", "description", false],
      ["Monthly rent (HRA)", "rent_per_month", false],
      ["Rent months (HRA)", "rent_months", false],
      ["Landlord name (HRA)", "landlord_name", false],
      ["Landlord PAN (HRA)", "landlord_pan", false],
      ["Landlord address (HRA)", "landlord_address", false],
      ["Lender name (home loan)", "lender_name", false],
      ["Lender PAN (home loan)", "lender_pan", false],
      ["Lender address (home loan)", "lender_address", false],
      ["Journey details (LTA)", "travel_details", false],
    ],
    dates: [],
  },
  benefits: {
    sheet: "Form 123 benefits",
    label: "Form 123 — benefits",
    columns: [
      ["Employee ID", "employee_code", true],
      ["Employee name (not read)", null, false],
      ["Tax year (blank = current)", "tax_year", false],
      ["Benefit type", "benefit_type", true],
      ["Taxable value", "taxable_value", true],
      ["Exempt value", "exempt_value", false],
      ["Value as per rules", "value_as_per_rules", false],
      ["Amount recovered", "amount_recovered", false],
      ["Valuation date", "valuation_date", false],
      ["Description", "description", false],
    ],
    dates: ["valuation_date"],
  },
};

export const IN_CLAIM_TYPE_HELP = [
  ["80C", "Section 80C (PPF, ELSS, LIC, tuition fees…) — limit ₹1,50,000 in total"],
  ["80CCD1B", "Section 80CCD(1B) — NPS"],
  ["80D", "Section 80D — health insurance"],
  ["80E", "Section 80E — education loan interest"],
  ["80G", "Section 80G — donations"],
  ["80TTA", "Section 80TTA / 80TTB — interest"],
  ["CHAPTER_VIA", "Other Chapter VI-A"],
  ["HRA", "HRA exemption — fill monthly rent and months; landlord PAN if rent is above ₹1,00,000 a year"],
  ["HOME_LOAN", "Home-loan interest — fill the lender's name"],
  ["LTA", "Leave travel — fill the journey details"],
  ["OTHER", "Other"],
];

export const IN_BENEFIT_TYPE_HELP = [
  ["CAR", "Car"], ["ACCOMMODATION", "Accommodation"], ["STOCK_BENEFIT", "Stock benefit"],
  ["EMPLOYER_PAID_OBLIGATION", "Employer-paid obligation"], ["DOMESTIC_UTILITIES", "Domestic help / utilities"],
  ["CONCESSIONAL_LOAN", "Interest-free or concessional loan"], ["EDUCATION_MEDICAL", "Education / medical"],
  ["MEALS_GIFTS", "Meals, gifts, vouchers"], ["PROFITS_IN_LIEU", "Profits in lieu of salary"], ["OTHER", "Other"],
];

const norm = (s) => String(s ?? "").trim().toLowerCase().replace(/\s+/g, " ");
const blank = (v) => !(v instanceof Date) && String(v ?? "").trim() === "";

// Workbook as { sheetName: arrayOfRows }: three form sheets (headings only), the India employees for reference, and how to fill it.
export function indiaImportTemplate(employees) {
  const book = {};
  for (const def of Object.values(IN_IMPORT_SHEETS)) book[def.sheet] = [def.columns.map(([h]) => h)];
  book["India employees"] = [["Employee ID", "Name"], ...(employees || []).map((e) => [e.employeeCode || "", e.name || ""])];
  book["How to fill"] = [
    ["Fill only the sheets you need. One row per record: an employee can have several claim or benefit rows, but one Form 122 row."],
    ["Use real figures from the employee's documents (previous employer's Form 16 / Form 130, receipts, rent agreement). Leave a row empty to skip it."],
    ["Amounts in rupees, e.g. 150000 or 1,50,000. Dates as YYYY-MM-DD (2026-04-01) or with the month name (1 Apr 2026)."],
    ["Tax year: leave blank for the current tax year. Other years are refused."],
    ["Everything is saved as Draft and changes payroll only after it is approved (Form 122 / 124) or issued (Form 123)."],
    [],
    ["Claim type (Form 124)", "Meaning"], ...IN_CLAIM_TYPE_HELP,
    [],
    ["Benefit type (Form 123)", "Meaning"], ...IN_BENEFIT_TYPE_HELP,
  ];
  return book;
}

// Which form a sheet holds: by its name ("…122…") or, for a CSV, by its headings.
export function detectSheetKind(name, headingRow) {
  const n = norm(name);
  if (/122/.test(n)) return "declarations";
  if (/124/.test(n)) return "claims";
  if (/123/.test(n)) return "benefits";
  const heads = (headingRow || []).map(norm);
  if (heads.some((h) => h.startsWith("claim type"))) return "claims";
  if (heads.some((h) => h.startsWith("benefit type"))) return "benefits";
  if (heads.some((h) => h.startsWith("previous salary"))) return "declarations";
  return null;
}

// One sheet's rows -> { rows: [{ row_number, employee_code, ... }], errors: ["Form 124 claims, row 3, column Valuation date: ..."] }.
export function parseIndiaImportSheet(kind, aoa) {
  const def = IN_IMPORT_SHEETS[kind];
  const errors = [];
  if (!aoa || aoa.length < 2) return { rows: [], errors };
  const byHeading = new Map(def.columns.map(([h, field]) => [norm(h), field]));
  // A heading may be written without its "(…)" hint: "Monthly rent" for "Monthly rent (HRA)".
  for (const [h, field] of def.columns) byHeading.set(norm(h.replace(/\s*\(.*\)\s*$/, "")), field);
  const head = aoa[0].map((h) => byHeading.get(norm(h)) ?? null);
  for (const [h, field, required] of def.columns) {
    if (required && !head.includes(field)) errors.push(`${def.sheet}: column "${h}" is missing from the heading row.`);
  }
  if (errors.length) return { rows: [], errors };
  const rows = [];
  aoa.slice(1).forEach((cells, i) => {
    const rowNumber = i + 2;
    const rec = {};
    head.forEach((field, c) => { if (field && !blank(cells[c])) rec[field] = cells[c]; });
    if (!Object.keys(rec).length) return;                                            // an empty row
    const out = { row_number: rowNumber };
    for (const [field, value] of Object.entries(rec)) {
      if (def.dates.includes(field)) {
        const d = parseUnambiguousDate(value);
        const heading = def.columns.find(([, f]) => f === field)[0];
        // A row whose date cannot be read is reported and left out: the server never sees half a row.
        if (d.error) { errors.push(`${def.sheet}, row ${rowNumber}, column ${heading}: ${d.error}`); return; }
        out[field] = d.iso;
      } else {
        out[field] = String(value).trim();
      }
    }
    rows.push(out);
  });
  return { rows, errors };
}

// The whole workbook ({ sheetName: aoa }) -> { payload: { declarations, claims, benefits }, errors, found: [kinds] }.
export function parseIndiaImportBook(book) {
  const payload = { declarations: [], claims: [], benefits: [] };
  const errors = [];
  const found = [];
  for (const [name, aoa] of Object.entries(book || {})) {
    const kind = detectSheetKind(name, aoa?.[0]);
    if (!kind || found.includes(kind)) continue;
    found.push(kind);
    const parsed = parseIndiaImportSheet(kind, aoa);
    payload[kind] = parsed.rows;
    errors.push(...parsed.errors);
  }
  if (!found.length) errors.push("No Form 122, 124 or 123 sheet found. Use the template.");
  return { payload, errors, found };
}

// The server's check result -> only the rows it accepted (what "Save" sends).
export function acceptedOnly(payload, result) {
  const out = {};
  for (const kind of Object.keys(IN_IMPORT_SHEETS)) {
    const ok = new Set((result?.[kind]?.accepted || []).map((a) => a.row));
    out[kind] = (payload?.[kind] || []).filter((r) => ok.has(r.row_number));
  }
  return out;
}
