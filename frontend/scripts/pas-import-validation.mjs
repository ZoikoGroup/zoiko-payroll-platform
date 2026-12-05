// Part 2: PAS bulk import (template, parser, validation preview before saving, deep link) and the SIRET check on the establishment form.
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
  ["E2", "Bob", "NEUTRAL", "", "01/12/2026", "", "", "", ""]];
const ok = pas.parsePasAoa(filled, employees);
check("a personalised row becomes the API payload (comma decimal accepted)", ok.rows[0].payload.employeeId === 1 && ok.rows[0].payload.ratePct === "7.5" && ok.rows[0].payload.dgfipRateId === "DG-1" && ok.rows[0].payload.receivedDate === "2026-11-25");
check("a neutral row carries no percentage or DGFiP id and reads dd/mm/yyyy", ok.rows[1].payload.rateType === "NEUTRAL" && ok.rows[1].payload.ratePct === null && ok.rows[1].payload.dgfipRateId === null && ok.rows[1].payload.effectiveFrom === "2026-12-01");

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
const est = read(`${dir}FranceEstablishmentsSection.jsx`);
check("the establishment form validates the SIRET with the Luhn check", est.includes("siretProblem(siret)"));
check("?open=setup opens the establishment form, or the rate period form when an establishment exists", est.includes('params.get("open") === "setup"') && est.includes("estShown") && est.includes("rateShown"));
const tab = read(`${dir}FranceTab.jsx`);
check("?section= picks the France section", tab.includes('params.get("section")'));
check("?tab=fr picks the tab", read(`${dir}EmployerStatutoryPage.jsx`).includes('urlParams.get("tab")'));

if (failures.length) { console.error(`pas-import validation FAILED:\n- ${failures.join("\n- ")}`); process.exit(1); }
console.log("pas-import validation passed");
