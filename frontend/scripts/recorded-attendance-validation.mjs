// Employees with records sort first in the entry lists. The "Recorded attendance" card was removed from Overview (2026-12-22) and is shown on no tab.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { recordedIdSet, sortRecordedFirst } from "../src/modules/payroll/Attendance/recordedAttendance.js";

const rows = [{ employeeId: 2, name: "B", totalDays: 3 }, { employeeId: 5, name: "E", totalDays: 0 }, { employeeId: 1, name: "A", totalDays: 1 }];
const ids = recordedIdSet(rows);
assert.deepEqual([...ids].sort(), [1, 2], "employees with 0 days are not 'recorded'");
const roster = [{ employeeId: 5 }, { employeeId: 1 }, { employeeId: 7 }, { employeeId: 2 }];
assert.deepEqual(sortRecordedFirst(roster, ids).map((e) => e.employeeId), [1, 2, 5, 7], "recorded first, rest keep their order");
assert.deepEqual(sortRecordedFirst(roster, new Set()).map((e) => e.employeeId), [5, 1, 7, 2], "nothing recorded -> order unchanged");

const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
assert.ok(!page.includes("RecordedAttendanceSection") && !page.includes("justSavedIds"), "no Recorded attendance card on any tab");
assert.ok(page.includes("Attendance for {formatDisplayDate(date)}"), "Overview keeps its entry form");
assert.ok(page.includes("setRecordedScrollKey((k) => k + 1)"), "a save still refreshes the Records / Summary lists");
assert.ok(page.includes("sortedVisibleRecords.map(") && page.includes("selectableEmployees(sortedVisibleRecords)"), "lists sort recorded first");
console.log("recorded attendance validation passed");
