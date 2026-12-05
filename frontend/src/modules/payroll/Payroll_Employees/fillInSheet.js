// "Fill-in sheet": a spreadsheet with one row per employee that is missing payroll data and ONLY the missing columns, to fill in and upload
// again through the employee import (which recognises the sheet by its name and updates just those fields of the employees it names).
// Plain JS (no JSX, no API client) so scripts/fill-in-sheet-validation.mjs can run it under Node.
import { COUNTRY_FIELD_SPECS, complianceColumnHeader, normalizeComplianceValue } from "./countryFieldSpecs.js";

export const FILLIN_SHEET_NAME = "Fill-in sheet";
export const FILLIN_ID_HEADING = "Employee ID";
export const FILLIN_NAME_HEADING = "Employee name";

export function specFor(country, key) {
  return (COUNTRY_FIELD_SPECS[country] || []).find((s) => s.key === key) || null;
}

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
  const v = normalizeComplianceValue(spec, value);
  if (v === "") return { value: "", errors: [] };
  const errors = [];
  let checked = v;
  if (spec.strip) for (const ch of spec.strip) checked = checked.split(ch).join("");
  if (spec.upper) checked = checked.toUpperCase();
  if (spec.choices && !spec.choices.includes(checked) && !spec.choices.includes(v)) errors.push(`${spec.label} must be one of ${spec.choices.join(", ")}`);
  else if (spec.pattern && !spec.pattern.test(checked)) errors.push(spec.error || `${spec.label} format is invalid`);
  return { value: spec.choices?.includes(v) ? v : checked, errors };
}

const norm = (s) => String(s ?? "").trim().toLowerCase();

// Reads a fill-in sheet (rows of cells) against the employees that exist. Returns
// { fields: [keys present], rows: [{ id, code, name, complianceFields, errors, empty }] }. Only fields whose column is in the sheet and whose
// cell is non-empty are returned for an employee: nothing else is touched. An Employee ID that matches nobody is an error row.
export function parseFillInAoa(country, aoa, existingEmployees) {
  const headerIdx = (aoa || []).findIndex((r) => (r || []).some((c) => norm(c) === norm(FILLIN_ID_HEADING)));
  if (headerIdx < 0) return { fields: [], rows: [], error: `No "${FILLIN_ID_HEADING}" heading found in the ${FILLIN_SHEET_NAME}.` };
  const header = aoa[headerIdx];
  const idCol = header.findIndex((c) => norm(c) === norm(FILLIN_ID_HEADING));
  const colField = {};
  for (let i = 0; i < header.length; i += 1) {
    const h = norm(header[i]);
    if (!h || i === idCol) continue;
    const spec = (COUNTRY_FIELD_SPECS[country] || []).find((s) => norm(complianceColumnHeader({ ...s, country })) === h || norm(s.label) === h || s.key === h);
    if (spec) colField[i] = spec;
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
  return { fields: Object.values(colField).map((s) => s.key), rows };
}

// What the upload would change, for the confirmation line.
export function summarizeFillIn(parsed) {
  const ok = parsed.rows.filter((r) => r.errors.length === 0 && !r.empty);
  return { updates: ok.length, errors: parsed.rows.filter((r) => r.errors.length > 0).length, unchanged: parsed.rows.filter((r) => r.empty).length };
}
