// Hong Kong statutory profile bulk import: template pre-fill, row checks (same rules as the server), choice-list parity with the backend, wiring.
// The Date-cell regression below needs a zone east of UTC; pin it before any Date is created.
process.env.TZ = "Asia/Kolkata";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const BACKEND = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "backend", "app", "modules", "payroll");
const dir = "modules/payroll/Compliances/";
const hk = await import(pathToFileURL(resolve(SRC, `${dir}hkStatutoryProfileImport.js`)).href);
const read = (p) => readFileSync(p, "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

// Choice lists must equal hong_kong_service._HK_PROFILE_CHOICES (the server's own list).
const svc = read(resolve(BACKEND, "hong_kong_service.py"));
const block = svc.match(/_HK_PROFILE_CHOICES = \{([\s\S]*?)\n\}/)[1];
const serverChoices = {};
for (const m of block.matchAll(/"hk_(\w+)": \(([^)]*)\)/g)) {
  const camel = "hkg" + m[1].split("_").map((p) => p[0].toUpperCase() + p.slice(1)).join("");
  serverChoices[camel] = [...m[2].matchAll(/"([A-Z_]+)"/g)].map((x) => x[1]);
}
for (const [k, list] of Object.entries(hk.HK_CHOICES)) {
  check(`choice list ${k} equals the server's`, JSON.stringify(list) === JSON.stringify(serverChoices[k]));
}
check("evidence-required exemptions equal the server's", /code in \("EXEMPT_STATUTORY_SCHEME", "EXEMPT_ORSO", "EXEMPT_INBOUND"\)/.test(svc)
  && hk.HK_EVIDENCE_REQUIRED.join() === "EXEMPT_STATUTORY_SCHEME,EXEMPT_ORSO,EXEMPT_INBOUND");

const list = [{ id: 1, employeeCode: "HK001", name: "Chan", countryCode: "HK" }, { id: 2, employeeCode: "FR001", name: "Luc", countryCode: "FR" },
  { id: 3, employeeCode: "HK002", name: "Wong", country_code: "HK" }];
const emps = hk.hongKongEmployees(list);
check("hongKongEmployees keeps only Hong Kong employees", emps.map((e) => e.employeeCode).join() === "HK001,HK002");
const tpl = hk.hkTemplateAoa(emps);
check("template pre-fills one row per HK employee with code and name", tpl.length === 3 && tpl[1][0] === "HK001" && tpl[2][1] === "Wong"
  && tpl[1].length === hk.HK_TEMPLATE_HEADERS.length);

const H = hk.HK_TEMPLATE_HEADERS;
const row = (o) => H.map((h) => o[h] ?? "");
const good = row({ "Employee ID": "HK001", "Effective from": "2026-01-16", "Employment relationship": "employee", "Pay basis": "Monthly", "Contractual weekly hours": "44",
  "Contractual overtime rate per hour (HK$; 0 = none)": "0", "Residency": "resident", "MPF exemption": "NONE", "Likely chargeable to Salaries Tax (YES/NO)": "yes" });
const ok = hk.parseHkProfileAoa([H, good], emps);
check("a valid row parses with no errors", ok.errors.length === 0 && ok.rows.length === 1);
const p = ok.rows[0]?.payload || {};
check("payload uses the server's camelCase fields, upper-cased choices, 0 overtime kept", p.countryCode === "HK" && p.effectiveFrom === "2026-01-16" && p.hkgEmploymentRelationship === "EMPLOYEE"
  && p.hkgPayBasis === "MONTHLY" && p.hkgContractualOvertimeHourlyRate === "0" && p.hkgLikelyChargeable === true && p.hkgResidencyStatus === "RESIDENT");
check("an untouched template row is skipped silently", hk.parseHkProfileAoa([H, ...hk.hkTemplateAoa(emps).slice(1)], emps).rows.length === 0
  && hk.parseHkProfileAoa([H, ...hk.hkTemplateAoa(emps).slice(1)], emps).errors.length === 0);
const bad = (o) => hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", "Effective from": "2026-01-16", ...o })], emps).errors.join(" | ");
check("an unknown choice names the row and column", /Row 2, column Pay basis: "weekly" is not valid/.test(bad({ "Pay basis": "weekly" })));
check("weekly hours above 168 are refused", /Contractual weekly hours/.test(bad({ "Contractual weekly hours": "169" })));
check("a negative overtime rate is refused", /Contractual overtime rate/.test(bad({ "Contractual overtime rate per hour (HK$; 0 = none)": "-1" })));
check("an exemption that needs evidence is refused without it", /needs the evidence reference/.test(bad({ "MPF exemption": "EXEMPT_ORSO" })));
check("...and accepted with it", bad({ "MPF exemption": "EXEMPT_ORSO", "MPF exemption evidence reference": "ORSO-123" }) === "");
check("an unknown employee is named", /no Hong Kong employee "ZZ9"/.test(hk.parseHkProfileAoa([H, row({ "Employee ID": "ZZ9", "Effective from": "2026-01-16", "Pay basis": "MONTHLY" })], emps).errors.join()));
check("an ambiguous date is refused", /Effective from/.test(bad({ "Pay basis": "MONTHLY", "Effective from": "01/02/2026" })));
check("a missing Effective from column is reported", hk.parseHkProfileAoa([["Employee ID", "Pay basis"]], emps).errors.length === 1);
const dup = hk.parseHkProfileAoa([H, good, good], emps);
check("the same employee and date twice is refused", dup.errors.some((e) => /already appear on row 2/.test(e)));

const panel = read(resolve(SRC, `${dir}HKProfileImportPanel.jsx`));
check("the panel saves through the existing statutory-profile endpoint", /createEmployeeStatutoryProfile\(row\.employeeId, row\.payload\)/.test(panel));
check("the panel never destructures useLoad as an object", !/\{ data: employees \}/.test(panel));
check("the panel is mounted on the HK Compliance Centre", /<HKProfileImportPanel employees=\{employees\} \/>/.test(read(resolve(SRC, `${dir}HKComplianceCentreTab.jsx`))));

// Date of birth: a real employee column, saved via the employee update, only where none is recorded; a DOB-only row records no profile version.
const DOB = H.find((h) => h.startsWith("Date of birth"));
check("the template has a Date of birth column", Boolean(DOB));
const dobOnly = hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", [DOB]: "1990-01-31" })], emps);
check("a date-of-birth-only row parses with no Effective from and no profile payload", dobOnly.errors.length === 0 && dobOnly.rows.length === 1
  && dobOnly.rows[0].payload === null && dobOnly.rows[0].dateOfBirth === "1990-01-31");
const both = hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", "Effective from": "2026-01-16", "Pay basis": "MONTHLY", [DOB]: new Date(Date.UTC(1985, 5, 15)) })], emps);
check("a profile row can carry the date of birth too (spreadsheet date cell, time-zone safe)", both.rows[0]?.payload?.hkgPayBasis === "MONTHLY" && both.rows[0].dateOfBirth === "1985-06-15");
const localMidnight = new Date(1985, 5, 15);
check("test setup: in this zone local midnight's UTC day is the previous day (the old off-by-one is reproducible)", localMidnight.toISOString().slice(0, 10) === "1985-06-14");
check("a date-of-birth Date cell at local midnight keeps its calendar day (shared parseUnambiguousDate is time-zone safe)", hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", [DOB]: localMidnight })], emps).rows[0]?.dateOfBirth === "1985-06-15");
const withDob = hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", [DOB]: "1990-01-31" })], [{ ...emps[0], dateOfBirth: "1970-05-05" }, emps[1]]);
check("a recorded date of birth is never overwritten, and the file says so", withDob.rows.length === 0 && withDob.notes.some((n) => /already recorded/.test(n)));
check("an ambiguous or impossible date of birth is refused", /Date of birth/.test(hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", [DOB]: "03/04/1990" })], emps).errors.join())
  && /Date of birth/.test(hk.parseHkProfileAoa([H, row({ "Employee ID": "HK001", [DOB]: "1990-02-31" })], emps).errors.join()));
check("the panel sets the date of birth through the employee update, only for rows that carry one", /if \(row\.dateOfBirth\) await updateEmployee\(row\.employeeId, \{ dateOfBirth: row\.dateOfBirth \}\)/.test(panel)
  && /if \(row\.payload\) await createEmployeeStatutoryProfile/.test(panel));

const td = read(resolve(SRC, `${dir}HKTestDataPanel.jsx`));
const svcJs = read(resolve(SRC, "service/payrollService.js"));
check("test-data panel reads useLoad as an array", /const \[plan, planError, , refresh\] = useLoad\(getHkTestDataPlan\)/.test(td));
check("test-data panel renders nothing for a non-test org (plan refused)", /if \(planError \|\| !plan\) return null/.test(td));
check("test-data panel previews via the plan before writing", /data-testid="hk-test-data-preview"/.test(td) && /onClick=\{\(\) => setDialog\(true\)\}/.test(td) && /createHkTestProfiles\(\)/.test(td));
check("test-data panel is mounted on the HK Compliance Centre", /<HKTestDataPanel \/>/.test(read(resolve(SRC, `${dir}HKComplianceCentreTab.jsx`))));
check("HK test-data calls use the plan and profiles routes", /\$\{HK\}\/test-data\/plan/.test(svcJs) && /\$\{HK\}\/test-data\/profiles/.test(svcJs));

// EXEMPT_INBOUND facts (what mpf._check_inbound reads): the importer must be able to carry every one, so a bulk upload can clear the engine's mpf_exemption_code block.
const schemas = read(resolve(BACKEND, "schemas.py"));
check("the four inbound columns exist and the server's profile schema accepts exactly those field names", ["hkgEnteredForEmployment", "hkgArrivalDate", "hkgPermissionToStayUntil", "hkgOverseasSchemeMember"]
  .every((k) => schemas.includes(`validation_alias="${k}"`) || schemas.includes(`serialization_alias="${k}"`)) && H.filter((h) => /EXEMPT_INBOUND/.test(h)).length === 4);
const inboundBase = { "Employee ID": "HK001", "Effective from": "2026-01-16", "MPF exemption": "EXEMPT_INBOUND", "MPF exemption evidence reference": "PERMIT-1" };
const inboundCols = { "Entered Hong Kong for employment (YES/NO; EXEMPT_INBOUND)": "yes", "Arrival date in Hong Kong (EXEMPT_INBOUND)": "2026-02-01",
  "Permission to stay until (EXEMPT_INBOUND)": "2027-01-31", "Overseas retirement scheme member (YES/NO; EXEMPT_INBOUND)": "no" };
const inbound = hk.parseHkProfileAoa([H, row({ ...inboundBase, ...inboundCols })], emps);
const ip = inbound.rows[0]?.payload || {};
check("an EXEMPT_INBOUND row carries entered-for-employment, arrival date, permission to stay and overseas-scheme as typed values", inbound.errors.length === 0
  && ip.hkgEnteredForEmployment === true && ip.hkgArrivalDate === "2026-02-01" && ip.hkgPermissionToStayUntil === "2027-01-31" && ip.hkgOverseasSchemeMember === false);
const inboundCell = hk.parseHkProfileAoa([H, row({ ...inboundBase, ...inboundCols, "Arrival date in Hong Kong (EXEMPT_INBOUND)": new Date(2026, 1, 1), "Permission to stay until (EXEMPT_INBOUND)": new Date(2027, 0, 31) })], emps);
check("inbound date cells at local midnight keep their calendar day (time-zone safe)", inboundCell.rows[0]?.payload.hkgArrivalDate === "2026-02-01" && inboundCell.rows[0]?.payload.hkgPermissionToStayUntil === "2027-01-31");
check("an ambiguous or impossible inbound date is refused, naming row and column", /Arrival date in Hong Kong/.test(hk.parseHkProfileAoa([H, row({ ...inboundBase, ...inboundCols, "Arrival date in Hong Kong (EXEMPT_INBOUND)": "02/01/2026" })], emps).errors.join())
  && /Permission to stay until/.test(hk.parseHkProfileAoa([H, row({ ...inboundBase, ...inboundCols, "Permission to stay until (EXEMPT_INBOUND)": "2027-02-31" })], emps).errors.join()));
check("a yes/no inbound fact that is neither is refused, and an empty one is not sent (nothing defaulted)", /must be YES or NO/.test(hk.parseHkProfileAoa([H, row({ ...inboundBase, ...inboundCols, "Entered Hong Kong for employment (YES/NO; EXEMPT_INBOUND)": "maybe" })], emps).errors.join())
  && !("hkgOverseasSchemeMember" in (hk.parseHkProfileAoa([H, row(inboundBase)], emps).rows[0]?.payload || {})));

if (failures.length) { console.error("hk-profile-import validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("hk-profile-import validation passed");
