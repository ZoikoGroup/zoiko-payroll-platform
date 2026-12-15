// Item 7: attendance period presets, Custom From / To inputs, per-user memory with failing storage.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as P from "../src/modules/payroll/Attendance/periodPresets.js";

const today = new Date(2026, 11, 14); // Mon 14 Dec 2026
assert.deepEqual(P.presetRange("this_month", today), { start: "2026-12-01", end: "2026-12-31" });
assert.deepEqual(P.presetRange("last_month", today), { start: "2026-11-01", end: "2026-11-30" });
assert.deepEqual(P.presetRange("this_week", today), { start: "2026-12-14", end: "2026-12-20" });
assert.deepEqual(P.presetRange("this_pay_period", today), { start: "2026-12-01", end: "2026-12-31" }, "no runs -> calendar month");
const runs = [{ start: "2026-12-01", end: "2026-12-15" }, { start: "2026-11-16", end: "2026-11-30" }];
assert.deepEqual(P.presetRange("this_pay_period", today, runs), runs[0]);
assert.deepEqual(P.presetRange("last_pay_period", today, runs), runs[1], "pay periods come from payroll runs when present");
assert.equal(P.chipForRange({ start: "2026-12-01", end: "2026-12-31" }, today), "this_pay_period".replace("this_pay_period", "this_pay_period"));
assert.equal(P.chipForRange({ start: "2026-12-03", end: "2026-12-09" }, today), "custom");

// per-user memory: round trip, per-user keys, and storage that throws never breaks anything
const mem = new Map(); const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
P.savePeriod("u1", { start: "2026-11-01", end: "2026-11-30" }, store);
assert.deepEqual(P.loadSavedPeriod("u1", store), { start: "2026-11-01", end: "2026-11-30" });
assert.equal(P.loadSavedPeriod("u2", store), null);
const bad = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("quota"); } };
assert.equal(P.loadSavedPeriod("u1", bad), null); P.savePeriod("u1", { start: "a", end: "b" }, bad);
mem.set("zoiko_attendance_period_u3", "{not json"); assert.equal(P.loadSavedPeriod("u3", store), null);

// wiring
const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
assert.ok(page.includes("<PeriodSelector") && page.includes("savePeriod(") && page.includes("loadSavedPeriod("));
assert.ok(!page.includes("TIME_RANGES.map"), "old 1W/1M/4M chips replaced");

// Records + Summary: chips, From / To inputs for Custom only. No calendar, coverage legend or day-by-day grid on any tab.
const selector = readFileSync(new URL("../src/modules/payroll/Attendance/PeriodSelector.jsx", import.meta.url), "utf8");
assert.ok(page.includes('testId="summary-period-selector"') && page.split("<PeriodSelector").length - 1 === 2, "only Records and Summary use the selector");
assert.ok(selector.includes('{active === "custom" && <CustomRangeInputs'), "From / To inputs only for Custom");
assert.ok(!/coverage|calendar/i.test(selector) && !page.includes("AttendanceGrid") && !page.includes("coverageByDay"), "calendar, coverage and day-by-day grid removed");
assert.ok(!page.includes('testId="bulk-period-picker"') && !page.includes('data-testid="bulk-calendar"'), "Bulk has no inline calendar: plain Start/End date inputs");
assert.ok(!page.includes('type="date"\n              value={date}'), "Overview native date input replaced");
// Bulk: Single / All again (default Single)
import { resolveBulkTargetIds } from "../src/modules/payroll/Attendance/employeeSelection.js";
const roster = [{ employeeId: 1 }, { employeeId: 2 }, { employeeId: 3 }];
assert.deepEqual(resolveBulkTargetIds("all", [], roster), [1, 2, 3], "All Employees = every active employee, no list");
assert.deepEqual(resolveBulkTargetIds("single", [2, 9], roster), [2], "Single = the checked employees still active");
assert.deepEqual(resolveBulkTargetIds("single", [], roster), []);
assert.ok(page.includes('useState("single")') && page.includes("data-testid={`bulk-mode-${value}`}") && page.includes('["all", "All Employees"]') && page.includes('["single", "Selected Employees"]') && page.includes('data-testid="bulk-all-count"'));
assert.ok(page.includes("{bulkMode === \"single\" ? (") && page.includes("<EmployeeMultiSelect"), "checklist only in Single mode");
console.log("attendance period validation passed");
