// Hong Kong statutory profiles in bulk: the template and its parser. Plain JS (no JSX, no API) so scripts/hk-profile-import-validation.mjs can run it
// under Node. Every row is checked here with the SAME rules as the server's _hk_statutory_profile_errors (choice lists are compared with the backend
// by the validation script) BEFORE anything is saved; every problem names its row and column. Rows are saved through the existing
// POST /api/payroll/employees/{id}/statutory-profile, so each becomes a new effective-dated version and the server checks it again.
// Date of birth (a real employee column, needed for the MPF age-coverage check) is saved through the employee update, only where the employee has none; a row with only
// a date of birth records no profile version. Facts only: no MPF, tax or pay figure is entered. Nothing is defaulted: an empty cell is not sent and the server carries the earlier value forward.

import { parseUnambiguousDate } from "../EmployerStatutory/pasDates.js";

export const HK_TEMPLATE_HEADERS = [
  "Employee ID", "Employee name (not read)", "Effective from", "Employment relationship", "Pay basis", "Contractual weekly hours",
  "Contractual overtime rate per hour (HK$; 0 = none)", "Residency", "Identity document", "MPF exemption", "MPF exemption evidence reference",
  "Entered Hong Kong for employment (YES/NO; EXEMPT_INBOUND)", "Arrival date in Hong Kong (EXEMPT_INBOUND)", "Permission to stay until (EXEMPT_INBOUND)",
  "Overseas retirement scheme member (YES/NO; EXEMPT_INBOUND)", "Likely chargeable to Salaries Tax (YES/NO)", "Reason / source", "Date of birth (YYYY-MM-DD; only where none is recorded)",
];

// Same lists as hong_kong_service._HK_PROFILE_CHOICES.
export const HK_CHOICES = {
  hkgEmploymentRelationship: ["EMPLOYEE", "CASUAL_INDUSTRY", "DOMESTIC", "CONTRACTOR_REVIEW"],
  hkgIdentityDocumentType: ["HKID", "PASSPORT"],
  hkgResidencyStatus: ["RESIDENT", "NON_RESIDENT"],
  hkgMpfExemptionCode: ["NONE", "EXEMPT_AGE", "EXEMPT_DOMESTIC", "EXEMPT_STATUTORY_SCHEME", "EXEMPT_ORSO", "EXEMPT_INBOUND", "INDUSTRY_SCHEME_SPECIAL"],
  hkgPayBasis: ["MONTHLY", "DAILY", "HOURLY", "PIECE"],
};
// Yes/no facts and calendar dates the profile accepts. The four EXEMPT_INBOUND facts are what the MPF engine reads in mpf._check_inbound.
const YES_NO_KEYS = ["hkgLikelyChargeable", "hkgEnteredForEmployment", "hkgOverseasSchemeMember"];
const DATE_KEYS = ["hkgArrivalDate", "hkgPermissionToStayUntil"];
export const HK_EVIDENCE_REQUIRED = ["EXEMPT_STATUTORY_SCHEME", "EXEMPT_ORSO", "EXEMPT_INBOUND"];

const COLUMNS = [
  ["hkgEmploymentRelationship", "Employment relationship", ["employment relationship", "relationship"]],
  ["hkgPayBasis", "Pay basis", ["pay basis"]],
  ["hkgContractualWeeklyHours", "Contractual weekly hours", ["contractual weekly hours", "weekly hours"]],
  ["hkgContractualOvertimeHourlyRate", "Contractual overtime rate per hour", ["contractual overtime rate per hour (hk$; 0 = none)", "contractual overtime rate per hour", "overtime rate"]],
  ["hkgResidencyStatus", "Residency", ["residency", "residency status"]],
  ["hkgIdentityDocumentType", "Identity document", ["identity document", "identity document type"]],
  ["hkgMpfExemptionCode", "MPF exemption", ["mpf exemption", "mpf exemption code"]],
  ["hkgMpfExemptionEvidenceRef", "MPF exemption evidence reference", ["mpf exemption evidence reference", "evidence reference"]],
  ["hkgEnteredForEmployment", "Entered Hong Kong for employment", ["entered hong kong for employment (yes/no; exempt_inbound)", "entered hong kong for employment", "entered for employment"]],
  ["hkgArrivalDate", "Arrival date in Hong Kong", ["arrival date in hong kong (exempt_inbound)", "arrival date in hong kong", "arrival date"]],
  ["hkgPermissionToStayUntil", "Permission to stay until", ["permission to stay until (exempt_inbound)", "permission to stay until"]],
  ["hkgOverseasSchemeMember", "Overseas retirement scheme member", ["overseas retirement scheme member (yes/no; exempt_inbound)", "overseas retirement scheme member", "overseas scheme member"]],
  ["hkgLikelyChargeable", "Likely chargeable", ["likely chargeable to salaries tax (yes/no)", "likely chargeable"]],
];
const ALIASES = {
  employeeCode: ["employee id", "employeecode", "employee code", "id"],
  effectiveFrom: ["effective from", "effectivefrom", "from", "start"],
  reason: ["reason / source", "reason", "source"],
  dateOfBirth: ["date of birth (yyyy-mm-dd; only where none is recorded)", "date of birth", "dob"],
  ...Object.fromEntries(COLUMNS.map(([k, , names]) => [k, names])),
};
const norm = (s) => String(s ?? "").trim().toLowerCase();
const keyForHeading = (h) => Object.entries(ALIASES).find(([, names]) => names.includes(norm(h)))?.[0] || null;

export const hongKongEmployees = (list) =>
  (Array.isArray(list) ? list : list?.items || []).filter((e) => (e.countryCode || e.country_code || e.country) === "HK");

export function hkTemplateAoa(employees) {
  return [HK_TEMPLATE_HEADERS, ...(employees || []).map((e) => [e.employeeCode || "", e.name || "", ...Array(HK_TEMPLATE_HEADERS.length - 2).fill("")])];
}

const choiceKey = (v) => String(v ?? "").trim().toUpperCase().replace(/[\s-]+/g, "_");

// Rows of cells -> { rows: [{ rowNumber, code, name, employeeId, payload, dateOfBirth }], errors: ["Row 3, column Residency: ..."], notes }. `payload` is the body of the
// statutory-profile POST (null for a date-of-birth-only row); `dateOfBirth` (ISO) is set only for an employee whose record has none. A row with nothing filled in apart from the identifying columns (an untouched template row) is skipped silently.
export function parseHkProfileAoa(aoa, employees) {
  const errors = [];
  if (!aoa || !aoa.length) return { rows: [], errors: ["The file is empty."] };
  const head = aoa[0].map((h) => keyForHeading(h));
  for (const [k, label] of [["employeeCode", "Employee ID"], ["effectiveFrom", "Effective from"]]) {
    if (!head.includes(k)) errors.push(`Column "${label}" is missing from the heading row.`);
  }
  if (errors.length) return { rows: [], errors };
  const byCode = new Map((employees || []).map((e) => [norm(e.employeeCode), e]));
  const rows = [];
  const notes = [];
  const seen = new Map();
  aoa.slice(1).forEach((cells, i) => {
    const rowNumber = i + 2;
    const rec = {};
    head.forEach((k, c) => { if (k) rec[k] = cells[c]; });
    const text = (k) => String(rec[k] ?? "").trim();
    const profileTouched = COLUMNS.some(([k]) => text(k) !== "") || text("reason") !== "";
    const dobTouched = text("dateOfBirth") !== "" || rec.dateOfBirth instanceof Date;
    if (!profileTouched && !dobTouched) return;
    const code = text("employeeCode");
    const emp = byCode.get(norm(code));
    if (!emp) { errors.push(`Row ${rowNumber}, column Employee ID: no Hong Kong employee "${code}".`); return; }
    const rowErrors = [];
    const payload = { countryCode: "HK" };
    for (const [k, label] of COLUMNS) {
      const raw = text(k);
      if (raw === "") continue;
      if (DATE_KEYS.includes(k)) {
        const d = parseUnambiguousDate(rec[k]);               // a spreadsheet date cell is read time-zone safe; text must be unambiguous
        if (d.error || !d.iso) rowErrors.push(`Row ${rowNumber}, column ${label}: ${d.error || "is not a date."}`);
        else payload[k] = d.iso;
      } else if (HK_CHOICES[k]) {
        const v = choiceKey(raw);
        if (!HK_CHOICES[k].includes(v)) rowErrors.push(`Row ${rowNumber}, column ${label}: "${raw}" is not valid; use one of ${HK_CHOICES[k].join(", ")}.`);
        else payload[k] = v;
      } else if (k === "hkgContractualWeeklyHours" || k === "hkgContractualOvertimeHourlyRate") {
        const n = Number(raw);
        const max = k === "hkgContractualWeeklyHours" ? 168 : 100000;
        if (!/^\d+(\.\d{1,2})?$/.test(raw) || !(n >= 0 && n <= max)) {
          rowErrors.push(`Row ${rowNumber}, column ${label}: "${raw}" must be a number between 0 and ${max.toLocaleString("en-US")}${k === "hkgContractualWeeklyHours" ? "" : " (0 = the contract gives no overtime pay)"}.`);
        } else payload[k] = raw;
      } else if (YES_NO_KEYS.includes(k)) {
        const v = raw.toUpperCase();
        if (["YES", "Y", "TRUE"].includes(v)) payload[k] = true;
        else if (["NO", "N", "FALSE"].includes(v)) payload[k] = false;
        else rowErrors.push(`Row ${rowNumber}, column ${label}: "${raw}" must be YES or NO.`);
      } else payload[k] = raw;
    }
    if (HK_EVIDENCE_REQUIRED.includes(payload.hkgMpfExemptionCode) && !payload.hkgMpfExemptionEvidenceRef) {
      rowErrors.push(`Row ${rowNumber}, column MPF exemption evidence reference: ${payload.hkgMpfExemptionCode} needs the evidence reference (the exemption is never inferred).`);
    }
    if (profileTouched) {                                            // a row with only a date of birth records no profile version: no Effective from needed
      const eff = parseUnambiguousDate(rec.effectiveFrom);
      if (eff.error) rowErrors.push(`Row ${rowNumber}, column Effective from: ${eff.error}`);
      else {
        payload.effectiveFrom = eff.iso;
        const dupKey = `${emp.id}|${eff.iso}`;
        if (seen.has(dupKey)) rowErrors.push(`Row ${rowNumber}: the same employee and effective date already appear on row ${seen.get(dupKey)}.`);
        else seen.set(dupKey, rowNumber);
      }
      if (text("reason")) payload.reason = text("reason");
    }
    let dob = null;
    if (dobTouched) {
      // A spreadsheet date cell is read time-zone safe; text must be unambiguous (03/04/1990 is refused, never guessed).
      const d = parseUnambiguousDate(rec.dateOfBirth);
      if (d.error || !d.iso) rowErrors.push(`Row ${rowNumber}, column Date of birth: ${d.error || "is not a date."}`);
      else if (emp.dateOfBirth || emp.date_of_birth) notes.push(`Row ${rowNumber} (${code}): date of birth not changed, one is already recorded (this import never overwrites it).`);
      else dob = d.iso;
    }
    if (rowErrors.length) { errors.push(...rowErrors); return; }
    if (!profileTouched && !dob) return;                              // only a date of birth that was already recorded: nothing to do
    rows.push({ rowNumber, code, name: emp.name, employeeId: emp.id, payload: profileTouched ? payload : null, dateOfBirth: dob });
  });
  return { rows, errors, notes };
}
