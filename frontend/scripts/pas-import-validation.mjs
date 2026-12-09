// Part 2: PAS bulk import (template, parser, validation preview before saving, deep link) and the SIRET check on the establishment form.
// The regression block below needs a zone east of UTC; pin it before any Date is created.
process.env.TZ = "Asia/Kolkata";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const dir = "modules/payroll/EmployerStatutory/";
const pas = await import(pathToFileURL(resolve(SRC, `${dir}pasImport.js`)).href);
const siret = await import(pathToFileURL(resolve(SRC, `${dir}siret.js`)).href);
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

const employees = [{ id: 1, employeeCode: "E1", name: "Alice" }, { id: 2, employeeCode: "E2", name: "Bob" }];
const tpl = pas.pasTemplateAoa(employees);
check("template: one row per employee with ID and name, personalised by default", tpl.length === 3 && tpl[1][0] === "E1" && tpl[1][1] === "Alice" && tpl[1][2] === "PERSONALIZED");
check("template has the columns the brief names (employee ID, rate %, effective from, DGFiP reference)", ["Employee ID", "Rate %", "Effective from", "DGFiP reference"].every((h) => tpl[0].includes(h)));
check("an untouched template row is skipped silently", pas.parsePasAoa(tpl, employees).rows.length === 0 && pas.parsePasAoa(tpl, employees).errors.length === 0);

const filled = [tpl[0],
  ["E1", "Alice", "PERSONALIZED", "7,5", "2026-12-01", "DG-1", "CRM-1", "2026-11-25", ""],
  ["E2", "Bob", "NEUTRAL", "", "1 Dec 2026", "", "", "", ""]];
const ok = pas.parsePasAoa(filled, employees);
check("a personalised row becomes the API payload (comma decimal accepted)", ok.rows[0].payload.employeeId === 1 && ok.rows[0].payload.ratePct === "7.5" && ok.rows[0].payload.dgfipRateId === "DG-1" && ok.rows[0].payload.receivedDate === "2026-11-25");
check("a neutral row carries no percentage or DGFiP id and reads a month-name date", ok.rows[1].payload.rateType === "NEUTRAL" && ok.rows[1].payload.ratePct === null && ok.rows[1].payload.dgfipRateId === null && ok.rows[1].payload.effectiveFrom === "2026-12-01");

// Dates: only unambiguous formats. 12/01/2026 once stored 2026-01-12 when 1 December was meant; it is refused now, naming row and column.
const dates = await import(pathToFileURL(resolve(SRC, `${dir}pasDates.js`)).href);
const slash = pas.parsePasAoa([tpl[0], ["E1", "Alice", "PERSONALIZED", "7", "12/01/2026", "DG-1", "CRM-1", "2026-11-25", ""]], employees);
check("a slash date is refused as ambiguous, with its row and column, and nothing is guessed", slash.rows.length === 0 && /^Row 2, column Effective from: .*ambiguous/.test(slash.errors[0]));
const slashRecv = pas.parsePasAoa([tpl[0], ["E1", "Alice", "PERSONALIZED", "7", "2026-12-01", "DG-1", "CRM-1", "11/25/2026", ""]], employees);
check("the received date is checked the same way", /^Row 2, column Date received: .*ambiguous/.test(slashRecv.errors[0]));
check("YYYY-MM-DD and a month-name date mean the same day", dates.parseUnambiguousDate("2026-12-01").iso === "2026-12-01" && dates.parseUnambiguousDate("1 Dec 2026").iso === "2026-12-01" && dates.parseUnambiguousDate("1 December 2026").iso === "2026-12-01" && dates.parseUnambiguousDate("1-Dec-2026").iso === "2026-12-01");
check("1 December and 12 January are different dates", dates.parseUnambiguousDate("1 Dec 2026").iso !== dates.parseUnambiguousDate("12 Jan 2026").iso && dates.parseUnambiguousDate("12 Jan 2026").iso === "2026-01-12");
check("an impossible date is refused", dates.parseUnambiguousDate("31 Feb 2026").error && dates.parseUnambiguousDate("2026-13-01").error);
check("the long form shows the month name", dates.formatLongDate("2026-12-01") === "1 December 2026" && dates.formatLongDate("2026-01-12") === "12 January 2026");
check("an Excel date cell is read", pas.parsePasAoa([tpl[0], ["E1", "Alice", "PERSONALIZED", "7", new Date("2026-12-01T00:00:00Z"), "DG-1", "CRM-1", new Date("2026-11-25T00:00:00Z"), ""]], employees).rows[0]?.payload.effectiveFrom === "2026-12-01");

const bad = pas.parsePasAoa([tpl[0], ["E9", "", "PERSONALIZED", "5", "2026-12-01", "x", "y", "2026-11-25", ""], ["E1", "", "PERSONALIZED", "150", "2026-12-01", "", "", "", ""]], employees);
check("every problem names its row and column", bad.errors.some((e) => e.startsWith("Row 2, column Employee ID")) && bad.errors.some((e) => e.startsWith("Row 3, column Rate %")) && bad.errors.some((e) => e.startsWith("Row 3, column DGFiP reference")));
check("a missing required heading is one clear error", pas.parsePasAoa([["a", "b"]], employees).errors[0].includes("Employee ID"));
check("old camelCase headings still work", pas.parsePasAoa([["employeeCode", "ratePct", "effectiveFrom", "dgfipRateId", "crmReference", "receivedDate"], ["E1", "5", "2026-12-01", "d", "c", "2026-11-01"]], employees).rows.length === 1);
check("csv reader handles quotes and commas", JSON.stringify(pas.csvToAoa('a,"b,c"\n1,2\n')) === JSON.stringify([["a", "b,c"], ["1", "2"]]));

check("SIRET: a valid number passes", siret.siretProblem("55210055400021") === null);
check("SIRET: a mistyped digit fails the Luhn test", /Luhn/.test(siret.siretProblem("55210055400022")));
check("SIRET: wrong length is refused first", /14 digits/.test(siret.siretProblem("123")));
check("SIRET: spaces are ignored", siret.siretProblem("552 100 554 00021") === null);
check("SIRET: La Poste rule (digit sum multiple of 5)", siret.siretProblem("35600000000015") === null && siret.siretProblem("35600000000016") !== null);

const sec = read(`${dir}FrancePasRatesSection.jsx`);
check("upload is validated on the server (dry run) before anything is stored", sec.includes("importFrancePasRates(parsed.rows.map((r) => r.payload), true)") && sec.includes("Check before saving"));
check("saving is a second, explicit step", sec.includes("submitPreview") && sec.includes("for approval"));
check("the readiness card deep link opens the import panel (?import=1)", sec.includes('params.get("import") === "1"'));
check("a template can be downloaded as Excel and CSV", sec.includes("Template (Excel)") && sec.includes("Template (CSV)"));
// Org Admin approval: the confirmation, "Approve all", the audit mode badge and the page text.
check("single entry is 'Save & approve', behind the confirmation dialog", sec.includes('submitLabel="Save & approve"') && sec.includes("saveAndApprove") && sec.includes("PasApprovalDialog"));
check("the entry form is dry-run checked first (range and provenance) and nothing is stored before the confirmation", sec.indexOf("importFrancePasRates([payload], true)") > 0 && sec.indexOf("importFrancePasRates([payload], true)") < sec.indexOf("enterFrancePasRate(review.payload)"));
check("the import preview has 'Approve all N rates' and still lets the rows be saved without approving", sec.includes("Approve all {preview.server?.accepted.length || 0} rates") && sec.includes("without approving"));
check("rates already awaiting approval can be approved by the Org Admin who entered them ('Approve all N' and per row)", sec.includes('data-testid="pas-awaiting"') && sec.includes("askApproval([r])") && !sec.includes("A different user must approve"));
check("every approval carries the confirmation tick to the server", sec.includes("decideFrancePasRate(id, \"approve\", null, confirmed)"));
const dlg = read(`${dir}PasApprovalDialog.jsx`);
check("the dialog shows employee, rate, applies-from date and DGFiP reference, and needs the tick", ["Employee", "Rate", "Applies from", "DGFiP reference"].every((h) => dlg.includes(h)) && dlg.includes("I have checked") && dlg.includes("against the DGFiP rate return") && dlg.includes("disabled={!checked || busy}"));
check("the list shows a 'Self-approved' badge", sec.includes("Self-approved") && sec.includes("SELF_APPROVED"));
check("page text: an Org Admin approves; the 'different person' sentence is gone", sec.includes("An Org Admin approves each rate before payroll uses it. Entries and approvals are recorded in the audit trail.") && !sec.includes("A different person must approve it before payroll uses it"));
check("no native mm/dd/yyyy date input remains on the PAS form", !/type="date"/.test(sec) && read(`${dir}PasDateInput.jsx`).includes("MONTH_NAMES"));
check("the API sends the confirmation", read(`${dir}employerStatutoryApi.js`).includes("{ decision, reason: reason || null, confirmed }"));
const est = read(`${dir}FranceEstablishmentsSection.jsx`);
check("the establishment form validates the SIRET with the Luhn check", est.includes("siretProblem(siret)"));
check("?open=setup opens the establishment form, or the rate period form when an establishment exists", est.includes('params.get("open") === "setup"') && est.includes("estShown") && est.includes("rateShown"));
const tab = read(`${dir}FranceTab.jsx`);
check("?section= picks the France section", tab.includes('params.get("section")'));
check("?tab=fr picks the tab", read(`${dir}EmployerStatutoryPage.jsx`).includes('urlParams.get("tab")'));

// Regression: a spreadsheet date cell is a Date at LOCAL midnight. East of UTC, toISOString() returns the PREVIOUS day (1 April read as 31 March).
// parseUnambiguousDate (shared) now reads it through the time-zone-safe normalizeDateValue.
const localMidnight = new Date(2026, 3, 1);
check("test setup: in this zone local midnight's UTC day is the previous day (the old off-by-one is reproducible)", localMidnight.toISOString().slice(0, 10) === "2026-03-31");
const dateRow = pas.parsePasAoa([tpl[0], ["E1", "Alice", "PERSONALIZED", "7", new Date(2026, 11, 1), "DG-1", "CRM-1", new Date(2026, 10, 25), new Date(2027, 11, 31)]], employees);
check("FR PAS: Date cells (Effective from, Date received, Effective to) at local midnight keep their calendar day", dateRow.errors.length === 0
  && dateRow.rows[0]?.payload.effectiveFrom === "2026-12-01" && dateRow.rows[0]?.payload.receivedDate === "2026-11-25" && dateRow.rows[0]?.payload.effectiveTo === "2027-12-31");
check("shared parseUnambiguousDate: a Date reads as its own calendar day; an invalid Date is refused", dates.parseUnambiguousDate(localMidnight).iso === "2026-04-01" && Boolean(dates.parseUnambiguousDate(new Date(NaN)).error));

if (failures.length) { console.error(`pas-import validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("pas-import validation passed");
