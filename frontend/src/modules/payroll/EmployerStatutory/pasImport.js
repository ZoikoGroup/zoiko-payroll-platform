// France PAS rates: the import template and its parser. Plain JS (no JSX, no API) so scripts/pas-import-validation.mjs can run it under Node.
// The source document for every row is the employee's DGFiP rate return / CRM message; nothing here invents or defaults a rate.

import { parseUnambiguousDate } from "./pasDates.js";

export const PAS_TEMPLATE_HEADERS = [
  "Employee ID", "Employee name (not read)", "Rate type", "Rate %", "Effective from", "DGFiP reference", "CRM reference", "Date received", "Effective to (optional)",
];

// Accepted heading spellings -> payload keys.
const ALIASES = {
  employeeCode: ["employee id", "employeecode", "employee code", "id"],
  rateType: ["rate type", "ratetype", "type"],
  ratePct: ["rate %", "rate", "ratepct", "rate pct", "pas rate"],
  effectiveFrom: ["effective from", "effectivefrom", "from", "start"],
  effectiveTo: ["effective to (optional)", "effective to", "effectiveto", "to"],
  dgfipRateId: ["dgfip reference", "dgfiprateid", "dgfip rate id", "dgfip id", "dgfip"],
  crmReference: ["crm reference", "crmreference", "crm"],
  receivedDate: ["date received", "received date", "receiveddate", "received"],
};
const norm = (s) => String(s ?? "").trim().toLowerCase();
const keyForHeading = (h) => Object.entries(ALIASES).find(([, names]) => names.includes(norm(h)))?.[0] || null;

// The template: a heading row and one row per France employee (ID and name filled in, the rest blank for the admin).
export function pasTemplateAoa(employees) {
  return [PAS_TEMPLATE_HEADERS, ...(employees || []).map((e) => [e.employeeCode || "", e.name || "", "PERSONALIZED", "", "", "", "", "", ""])];
}

// A minimal CSV reader (quotes, commas inside quotes); good for the template's own columns.
export function csvToAoa(text) {
  const rows = [];
  let row = []; let cell = ""; let quoted = false;
  const src = String(text || "").replace(new RegExp("^" + String.fromCharCode(0xfeff)), "");
  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"' && src[i + 1] === '"') { cell += '"'; i += 1; } else if (ch === '"') quoted = false; else cell += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") { row.push(cell); cell = ""; }
    else if (ch === "\n" || ch === "\r") { if (ch === "\r" && src[i + 1] === "\n") i += 1; row.push(cell); rows.push(row); row = []; cell = ""; }
    else cell += ch;
  }
  if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
  return rows.filter((r) => r.some((c) => String(c).trim() !== ""));
}

// Rows of cells -> { rows: [{ rowNumber, code, name, payload }], errors: ["Row 3, column Rate %: ..."] }. Every problem names its row and
// column. A row with no values at all (an untouched template row) is skipped silently. `payload` is what the API takes.
export function parsePasAoa(aoa, employees) {
  const errors = [];
  if (!aoa || !aoa.length) return { rows: [], errors: ["The file is empty."] };
  const head = aoa[0].map((h) => keyForHeading(h));
  const need = { employeeCode: "Employee ID", effectiveFrom: "Effective from" };
  for (const [k, label] of Object.entries(need)) if (!head.includes(k)) errors.push(`Column "${label}" is missing from the heading row.`);
  if (errors.length) return { rows: [], errors };
  const byCode = new Map((employees || []).map((e) => [norm(e.employeeCode), e]));
  const rows = [];
  aoa.slice(1).forEach((cells, i) => {
    const rowNumber = i + 2;
    const rec = {};
    head.forEach((k, c) => { if (k) rec[k] = cells[c]; });
    const filled = ["ratePct", "effectiveFrom", "dgfipRateId", "crmReference", "receivedDate"].some((k) => String(rec[k] ?? "").trim() !== "");
    if (!filled) return;                                                         // an untouched template row
    const code = String(rec.employeeCode ?? "").trim();
    const emp = byCode.get(norm(code));
    if (!emp) { errors.push(`Row ${rowNumber}, column Employee ID: no France employee "${code}".`); return; }
    const type = (String(rec.rateType ?? "").trim() || "PERSONALIZED").toUpperCase().replace(/\s+/g, "");
    const personalized = type === "PERSONALIZED" || type === "PERSONALISED";
    const pct = String(rec.ratePct ?? "").trim().replace(",", ".").replace("%", "");
    const rowErrors = [];
    if (!["PERSONALIZED", "PERSONALISED", "NEUTRAL"].includes(type)) rowErrors.push(`Row ${rowNumber}, column Rate type: must be PERSONALIZED or NEUTRAL.`);
    if (personalized) {
      if (pct === "" || Number.isNaN(Number(pct)) || Number(pct) < 0 || Number(pct) > 100) rowErrors.push(`Row ${rowNumber}, column Rate %: a number from 0 to 100, as written on the DGFiP return.`);
      if (!String(rec.dgfipRateId ?? "").trim()) rowErrors.push(`Row ${rowNumber}, column DGFiP reference: required for a personalised rate.`);
      if (!String(rec.crmReference ?? "").trim()) rowErrors.push(`Row ${rowNumber}, column CRM reference: required for a personalised rate.`);
      if (!String(rec.receivedDate ?? "").trim()) rowErrors.push(`Row ${rowNumber}, column Date received: required for a personalised rate.`);
    }
    if (!String(rec.effectiveFrom ?? "").trim()) rowErrors.push(`Row ${rowNumber}, column Effective from: required.`);
    // Dates are read only when unambiguous (YYYY-MM-DD or a month name); a slash date such as 12/01/2026 is refused with the row and column.
    const dates = {};
    for (const [k, label, wanted] of [["effectiveFrom", "Effective from", true], ["receivedDate", "Date received", personalized], ["effectiveTo", "Effective to (optional)", true]]) {
      const raw = rec[k];
      if (!wanted || (raw instanceof Date ? false : String(raw ?? "").trim() === "")) continue;
      const d = parseUnambiguousDate(raw);
      if (d.error) rowErrors.push(`Row ${rowNumber}, column ${label}: ${d.error}`); else dates[k] = d.iso;
    }
    if (rowErrors.length) { errors.push(...rowErrors); return; }
    rows.push({
      rowNumber, code, name: emp.name,
      payload: {
        employeeId: emp.id, rateType: personalized ? "PERSONALIZED" : "NEUTRAL", ratePct: personalized ? pct : null,
        dgfipRateId: personalized ? String(rec.dgfipRateId).trim() : null, crmReference: personalized ? String(rec.crmReference).trim() : null,
        receivedDate: personalized ? dates.receivedDate : null, effectiveFrom: dates.effectiveFrom,
        effectiveTo: dates.effectiveTo || null,
      },
    });
  });
  return { rows, errors };
}
