// South Africa statutory profiles in bulk: the template and its parser. Plain JS (no JSX, no API) so scripts/za-profile-import-validation.mjs can run
// it under Node. Every row is checked here with the SAME rules as the server's _za_statutory_profile_errors (choice lists are compared with the backend
// by the validation script) BEFORE anything is saved; every problem names its row and column. Rows are saved through the existing
// POST /api/payroll/employees/{id}/statutory-profile, so each becomes a new effective-dated version and the server checks it again.
// Tri-state facts (director, medical member, travel >= 80%, UIF excluded, ETI eligible, SEZ): YES / NO / blank. Blank is NOT SENT: it is "not recorded"
// (the engine treats that differently from No) and is never coerced to No. Date of birth lives on the employee record and is only applied where empty.

import { parseUnambiguousDate } from "../EmployerStatutory/pasDates.js";
import { normalizeDateValue } from "../Payroll_Employees/employeeImportValues.js";

export const ZA_TEMPLATE_HEADERS = [
  "Employee ID", "Employee name (not read)", "Effective from", "Employment type", "Tax residency", "Director (YES/NO)", "Medical scheme member (YES/NO)",
  "Medical dependants (0-20)", "Travel allowance >= 80% business use (YES/NO)", "UIF excluded (YES/NO)", "UIF exclusion reason", "ETI eligible (YES/NO)",
  "ETI first qualifying month", "SEZ employee (YES/NO)", "Voluntary additional PAYE (ZAR/month)", "Evidence reference", "Date of birth (only where empty)",
];

// Same lists as south_africa_service.EMPLOYMENT_TYPES / TAX_RESIDENCIES.
export const ZA_CHOICES = { zaEmploymentType: ["STANDARD", "NON_STANDARD"], zaTaxResidency: ["RESIDENT", "NON_RESIDENT"] };

const TRI = [
  ["zaIsDirector", "Director", ["director (yes/no)", "director"]],
  ["zaMedicalSchemeMember", "Medical scheme member", ["medical scheme member (yes/no)", "medical scheme member"]],
  ["zaTravelBusinessUse80", "Travel allowance >= 80% business use", ["travel allowance >= 80% business use (yes/no)", "travel >= 80%"]],
  ["zaUifExcluded", "UIF excluded", ["uif excluded (yes/no)", "uif excluded"]],
  ["zaEtiEligible", "ETI eligible", ["eti eligible (yes/no)", "eti eligible"]],
  ["zaSezEmployee", "SEZ employee", ["sez employee (yes/no)", "sez employee"]],
];
const ALIASES = {
  employeeCode: ["employee id", "employeecode", "employee code", "id"],
  effectiveFrom: ["effective from", "effectivefrom", "from", "start"],
  zaEmploymentType: ["employment type"],
  zaTaxResidency: ["tax residency", "residency"],
  zaMedicalDependants: ["medical dependants (0-20)", "medical dependants", "dependants"],
  zaUifExclusionReason: ["uif exclusion reason"],
  zaEtiFirstQualifyingMonth: ["eti first qualifying month"],
  zaVoluntaryAdditionalPaye: ["voluntary additional paye (zar/month)", "voluntary additional paye"],
  zaEvidenceRef: ["evidence reference"],
  dateOfBirth: ["date of birth (only where empty)", "date of birth", "dob"],
  ...Object.fromEntries(TRI.map(([k, , names]) => [k, names])),
};
const norm = (s) => String(s ?? "").trim().toLowerCase();
const keyForHeading = (h) => Object.entries(ALIASES).find(([, names]) => names.includes(norm(h)))?.[0] || null;
const choiceKey = (v) => String(v ?? "").trim().toUpperCase().replace(/[\s-]+/g, "_");

export const southAfricaEmployees = (list) =>
  (Array.isArray(list) ? list : list?.items || []).filter((e) => (e.countryCode || e.country_code || e.country) === "ZA");

export function zaTemplateAoa(employees) {
  return [ZA_TEMPLATE_HEADERS, ...(employees || []).map((e) => [e.employeeCode || "", e.name || "", ...Array(ZA_TEMPLATE_HEADERS.length - 2).fill("")])];
}

const FACT_KEYS = ["zaEmploymentType", "zaTaxResidency", "zaMedicalDependants", "zaUifExclusionReason", "zaEtiFirstQualifyingMonth",
  "zaVoluntaryAdditionalPaye", "zaEvidenceRef", ...TRI.map(([k]) => k)];

// Rows of cells -> { rows: [{ rowNumber, code, name, employeeId, payload, dateOfBirth }], errors: ["Row 3, column Tax residency: ..."] }. `payload` is the body of
// the statutory-profile POST; `dateOfBirth` (ISO) is set only for an employee whose record has none. An untouched template row is skipped silently.
export function parseZaProfileAoa(aoa, employees) {
  const errors = [];
  if (!aoa || !aoa.length) return { rows: [], errors: ["The file is empty."] };
  const head = aoa[0].map((h) => keyForHeading(h));
  for (const [k, label] of [["employeeCode", "Employee ID"], ["effectiveFrom", "Effective from"]]) {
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
    if (![...FACT_KEYS, "dateOfBirth"].some((k) => text(k) !== "")) return;
    const code = text("employeeCode");
    const emp = byCode.get(norm(code));
    if (!emp) { errors.push(`Row ${rowNumber}, column Employee ID: no South Africa employee "${code}".`); return; }
    const rowErrors = [];
    const payload = { countryCode: "ZA" };
    for (const [k, list] of Object.entries(ZA_CHOICES)) {
      const raw = text(k);
      if (raw === "") continue;
      const v = choiceKey(raw);
      if (!list.includes(v)) rowErrors.push(`Row ${rowNumber}, column ${k === "zaEmploymentType" ? "Employment type" : "Tax residency"}: "${raw}" is not valid; use one of ${list.join(", ")}.`);
      else payload[k] = v;
    }
    for (const [k, label] of TRI.map(([key, lab]) => [key, lab])) {
      const raw = text(k);
      if (raw === "") continue;                                      // blank = not recorded: not sent, never coerced to No
      const v = raw.toUpperCase();
      if (["YES", "Y", "TRUE"].includes(v)) payload[k] = true;
      else if (["NO", "N", "FALSE"].includes(v)) payload[k] = false;
      else rowErrors.push(`Row ${rowNumber}, column ${label}: "${raw}" must be YES, NO or blank (not recorded).`);
    }
    const rawDep = text("zaMedicalDependants");
    if (rawDep !== "") {
      if (!/^\d+$/.test(rawDep) || Number(rawDep) > 20) rowErrors.push(`Row ${rowNumber}, column Medical dependants: "${rawDep}" must be a whole number between 0 and 20.`);
      else payload.zaMedicalDependants = Number(rawDep);
    }
    if (payload.zaMedicalSchemeMember === true && payload.zaMedicalDependants === undefined) {
      rowErrors.push(`Row ${rowNumber}, column Medical dependants: required when the employee is a medical scheme member (0 or more).`);
    }
    if (payload.zaUifExcluded === true && !text("zaUifExclusionReason")) {
      rowErrors.push(`Row ${rowNumber}, column UIF exclusion reason: required when UIF is excluded.`);
    }
    if (text("zaUifExclusionReason")) payload.zaUifExclusionReason = text("zaUifExclusionReason");
    if (payload.zaSezEmployee === true) rowErrors.push(`Row ${rowNumber}, column SEZ employee: outside the certified South Africa scope (SEZ ETI is deferred).`);
    const rawPaye = text("zaVoluntaryAdditionalPaye");
    if (rawPaye !== "") {
      if (!/^\d+(\.\d{1,2})?$/.test(rawPaye)) rowErrors.push(`Row ${rowNumber}, column Voluntary additional PAYE: "${rawPaye}" must be a number of zero or more.`);
      else payload.zaVoluntaryAdditionalPaye = rawPaye;
    }
    if (text("zaEvidenceRef")) payload.zaEvidenceRef = text("zaEvidenceRef");
    for (const [k, label] of [["effectiveFrom", "Effective from"], ["zaEtiFirstQualifyingMonth", "ETI first qualifying month"], ["dateOfBirth", "Date of birth"]]) {
      if (k !== "effectiveFrom" && text(k) === "" && !(rec[k] instanceof Date)) continue;
      // A spreadsheet date cell is a Date at local midnight; toISOString() (what parseUnambiguousDate does) shifts it to the previous day east of UTC.
      const d = rec[k] instanceof Date && !Number.isNaN(rec[k].getTime()) ? { iso: normalizeDateValue(rec[k]) } : parseUnambiguousDate(rec[k]);
      if (d.error) rowErrors.push(`Row ${rowNumber}, column ${label}: ${d.error}`);
      else if (k === "effectiveFrom") payload.effectiveFrom = d.iso;
      else if (k === "zaEtiFirstQualifyingMonth") payload.zaEtiFirstQualifyingMonth = d.iso;
      else rec.__dob = d.iso;
    }
    if (payload.effectiveFrom) {
      const dupKey = `${emp.id}|${payload.effectiveFrom}`;
      if (seen.has(dupKey)) rowErrors.push(`Row ${rowNumber}: the same employee and effective date already appear on row ${seen.get(dupKey)}.`);
      else seen.set(dupKey, rowNumber);
    }
    if (rowErrors.length) { errors.push(...rowErrors); return; }
    const hasDob = Boolean(emp.dateOfBirth || emp.date_of_birth);
    rows.push({ rowNumber, code, name: emp.name, employeeId: emp.id, payload, dateOfBirth: !hasDob && rec.__dob ? rec.__dob : null });
  });
  return { rows, errors };
}
