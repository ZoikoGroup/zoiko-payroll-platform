// Item 7: attendance period presets, range selection, coverage heatmap, grid model, per-user memory with failing storage.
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

// range selection: two clicks, order normalised, third click restarts
let sel = P.nextSelection(null, "2026-12-10");
assert.deepEqual(sel, { start: "2026-12-10", end: null });
sel = P.nextSelection(sel, "2026-12-04");
assert.deepEqual(sel, { start: "2026-12-04", end: "2026-12-10" });
assert.deepEqual(P.nextSelection(sel, "2026-12-20"), { start: "2026-12-20", end: null });

// month grid: Mondays first, whole weeks
const g = P.monthGrid(2026, 11);
assert.ok(g.every((w) => w.length === 7)); assert.equal(g[0][1].date, "2026-12-01", "1 Dec 2026 is a Tuesday"); assert.equal(g.flat().filter((c) => c.inMonth).length, 31);

// coverage levels
const cov = P.coverageByDay([{ employeeId: 1, date: "2026-12-01" }, { employeeId: 2, date: "2026-12-01" }, { employeeId: 1, date: "2026-12-02" }, { employeeId: 1, date: "2026-12-02" }], 2);
assert.equal(cov["2026-12-01"].level, 4); assert.equal(cov["2026-12-02"].count, 1); assert.equal(cov["2026-12-02"].level, 2); assert.equal(cov["2026-12-03"], undefined);

// grid
const grid = P.buildGrid([{ employeeId: 2, employeeName: "Zed", date: "2026-12-01", status: "Absent" }, { employeeId: 1, employeeName: "Amy", date: "2026-12-01", status: "present", hours: "8" }]);
assert.equal(grid[0].name, "Amy"); assert.equal(grid[1].cells["2026-12-01"].status, "absent");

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
assert.ok(page.includes("<PeriodSelector") && page.includes("<AttendanceGrid") && page.includes("savePeriod(") && page.includes("loadSavedPeriod("));
assert.ok(!page.includes("TIME_RANGES.map"), "old 1W/1M/4M chips replaced");

// grid cell edit: record built for the normal save path
const emp = { id: "7", name: "Amy" };
const rec = P.cellEditRecord(emp, "2026-12-01", "absent", { status: "present", hours: "8" });
assert.equal(rec.status, "absent"); assert.equal(rec.hours, "0"); assert.equal(rec.leaveType, null); assert.equal(rec.employeeId, "7");
assert.equal(P.cellEditRecord(emp, "2026-12-01", "present", null, 450).hours, "7.5", "new present day = the policy standard day");
assert.equal(P.cellEditRecord(emp, "2026-12-01", "present", { hours: "6" }).hours, "6");
assert.equal(P.cellEditRecord(emp, "2026-12-01", "leave", { leaveType: "Sick" }).leaveType, "Sick");
assert.ok(page.includes("handleGridCellEdit") && page.includes('saveWithOverwriteGuard([record], { reason: "records grid cell edit" })'), "cell edits use the conflict/overwrite flow");
const grid2 = readFileSync(new URL("../src/modules/payroll/Attendance/AttendanceGrid.jsx", import.meta.url), "utf8");
assert.ok(grid2.includes('data-testid="grid-cell"') && grid2.includes("onEditCell"));
// same period component on every tab
assert.ok(page.includes('testId="summary-period-selector"') && page.includes('mode="day"') && true, "Summary and Overview use the shared selector");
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
