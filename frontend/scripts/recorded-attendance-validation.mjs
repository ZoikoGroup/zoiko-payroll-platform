// Item 6: recorded attendance sits ABOVE the entry form; employees with records sort first; saved rows are highlighted / scrolled to.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { recordedIdSet, recordedRows, savedEmployeeIds, sortRecordedFirst } from "../src/modules/payroll/Attendance/recordedAttendance.js";

const rows = [{ employeeId: 2, name: "B", totalDays: 3 }, { employeeId: 5, name: "E", totalDays: 0 }, { employeeId: 1, name: "A", totalDays: 1 }];
const ids = recordedIdSet(rows);
assert.deepEqual([...ids].sort(), [1, 2], "employees with 0 days are not 'recorded'");
assert.deepEqual(recordedRows(rows).map((r) => r.name), ["B", "A"]);
const roster = [{ employeeId: 5 }, { employeeId: 1 }, { employeeId: 7 }, { employeeId: 2 }];
assert.deepEqual(sortRecordedFirst(roster, ids).map((e) => e.employeeId), [1, 2, 5, 7], "recorded first, rest keep their order");
assert.deepEqual(sortRecordedFirst(roster, new Set()).map((e) => e.employeeId), [5, 1, 7, 2], "nothing recorded -> order unchanged");
assert.deepEqual(savedEmployeeIds([{ employeeId: 3 }, { employeeId: 3 }, { employeeId: 4 }]), [3, 4]);

const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
const overview = page.slice(page.indexOf('activeTab === "overview" && ('));
assert.ok(overview.indexOf("<RecordedAttendanceSection") > -1 && overview.indexOf("<RecordedAttendanceSection") < overview.indexOf("Attendance for {formatDisplayDate(date)}"), "Overview: recorded section above the entry form");
const bulk = page.slice(page.indexOf('activeTab === "bulk" && sourceFlags.manual'));
assert.ok(bulk.indexOf("<RecordedAttendanceSection") > -1 && bulk.indexOf("<RecordedAttendanceSection") < bulk.indexOf("Bulk Attendance Generation"), "Bulk: recorded section above the form");
assert.ok(page.includes("setJustSavedIds(savedEmployeeIds(records))") && page.includes("setRecordedScrollKey"), "after a save: highlight + scroll");
assert.ok(page.includes("sortedVisibleRecords.map(") && page.includes("selectableEmployees(sortedVisibleRecords)"), "lists sort recorded first");
const sec = readFileSync(new URL("../src/modules/payroll/Attendance/RecordedAttendanceSection.jsx", import.meta.url), "utf8");
assert.ok(sec.includes("scrollIntoView") && sec.includes('data-testid="recorded-attendance"'));
console.log("recorded attendance validation passed");
