// India Forms 122 / 124 / 123: the import workbook, its reader, the review rows and the Reports status line.
// Plain JS (no JSX, no API) so scripts/report-template-ui-validation.mjs can run it under Node.
// The reader only maps headings to fields, skips untouched rows and makes dates unambiguous. Every value
// (amounts, PAN, TAN, types, employee, tax year) is checked by the server row by row, the same checks as
// the per-employee window, so the rules live in one place.

import { parseUnambiguousDate } from "../EmployerStatutory/pasDates.js";

// Filled in from the Employees module for reference; never read back (only Employee ID is).
export const IN_REF_COLUMNS = [
  ["Name (not read)", "name"],
  ["Date of joining (not read)", "dateOfJoining"],
  ["Tax regime (not read)", "taxRegime"],
  ["PAN on file (not read)", "panOnFile"],
];
const NOT_READ = /\(not read\)\s*$/i;
export const REASON_HEADING = "Reason (not read)";

// kind -> sheet name, columns [heading, field, required] after Employee ID + reference columns, date fields.
export const IN_IMPORT_SHEETS = {
  declarations: {
    sheet: "Form 122 declarations",
    label: "Form 122",
    title: "Form 122 — previous employer",
    columns: [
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
    typeOf: () => "Previous employer",
    amountOf: (r) => r.prior_employer_salary,
  },
  claims: {
    sheet: "Form 124 claims",
    label: "Form 124",
    title: "Form 124 — claims",
    columns: [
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
    typeOf: (r) => r.claim_type,
    amountOf: (r) => r.claimed_amount,
  },
  benefits: {
    sheet: "Form 123 benefits",
    label: "Form 123",
    title: "Form 123 — benefits",
    columns: [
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
    typeOf: (r) => r.benefit_type,
    amountOf: (r) => r.taxable_value,
  },
};
export const IN_IMPORT_KINDS = Object.keys(IN_IMPORT_SHEETS);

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

export const headingsOf = (kind) => ["Employee ID", ...IN_REF_COLUMNS.map(([h]) => h), ...IN_IMPORT_SHEETS[kind].columns.map(([h]) => h)];

function refValues(e) {
  return [
    e.name || "",
    e.dateOfJoining || "",
    e.taxRegime ? `${e.taxRegime[0].toUpperCase()}${e.taxRegime.slice(1)}` : "",
    e.panOnFile ? "Yes" : "No",
  ];
}

// Who the template is for: "all", "selected" (pickedIds) or "one" (oneId). Returns the overview employees, in order.
export function employeesForScope(overview, scope, pickedIds = [], oneId = null) {
  const all = overview?.employees || [];
  if (scope === "selected") { const ids = new Set(pickedIds.map(String)); return all.filter((e) => ids.has(String(e.id))); }
  if (scope === "one") return all.filter((e) => String(e.id) === String(oneId));
  return all;
}

// Workbook as { sheetName: arrayOfRows }: one pre-filled row per chosen employee on each form sheet (form columns empty),
// optionally what is already recorded for them, the employee list and how to fill it.
export function indiaImportTemplate(overview, employees, { includeExisting = true } = {}) {
  const book = {};
  for (const kind of IN_IMPORT_KINDS) {
    const width = IN_IMPORT_SHEETS[kind].columns.length;
    book[IN_IMPORT_SHEETS[kind].sheet] = [
      headingsOf(kind),
      ...employees.map((e) => [e.employeeCode || "", ...refValues(e), ...Array(width).fill("")]),
    ];
  }
  if (includeExisting) {
    const codes = new Set(employees.map((e) => e.employeeCode));
    const names = new Map(employees.map((e) => [e.employeeCode, e.name]));
    book["Already recorded"] = [
      [`What is saved for tax year ${overview?.taxYear || ""} (not read)`],
      ["Form", "Employee ID", "Name", "Type", "Amount ₹", "Status", "Reference", "Date"],
      ...(overview?.records || []).filter((r) => codes.has(r.employeeCode)).map((r) => [
        `Form ${r.form}`, r.employeeCode, names.get(r.employeeCode) || "", r.type, r.amount == null ? "" : Number(r.amount),
        r.status, r.reference || "", r.date || "",
      ]),
    ];
  }
  book["India employees"] = [["Employee ID", "Name", "Date of joining", "Tax regime", "PAN on file"],
    ...employees.map((e) => [e.employeeCode || "", ...refValues(e)])];
  book["How to fill"] = [
    ["Each form sheet has one row per employee, with the Employee ID filled in. Fill the form columns only where the employee has something to record."],
    ["A row you leave untouched is skipped. To add another claim or benefit for the same employee, copy their row and fill it."],
    ["Columns marked (not read) — name, joining date, tax regime, PAN on file — are there to help you; only the Employee ID is read."],
    ["Form 122: only for employees who worked for another employer earlier this tax year, from that employer's Form 16 / Form 130."],
    ["Form 124: on the new tax regime a claim is recorded but does not reduce TDS."],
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

// Column widths for a sheet (characters), so every heading shows in full.
export const columnWidths = (aoa) => (aoa[0] || []).map((h, c) => ({
  wch: Math.min(60, Math.max(String(h ?? "").length, ...aoa.slice(1, 50).map((r) => String(r[c] ?? "").length)) + 2),
}));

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

// One sheet's rows -> { rows: [{ row_number, employee_code, ... }], errors: [...], rejected: [{ row, employeeCode, reason }] }.
// A row with nothing but its Employee ID (and tax year) is an untouched pre-filled row: skipped silently.
export function parseIndiaImportSheet(kind, aoa) {
  const def = IN_IMPORT_SHEETS[kind];
  const errors = [];
  const rejected = [];
  if (!aoa || aoa.length < 2) return { rows: [], errors, rejected };
  const byHeading = new Map([["employee id", "employee_code"]]);
  for (const [h, field] of def.columns) {
    byHeading.set(norm(h), field);
    byHeading.set(norm(h.replace(/\s*\(.*\)\s*$/, "")), field);   // "Monthly rent" for "Monthly rent (HRA)"
  }
  const head = aoa[0].map((h) => (NOT_READ.test(String(h ?? "")) ? null : byHeading.get(norm(h)) ?? null));
  for (const [h, field, required] of [["Employee ID", "employee_code", true], ...def.columns]) {
    if (required && !head.includes(field)) errors.push(`${def.sheet}: column "${h}" is missing from the heading row.`);
  }
  if (errors.length) return { rows: [], errors, rejected };
  const rows = [];
  aoa.slice(1).forEach((cells, i) => {
    const rowNumber = i + 2;
    const rec = {};
    head.forEach((field, c) => { if (field && !blank(cells?.[c])) rec[field] = cells[c]; });
    if (!Object.keys(rec).some((k) => k !== "employee_code" && k !== "tax_year")) return;   // untouched or empty
    const out = { row_number: rowNumber };
    for (const [field, value] of Object.entries(rec)) {
      if (def.dates.includes(field)) {
        const d = parseUnambiguousDate(value);
        const heading = def.columns.find(([, f]) => f === field)[0];
        // A row whose date cannot be read is refused here: the server never sees half a row.
        if (d.error) {
          errors.push(`${def.sheet}, row ${rowNumber}, column ${heading}: ${d.error}`);
          rejected.push({ row: rowNumber, employeeCode: String(rec.employee_code ?? "").trim(), reason: `Column ${heading}: ${d.error}` });
          return;
        }
        out[field] = d.iso;
      } else {
        out[field] = String(value).trim();
      }
    }
    rows.push(out);
  });
  return { rows, errors, rejected };
}

// The whole workbook ({ sheetName: aoa }) -> { payload: { declarations, claims, benefits }, errors, rejected: { kind: [...] }, found }.
export function parseIndiaImportBook(book) {
  const payload = { declarations: [], claims: [], benefits: [] };
  const rejected = { declarations: [], claims: [], benefits: [] };
  const errors = [];
  const found = [];
  for (const [name, aoa] of Object.entries(book || {})) {
    const kind = detectSheetKind(name, aoa?.[0]);
    if (!kind || found.includes(kind)) continue;
    found.push(kind);
    const parsed = parseIndiaImportSheet(kind, aoa);
    payload[kind] = parsed.rows;
    rejected[kind] = parsed.rejected;
    errors.push(...parsed.errors);
  }
  if (!found.length) errors.push("No Form 122, 124 or 123 sheet found. Use the template.");
  return { payload, errors, rejected, found };
}

// The server's check result -> only the rows it accepted (what "Save" sends).
export function acceptedOnly(payload, result) {
  const out = {};
  for (const kind of IN_IMPORT_KINDS) {
    const ok = new Set((result?.[kind]?.accepted || []).map((a) => a.row));
    out[kind] = (payload?.[kind] || []).filter((r) => ok.has(r.row_number));
  }
  return out;
}

// Rows for the review table: what was read joined with the server's verdict (and rows refused while reading).
export function reviewRows(kind, payload, result, rejected = {}, overview = null) {
  const def = IN_IMPORT_SHEETS[kind];
  const names = new Map((overview?.employees || []).map((e) => [norm(e.employeeCode), e.name]));
  const accepted = new Map((result?.[kind]?.accepted || []).map((a) => [a.row, a]));
  const refused = new Map((result?.[kind]?.refused || []).map((r) => [r.row, r]));
  const rows = (payload?.[kind] || []).map((r) => {
    const a = accepted.get(r.row_number);
    const x = refused.get(r.row_number);
    const warnings = a?.warnings || [];
    return {
      row: r.row_number, employeeCode: r.employee_code || "",
      name: a?.employeeName || names.get(norm(r.employee_code)) || "",
      type: def.typeOf(r) || "", amount: def.amountOf(r) || "",
      result: x ? "refused" : !a ? "pending" : warnings.length ? "warning" : "ok",
      notes: x ? [x.reason] : warnings,
    };
  });
  for (const r of rejected[kind] || []) {
    rows.push({ row: r.row, employeeCode: r.employeeCode, name: names.get(norm(r.employeeCode)) || "", type: "", amount: "",
      result: "refused", notes: [r.reason] });
  }
  return rows.sort((p, q) => p.row - q.row);
}

export function reviewCounts(rows) {
  return rows.reduce((c, r) => ({ ...c, [r.result]: (c[r.result] || 0) + 1 }), { ok: 0, warning: 0, refused: 0 });
}

// The uploaded workbook with only the refused rows of each form sheet and a Reason column, to fix and upload again.
export function refusedRowsWorkbook(book, result, rejected = {}) {
  const out = {};
  const seen = new Set();
  for (const [name, aoa] of Object.entries(book || {})) {
    const kind = detectSheetKind(name, aoa?.[0]);
    if (!kind || seen.has(kind)) continue;
    seen.add(kind);
    const reasons = new Map([
      ...(rejected[kind] || []).map((r) => [r.row, r.reason]),
      ...(result?.[kind]?.refused || []).map((r) => [r.row, r.reason]),
    ]);
    if (!reasons.size) continue;
    // An earlier Reason column (re-uploading a refused-rows file) is dropped; a new one is added at the end.
    const cols = aoa[0].map((h, c) => [h, c]).filter(([h]) => norm(h) !== norm(REASON_HEADING)).map(([, c]) => c);
    out[IN_IMPORT_SHEETS[kind].sheet] = [
      [...cols.map((c) => aoa[0][c]), REASON_HEADING],
      ...aoa.slice(1).map((cells, i) => [i + 2, cells || []]).filter(([n]) => reasons.has(n))
        .map(([n, cells]) => [...cols.map((c) => cells[c] ?? ""), reasons.get(n)]),
    ];
  }
  return out;
}

// The Reports status line for one employee and form: { lines: [...], hint: string | null }.
export function employeeStatus(employee, form, taxYear) {
  if (!employee) return { lines: [], hint: null };
  const c = employee.counts || {};
  const describe = (bucket, noun) => {
    const entries = Object.entries(bucket || {}).filter(([, n]) => n > 0);
    const total = entries.reduce((s, [, n]) => s + n, 0);
    if (!total) return "none";
    return `${total} ${noun}${total === 1 ? "" : "s"} · ${entries.map(([s, n]) => `${n} ${s}`).join(" · ")}`;
  };
  const lines = [
    ["Form 122", describe(c.declarations, "declaration")],
    ["Form 124", describe(c.claims, "claim")],
    ["Form 123", describe(c.benefits, "benefit")],
  ];
  const total = (bucket) => Object.values(bucket || {}).reduce((s, n) => s + n, 0);
  let hint = null;
  if (form === "in_form_122" && !(c.declarations?.Approved > 0)) {
    hint = `No approved Form 122 declaration for ${taxYear} — only needed if ${employee.name} had a previous employer this year.`;
  } else if (form === "in_form_124" && !total(c.claims)) {
    hint = `No Form 124 claims for ${taxYear} yet — add one with "Manage records" or import them below.`;
  } else if (form === "in_form_130" && !employee.panOnFile) {
    hint = `${employee.name} has no PAN on file — Form 130 cannot be generated until it is added under Employees.`;
  }
  return { lines, hint };
}

