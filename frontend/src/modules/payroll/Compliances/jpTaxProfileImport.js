// Japan worker tax profiles: the bulk-import template and its parser. Plain JS (no JSX, no API) so scripts/jp-tax-profile-import-validation.mjs can
// run it under Node. Every row is checked here (and again by the server) BEFORE anything is saved; every problem names its row and column.
// Withholding columns: PRIMARY = main column (甲, kou), SECONDARY = sub column (otsu, 乙). The daily column (丙, hei) is not supported by the engine.

import { parseUnambiguousDate } from "../EmployerStatutory/pasDates.js";

export const JP_TEMPLATE_HEADERS = [
  "Employee ID", "Employee name (not read)", "Declaration class", "Residency", "Dependants", "Effective from",
  "Declaration received on (optional)", "Residence prefecture JIS 01-47 (optional)",
];

const ALIASES = {
  employeeCode: ["employee id", "employeecode", "employee code", "id"],
  declarationClass: ["declaration class", "declarationclass", "class", "column"],
  residency: ["residency", "residency status", "residencystatus"],
  dependants: ["dependants", "dependents", "dependants count", "dependantscount"],
  effectiveFrom: ["effective from", "effectivefrom", "from", "start"],
  receivedOn: ["declaration received on (optional)", "declaration received on", "received on", "receivedon"],
  prefecture: ["residence prefecture jis 01-47 (optional)", "residence prefecture", "prefecture"],
};
const norm = (s) => String(s ?? "").trim().toLowerCase();
const keyForHeading = (h) => Object.entries(ALIASES).find(([, names]) => names.includes(norm(h)))?.[0] || null;

export const DECLARATION_CLASSES = { PRIMARY: "PRIMARY", SECONDARY: "SECONDARY", "甲": "PRIMARY", "乙": "SECONDARY", KOU: "PRIMARY", KO: "PRIMARY", OTSU: "SECONDARY" };
export const RESIDENCY = ["RESIDENT", "NON_RESIDENT"];

// The organization's Japan employees from the employee list (the API answers countryCode; older shapes country_code / country).
export const japanEmployees = (list) =>
  (Array.isArray(list) ? list : list?.items || []).filter((e) => (e.countryCode || e.country_code || e.country) === "JP");

export function jpTemplateAoa(employees) {
  return [JP_TEMPLATE_HEADERS, ...(employees || []).map((e) => [e.employeeCode || "", e.name || "", "", "", "",
    // Pre-filled with the date of joining so the version is in force on any pay date after it (a later date, e.g. today's, leaves the
    // employee "missing" for an earlier pay date). Overwrite it when the declaration really starts later.
    String(e.dateOfJoining || e.date_of_joining || "").slice(0, 10), "", ""])];
}

// Rows of cells -> { rows: [{ rowNumber, code, name, employeeId, payload }], errors: ["Row 3, column Dependants: ..."] }. `payload` is the body of
// POST /api/payroll/japan/employees/{id}/tax-profiles. A row with nothing filled in (an untouched template row) is skipped silently.
export function parseJpTaxProfileAoa(aoa, employees) {
  const errors = [];
  if (!aoa || !aoa.length) return { rows: [], errors: ["The file is empty."] };
  const head = aoa[0].map((h) => keyForHeading(h));
  for (const [k, label] of [["employeeCode", "Employee ID"], ["declarationClass", "Declaration class"], ["residency", "Residency"], ["dependants", "Dependants"], ["effectiveFrom", "Effective from"]]) {
    if (!head.includes(k)) errors.push(`Column "${label}" is missing from the heading row.`);
  }
  if (errors.length) return { rows: [], errors };
  const byCode = new Map((employees || []).map((e) => [norm(e.employeeCode), e]));
  const rows = [];
  const seen = new Map();
  aoa.slice(1).forEach((cells, i) => {
    const rowNumber = i + 2;
    const rec = {};
    head.forEach((k, c) => { if (k) rec[k] = cells[c]; });
    const text = (k) => String(rec[k] ?? "").trim();
    if (!["declarationClass", "residency", "dependants", "receivedOn", "prefecture"].some((k) => text(k) !== "")) return;
    const code = text("employeeCode");
    const emp = byCode.get(norm(code));
    if (!emp) { errors.push(`Row ${rowNumber}, column Employee ID: no Japan employee "${code}".`); return; }
    const rowErrors = [];
    const rawClass = text("declarationClass");
    const declarationClass = DECLARATION_CLASSES[rawClass.toUpperCase()] || DECLARATION_CLASSES[rawClass];
    if (rawClass === "丙") rowErrors.push(`Row ${rowNumber}, column Declaration class: the daily column (丙) is not supported; use PRIMARY (甲) or SECONDARY (乙).`);
    else if (!declarationClass) rowErrors.push(`Row ${rowNumber}, column Declaration class: "${rawClass}" is not valid; use PRIMARY (甲) or SECONDARY (乙).`);
    const residency = text("residency").toUpperCase().replace(/[\s-]+/g, "_");
    if (!RESIDENCY.includes(residency)) rowErrors.push(`Row ${rowNumber}, column Residency: "${text("residency")}" is not valid; use RESIDENT or NON_RESIDENT.`);
    const rawDependants = text("dependants");
    if (!/^-?\d+$/.test(rawDependants)) rowErrors.push(`Row ${rowNumber}, column Dependants: "${rawDependants}" must be a whole number.`);
    else if (Number(rawDependants) < 0) rowErrors.push(`Row ${rowNumber}, column Dependants: cannot be negative.`);
    const prefecture = text("prefecture");
    if (prefecture !== "" && !(/^\d{2}$/.test(prefecture) && Number(prefecture) >= 1 && Number(prefecture) <= 47)) {
      rowErrors.push(`Row ${rowNumber}, column Residence prefecture: "${prefecture}" must be a two-digit JIS code 01-47.`);
    }
    const dates = {};
    for (const [k, label, required] of [["effectiveFrom", "Effective from", true], ["receivedOn", "Declaration received on (optional)", false]]) {
      const raw = rec[k];
      if (!required && (raw instanceof Date ? false : String(raw ?? "").trim() === "")) continue;
      const d = parseUnambiguousDate(raw);
      if (d.error) rowErrors.push(`Row ${rowNumber}, column ${label}: ${d.error}`); else dates[k] = d.iso;
    }
    const dupKey = `${emp.id}|${dates.effectiveFrom || ""}`;
    if (dates.effectiveFrom && seen.has(dupKey)) rowErrors.push(`Row ${rowNumber}: the same employee and effective date already appear on row ${seen.get(dupKey)}.`);
    if (rowErrors.length) { errors.push(...rowErrors); return; }
    seen.set(dupKey, rowNumber);
    const payload = {
      effective_from: dates.effectiveFrom, declaration_class: declarationClass, residency_status: residency, dependants_count: Number(rawDependants),
    };
    if (dates.receivedOn) payload.declaration_received_on = dates.receivedOn;
    if (prefecture) payload.residence_prefecture = prefecture;
    rows.push({ rowNumber, code, name: emp.name, employeeId: emp.id, payload });
  });
  return { rows, errors };
}
