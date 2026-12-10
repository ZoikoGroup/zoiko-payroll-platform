// "Fill-in sheet": a spreadsheet with one row per employee that is missing payroll data and ONLY the missing columns, to fill in and upload
// again through the employee import (which recognises the sheet by its name and updates just those fields of the employees it names).
// Plain JS (no JSX, no API client) so scripts/fill-in-sheet-validation.mjs can run it under Node.
import { COUNTRY_FIELD_SPECS, complianceColumnHeader, normalizeComplianceValue } from "./countryFieldSpecs.js";
import { normalizeDateValue } from "./employeeImportValues.js";

export const FILLIN_SHEET_NAME = "Fill-in sheet";
export const FILLIN_ID_HEADING = "Employee ID";
export const FILLIN_NAME_HEADING = "Employee name";

// Readiness facts that are REAL employee columns, not compliance facts. The server saves them from a top-level key of the bulk row
// (FIELD_MAP in service.py: `column` is that key); inside `complianceFields` they would be dropped silently. Today only the date of birth
// (ZA asks for it; it is the one readiness field that is a PayrollEmployee column and in FIELD_MAP). A country that declares a compliance
// spec with the same key keeps it as a compliance fact.
export const TOP_LEVEL_FACT_SPECS = {
  date_of_birth: {
    key: "date_of_birth", column: "dateOfBirth", label: "Date of birth", type: "date", placeholder: "YYYY-MM-DD",
    pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Date of birth must be a real date in the format YYYY-MM-DD.",
  },
};

export function specFor(country, key) {
  return TOP_LEVEL_FACT_SPECS[key] || (COUNTRY_FIELD_SPECS[country] || []).find((s) => s.key === key) || null;
}

// Date of birth is a real column everywhere. HK / ZA also declare it as an import-template column (so the template can carry it); the fill-in
// sheet and bulk edit still send it as the real column.
const isTopLevelFact = (country, key) => Boolean(TOP_LEVEL_FACT_SPECS[key]);

// One bulk-update row for an employee from the facts collected for them: real columns go at the top level, compliance facts under
// `complianceFields` (omitted when there are none: an empty object would make the server re-validate the employee's whole compliance set).
export function bulkRowFor(country, id, name, facts) {
  const row = { id, name };
  const compliance = {};
  for (const [key, value] of Object.entries(facts || {})) {
    if (isTopLevelFact(country, key)) row[TOP_LEVEL_FACT_SPECS[key].column] = value;
    else compliance[key] = value;
  }
  if (Object.keys(compliance).length) row.complianceFields = compliance;
  return row;
}

// A real-column date (date of birth) is accepted as a spreadsheet date cell (time-zone safe) or year-first text (2026-01-31, 2026/1/31).
// Day/month-first text (03/04/1990) is NOT guessed: it is returned unchanged and refused by the pattern, so a birth date is never misread.
function normalizeColumnDate(value) {
  if (value === undefined || value === null || String(value).trim() === "") return "";
  if (value instanceof Date) return normalizeDateValue(value);
  const text = String(value).trim();
  return /^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$/.test(text) ? normalizeDateValue(text) : text;
}

const isRealDate = (iso) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return false;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return d.getUTCFullYear() === +m[1] && d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3];
};

// The column heading for a field: the same heading the normal import template uses, so a column means one thing everywhere.
export function fieldHeading(country, key) {
  const spec = specFor(country, key);
  return spec ? complianceColumnHeader({ ...spec, country }) : key;
}

// Rows of cells: a heading row, then one row per affected employee (id + name + blank cells for the missing columns).
export function buildFillInAoa(country, employees, fields) {
  const head = [FILLIN_ID_HEADING, FILLIN_NAME_HEADING, ...fields.map((f) => fieldHeading(country, f))];
  const rows = (employees || []).map((e) => [e.code || "", e.name || "", ...fields.map(() => "")]);
  return [head, ...rows];
}

// Help for the second sheet: what each column accepts (from the same specs the form uses).
export function buildFillInHelp(country, fields) {
  return fields.map((f) => {
    const spec = specFor(country, f);
    const accepts = spec?.choices ? `${[...new Set(spec.choices)].join(", ")}` : spec?.placeholder ? `e.g. ${spec.placeholder}` : spec?.type === "date" ? "YYYY-MM-DD" : "text";
    return { Column: fieldHeading(country, f), "Accepted values": accepts, Note: "Leave a cell empty to leave that value unchanged." };
  });
}

// One field's value checked against its spec: [] when fine (empty means "leave unchanged"), else messages. The server re-validates.
export function validateOneField(spec, value) {
  const v = spec.column && spec.type === "date" ? normalizeColumnDate(value) : normalizeComplianceValue(spec, value);
  if (v === "") return { value: "", errors: [] };
  const errors = [];
  let checked = v;
  if (spec.strip) for (const ch of spec.strip) checked = checked.split(ch).join("");
  if (spec.upper) checked = checked.toUpperCase();
  if (spec.choices && !spec.choices.includes(checked) && !spec.choices.includes(v)) errors.push(`${spec.label} must be one of ${spec.choices.join(", ")}`);
  else if (spec.pattern && !spec.pattern.test(checked)) errors.push(spec.error || `${spec.label} format is invalid`);
  else if (spec.column && spec.type === "date" && !isRealDate(checked)) errors.push(spec.error || `${spec.label} is not a real date`);
  return { value: spec.choices?.includes(v) ? v : checked, errors };
}

const norm = (s) => String(s ?? "").trim().toLowerCase();

// Reads a fill-in sheet (rows of cells) against the employees that exist. Returns
// { fields: [keys present], rows: [{ id, code, name, complianceFields, errors, empty }] } (`complianceFields` holds every fact filled in; apply it
// with bulkRowFor so a real column such as date_of_birth goes to its top-level key). Only fields whose column is in the sheet and whose
// cell is non-empty are returned for an employee: nothing else is touched. An Employee ID that matches nobody is an error row.
export function parseFillInAoa(country, aoa, existingEmployees) {
  const headerIdx = (aoa || []).findIndex((r) => (r || []).some((c) => norm(c) === norm(FILLIN_ID_HEADING)));
  if (headerIdx < 0) return { fields: [], rows: [], error: `No "${FILLIN_ID_HEADING}" heading found in the ${FILLIN_SHEET_NAME}.` };
  const header = aoa[headerIdx];
  const idCol = header.findIndex((c) => norm(c) === norm(FILLIN_ID_HEADING));
  const colField = {};
  const unrecognised = [];
  for (let i = 0; i < header.length; i += 1) {
    const h = norm(header[i]);
    if (!h || i === idCol || h === norm(FILLIN_NAME_HEADING)) continue;
    const spec = [...(COUNTRY_FIELD_SPECS[country] || []), ...Object.values(TOP_LEVEL_FACT_SPECS)]
      .find((s) => norm(complianceColumnHeader({ ...s, country })) === h || norm(s.label) === h || s.key === h);
    if (spec) colField[i] = spec;
    else unrecognised.push(String(header[i]).trim());
  }
  const byCode = new Map((existingEmployees || []).map((e) => [norm(e.employeeCode), e]));
  const rows = [];
  for (let r = headerIdx + 1; r < aoa.length; r += 1) {
    const cells = aoa[r] || [];
    const code = String(cells[idCol] ?? "").trim();
    if (!code) continue;
    const emp = byCode.get(norm(code));
    const out = { id: emp?.id ?? null, code, name: emp?.name || String(cells[idCol + 1] ?? ""), complianceFields: {}, errors: [], empty: false };
    if (!emp) out.errors.push(`No employee with ID ${code} in this organization`);
    for (const [i, spec] of Object.entries(colField)) {
      const { value, errors } = validateOneField(spec, cells[i]);
      if (errors.length) out.errors.push(...errors);
      else if (value !== "") out.complianceFields[spec.key] = value;
    }
    out.empty = Object.keys(out.complianceFields).length === 0 && out.errors.length === 0;
    rows.push(out);
  }
  return { fields: Object.values(colField).map((s) => s.key), unrecognised, rows };
}

// What the upload would change, for the confirmation line.
export function summarizeFillIn(parsed) {
  const ok = parsed.rows.filter((r) => r.errors.length === 0 && !r.empty);
  return { updates: ok.length, errors: parsed.rows.filter((r) => r.errors.length > 0).length, unchanged: parsed.rows.filter((r) => r.empty).length };
}

// Why a fill-in sheet would update nobody, in words the admin can act on (null when it would update someone, or when row-level
// problems are already listed). The import dialog applies fill-in sheets itself, so this never sends the admin elsewhere: it names the
// real cause, which is one of two things: the columns do not match the selected import country, or every cell is blank.
export function diagnoseFillIn(parsed, country) {
  const s = summarizeFillIn(parsed);
  if (s.updates > 0 || s.errors > 0 || parsed.rows.length === 0) return null;
  if (parsed.fields.length === 0) {
    const cols = (parsed.unrecognised || []).join(", ");
    return {
      code: "NO_COLUMNS_RECOGNISED",
      message: `This is a fill-in sheet, but none of its columns${cols ? ` (${cols})` : ""} are fields for the import country (${country || "not selected"}), so nothing can be updated. `
        + "Choose the country the sheet was generated for in the import dialog, or download a fresh fill-in sheet from the Payroll Runs readiness card, then upload again.",
    };
  }
  const labels = parsed.fields.map((k) => specFor(country, k)?.label || k.replace(/_/g, " ")).join(", ");
  return {
    code: "ALL_BLANK",
    message: `This fill-in sheet's columns (${labels}) are recognised, but every cell in them is empty, so there is nothing to update. `
      + "Fill in the values for the employees that need them, save the file, and upload it again.",
  };
}
