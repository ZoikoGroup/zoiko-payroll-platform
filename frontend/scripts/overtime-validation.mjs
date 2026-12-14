// Overtime UI wiring (item 5): policy rate section, Attendance > Overtime tab, run-preview earning line.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { formatMinutes, pendingDecisions, rowKey } from "../src/modules/payroll/Attendance/overtimeView.js";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const pol = read("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx");
const att = read("../src/modules/payroll/Attendance/AttendancePage.jsx");
const runs = read("../src/modules/payroll/PayRollRuns/RunsTable.jsx");
const svc = read("../src/service/payrollService.js");

assert.ok(pol.includes('data-testid="overtime-rate"') && pol.includes("overtimeMultiplier") && pol.includes("Set an overtime rate"));
assert.ok(pol.includes('data-testid="overtime-base"') && pol.includes("overtimeBase: payload.overtimeRule.overtimeBase || null"), "Overtime base selectable, blank = default");
assert.ok(pol.includes("overtimeBasis: payload.overtimeRule.overtimeBasis || null"), "blank basis clears to null, never a guess");
assert.ok(att.includes('id: "overtime"') && att.includes("<OvertimeTab"), "Overtime tab present");
assert.ok(svc.includes('"/api/payroll/overtime/decisions"') && svc.includes('"/api/payroll/overtime"'));
assert.ok(runs.includes('data-testid="overtime-line"') && runs.includes("emp.overtimeLabel"), "run preview shows its own overtime line");

assert.equal(formatMinutes(150), "2 h 30 min");
const items = [
  { employeeId: 1, unit: "day", key: "2026-01-05", status: "pending", overtimeMinutes: 120 },
  { employeeId: 1, unit: "day", key: "2026-01-06", status: "approved", overtimeMinutes: 60 },
];
const sel = new Set(items.map(rowKey));
assert.deepEqual(pendingDecisions(items, sel, "approve"), [{ employeeId: 1, unit: "day", key: "2026-01-05", action: "approve", overtimeMinutes: 120 }], "bulk approve touches pending rows only");
console.log("overtime validation passed");
