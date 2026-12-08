// South Africa statutory profile panel: Effective from default and the open-run warning (+ later: bulk import, test filler, self-approval wiring).
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const check = (name, ok) => { if (!ok) failures.push(name); };

const d = await import(pathToFileURL(resolve(SRC, "modules/payroll/Payroll_Employees/zaProfileDates.js")).href);
check("tax-year start before 1 March is the previous year's 1 March", d.currentTaxYearStart(new Date(2026, 1, 10)) === "2025-03-01");
check("tax-year start on / after 1 March is this year's", d.currentTaxYearStart(new Date(2026, 2, 1)) === "2026-03-01" && d.currentTaxYearStart(new Date(2026, 11, 8)) === "2026-03-01");
check("a long-serving employee defaults to the tax-year start, not today", d.defaultEffectiveFrom("2020-01-01", new Date(2026, 11, 8)) === "2026-03-01");
check("a recent joiner defaults to the joining date", d.defaultEffectiveFrom("2026-07-15", new Date(2026, 11, 8)) === "2026-07-15");
check("no joining date falls back to the tax-year start", d.defaultEffectiveFrom(null, new Date(2026, 11, 8)) === "2026-03-01");
check("an ISO datetime joining date is compared by its date part", d.defaultEffectiveFrom("2026-07-15T00:00:00Z", new Date(2026, 11, 8)) === "2026-07-15");
const runs = [{ id: 1, status: "Draft", payDate: "2026-11-30", periodLabel: "Nov" }, { id: 2, status: "Paid", payDate: "2026-10-31" },
  { id: 3, status: "Review", pay_date: "2026-12-31" }];
check("a date after an open run's pay date warns for that run only", d.runsNotCovered("2026-12-08", runs).map((r) => r.id).join() === "1");
check("a date on or before every open pay date does not warn", d.runsNotCovered("2026-11-30", runs).length === 0);

const panel = read("modules/payroll/Payroll_Employees/SouthAfricaStatutoryProfilePanel.jsx");
check("the panel no longer defaults Effective from to today", !/todayISO/.test(panel) && /useState\(\(\) => defaultEffectiveFrom\(employee\?\.dateOfJoining\)\)/.test(panel));
check("the panel shows the open-run warning", /data-testid="za-effective-warning"/.test(panel) && /runsNotCovered\(effectiveFrom, runs\)/.test(panel));

if (failures.length) { console.error("za-profile-ui validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("za-profile-ui validation passed");
