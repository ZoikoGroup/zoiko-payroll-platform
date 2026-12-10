// South Africa statutory profile bulk import: template pre-fill, row checks (same rules as the server), tri-state handling, choice-list parity, wiring.
// The regression block below needs a zone east of UTC; pin it before any Date is created.
process.env.TZ = "Asia/Kolkata";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(HERE, "..", "src");
const BACKEND = resolve(HERE, "..", "..", "backend", "app", "modules", "payroll");
const dir = "modules/payroll/Compliances/";
const za = await import(pathToFileURL(resolve(SRC, `${dir}zaStatutoryProfileImport.js`)).href);
const read = (p) => readFileSync(p, "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

const svc = read(resolve(BACKEND, "south_africa_service.py"));
const tuple = (name) => [...svc.match(new RegExp(`^${name} = \\(([^)]*)\\)`, "m"))[1].matchAll(/"([A-Z_]+)"/g)].map((m) => m[1]);
check("employment types equal the server's", JSON.stringify(za.ZA_CHOICES.zaEmploymentType) === JSON.stringify(tuple("EMPLOYMENT_TYPES")));
check("tax residencies equal the server's", JSON.stringify(za.ZA_CHOICES.zaTaxResidency) === JSON.stringify(tuple("TAX_RESIDENCIES")));
check("server still requires dependants for a member, a UIF reason, and refuses SEZ", /za_medical_dependants is required when the employee is a medical scheme member/.test(svc)
  && /za_uif_exclusion_reason is required when UIF is excluded/.test(svc) && /za_sez_employee is outside the certified South Africa scope/.test(svc));

const list = [{ id: 1, employeeCode: "ZA001", name: "Ayanda", countryCode: "ZA" }, { id: 2, employeeCode: "FR001", name: "Luc", countryCode: "FR" },
  { id: 3, employeeCode: "ZA002", name: "Thabo", country_code: "ZA", dateOfBirth: "1985-05-05" }];
const emps = za.southAfricaEmployees(list);
check("southAfricaEmployees keeps only ZA employees", emps.map((e) => e.employeeCode).join() === "ZA001,ZA002");
const tpl = za.zaTemplateAoa(emps);
check("template pre-fills one row per ZA employee with code and name (never the DB id)", tpl.length === 3 && tpl[1][0] === "ZA001" && tpl[2][1] === "Thabo"
  && tpl[1].length === za.ZA_TEMPLATE_HEADERS.length && !tpl.flat().some((c) => c === 1 || c === "1"));

const H = za.ZA_TEMPLATE_HEADERS;
const row = (o) => H.map((h) => o[h] ?? "");
const base = { "Employee ID": "ZA001", "Effective from": "2026-03-01" };
const parse = (o, e = emps) => za.parseZaProfileAoa([H, row({ ...base, ...o })], e);
const errs = (o) => parse(o).errors.join(" | ");
const ok = parse({ "Employment type": "standard", "Tax residency": "resident", "Director (YES/NO)": "no", "Medical scheme member (YES/NO)": "yes", "Medical dependants (0-20)": "2",
  "UIF excluded (YES/NO)": "no", "Evidence reference": "TEST", "Date of birth (only where empty)": "1990-02-03" });
check("a valid row parses without errors", ok.errors.length === 0 && ok.rows.length === 1);
const p = ok.rows[0]?.payload || {};
check("payload uses the server's camelCase fields and real booleans", p.countryCode === "ZA" && p.effectiveFrom === "2026-03-01" && p.zaEmploymentType === "STANDARD"
  && p.zaTaxResidency === "RESIDENT" && p.zaIsDirector === false && p.zaMedicalSchemeMember === true && p.zaMedicalDependants === 2 && p.zaUifExcluded === false);
check("blank tri-state cells are NOT sent (never coerced to No)", !("zaSezEmployee" in p) && !("zaEtiEligible" in p) && !("zaTravelBusinessUse80" in p));
check("date of birth is returned for an employee with none", ok.rows[0]?.dateOfBirth === "1990-02-03");
const withDob = za.parseZaProfileAoa([H, row({ "Employee ID": "ZA002", "Effective from": "2026-03-01", "Tax residency": "RESIDENT", "Date of birth (only where empty)": "1999-09-09" })], emps);
check("an existing date of birth is never overwritten", withDob.rows[0]?.dateOfBirth === null);
check("an untouched template row is skipped silently", za.parseZaProfileAoa([H, ...tpl.slice(1)], emps).rows.length === 0 && za.parseZaProfileAoa([H, ...tpl.slice(1)], emps).errors.length === 0);
check("an unknown residency names the row and column", /Row 2, column Tax residency: "foreign" is not valid/.test(errs({ "Tax residency": "foreign" })));
check("a bad YES/NO is refused", /column Director: "maybe" must be YES, NO or blank/.test(errs({ "Director (YES/NO)": "maybe" })));
check("a medical member without dependants is refused", /Medical dependants: required when the employee is a medical scheme member/.test(errs({ "Medical scheme member (YES/NO)": "YES" })));
check("dependants above 20 are refused", /Medical dependants/.test(errs({ "Medical dependants (0-20)": "21" })));
check("UIF excluded without a reason is refused", /UIF exclusion reason: required when UIF is excluded/.test(errs({ "UIF excluded (YES/NO)": "YES" })));
check("...and accepted with one", errs({ "UIF excluded (YES/NO)": "YES", "UIF exclusion reason": "Contractor under 24h" }) === "");
check("SEZ = YES is refused as out of scope", /SEZ employee: outside the certified South Africa scope/.test(errs({ "SEZ employee (YES/NO)": "YES" })));
check("a negative voluntary PAYE is refused", /Voluntary additional PAYE/.test(errs({ "Voluntary additional PAYE (ZAR/month)": "-5" })));
check("an ambiguous date is refused", /Effective from/.test(errs({ "Tax residency": "RESIDENT", "Effective from": "01/02/2026" })));
check("an unknown employee is named", /no South Africa employee "ZZ9"/.test(za.parseZaProfileAoa([H, row({ "Employee ID": "ZZ9", "Effective from": "2026-03-01", "Tax residency": "RESIDENT" })], emps).errors.join()));
check("a missing Effective from column is reported", za.parseZaProfileAoa([["Employee ID", "Tax residency"]], emps).errors.length === 1);
const one = row({ ...base, "Tax residency": "RESIDENT" });
check("the same employee and date twice is refused", za.parseZaProfileAoa([H, one, one], emps).errors.some((e) => /already appear on row 2/.test(e)));

const panel = read(resolve(SRC, `${dir}ZAProfileImportPanel.jsx`));
const tab = read(resolve(SRC, `${dir}ZAComplianceCentreTab.jsx`));
check("the panel saves through the existing statutory-profile endpoint", /createEmployeeStatutoryProfile\(row\.employeeId, row\.payload\)/.test(panel));
check("template and upload are disabled until employees load, and a load error is shown", /const ready = Boolean\(za\) && !employeesLoading && !employeesError/.test(panel) && /disabled=\{!ready\}/.test(panel) && /Could not load your employees/.test(panel));
check("the tab reads useLoad as an array and throws on a failed load", /const \[employees, employeesError, employeesLoading\] = useLoad\(/.test(tab) && /throwOnError: true/.test(tab) && !/\{ data: employees \}/.test(tab));
check("the panel is mounted on the ZA Compliance Centre", /<ZAProfileImportPanel employees=\{employees\}/.test(tab));

const td = read(resolve(SRC, `${dir}ZATestDataPanel.jsx`));
check("test-data panel previews via the plan before writing", /data-testid="za-test-data-preview"/.test(td) && /onClick=\{\(\) => setDialog\(true\)\}/.test(td) && /createZaTestProfiles\(\)/.test(td));
check("test-data panel renders nothing for a non-test org (plan 403)", /if \(planError \|\| !plan\) return null;/.test(td));
check("test-data panel is mounted on the ZA Compliance Centre", /<ZATestDataPanel \/>/.test(tab));
check("test-data panel reads useLoad as an array", /const \[plan, planError, , refresh\] = useLoad\(/.test(td));

check("self-approval: confirmation dialog, SELF-APPROVED status, confirmed flag sent",
  /data-testid="za-approval-dialog"/.test(tab) && /You entered this record\. Approve it yourself\?/.test(tab) && /SELF-APPROVED/.test(tab)
  && /approveZaEmployerRegistration\(row\.id, confirmed\)/.test(tab) && /approveZaDirective\(row\.id, confirmed\)/.test(tab)
  && /\{ confirmed \}/.test(read(resolve(SRC, "service/payrollService.js"))));

// Regression: a spreadsheet date cell is a Date at LOCAL midnight. East of UTC, toISOString() returns the PREVIOUS day (15 May read as 14 May).
const localMidnight = new Date(1990, 4, 15);
check("test setup: in this zone local midnight's UTC day is the previous day (the old off-by-one is reproducible)", localMidnight.toISOString().slice(0, 10) === "1990-05-14");
const dobRow = parse({ "Date of birth (YYYY-MM-DD; only where none is recorded)": localMidnight });
const dobHeader = H.find((h) => /^Date of birth/i.test(h));
const tzRow = parse({ [dobHeader]: localMidnight });
check("ZA: a Date-of-birth spreadsheet cell at local midnight is read as the same calendar day, not the day before", tzRow.errors.length === 0 && tzRow.rows[0]?.dateOfBirth === "1990-05-15");
const effRow = parse({ "Employment type": "standard", "Tax residency": "resident", "Director (YES/NO)": "no", "Medical scheme member (YES/NO)": "no", "Effective from": new Date(2026, 2, 1) });
check("ZA: an Effective-from Date cell keeps its calendar day too", effRow.rows[0]?.payload.effectiveFrom === "2026-03-01");
check("ZA: a text YYYY-MM-DD date of birth is unchanged", parse({ [dobHeader]: "1990-05-15" }).rows[0]?.dateOfBirth === "1990-05-15");
check("ZA: an ambiguous day/month text date of birth is still refused", /ambiguous/.test(parse({ [dobHeader]: "05/06/1990" }).errors.join(" ")));

if (failures.length) { console.error("za-profile-import validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("za-profile-import validation passed");
