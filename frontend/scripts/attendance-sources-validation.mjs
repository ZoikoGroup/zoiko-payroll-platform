// Item 4: Policy -> Integrations -> Attendance switches take effect in the UI (the API refuses the same writes - see tests/test_attendance_sources.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { attendanceSourceFlags, noAttendanceSource, visibleAttendanceTabs } from "../src/modules/payroll/Attendance/attendanceSources.js";

const tabs = [{ id: "overview" }, { id: "bulk" }, { id: "upload" }, { id: "records" }];
const row = (providerKey, enabled) => ({ category: "attendance", providerKey, enabled });
const ids = (f) => visibleAttendanceTabs(tabs, f).map((t) => t.id);

let f = attendanceSourceFlags(undefined);
assert.deepEqual(f, { manual: true, csvImport: true }, "no rows -> shipped default ON");
assert.deepEqual(ids(f), ["overview", "bulk", "upload", "records"], "ON -> available as today");

f = attendanceSourceFlags([row("manual_attendance", false), row("csv_import", true)]);
assert.deepEqual(ids(f), ["overview", "upload", "records"], "Manual OFF hides Bulk");
f = attendanceSourceFlags([row("manual_attendance", true), row("csv_import", false)]);
assert.deepEqual(ids(f), ["overview", "bulk", "records"], "CSV OFF hides Upload Sheet");

f = attendanceSourceFlags([row("manual_attendance", false), row("csv_import", false), row("zoiko_time", true), row("biometric", true)]);
assert.equal(noAttendanceSource(f), true, "Zoiko Time / Biometric never count as a source");
assert.equal(noAttendanceSource(attendanceSourceFlags([row("manual_attendance", false)])), false, "CSV still on -> a source exists");

const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
assert.ok(page.includes("visibleAttendanceTabs(tabs, sourceFlags)") && page.includes("activeTab === \"bulk\" && sourceFlags.manual") && page.includes("activeTab === \"upload\" && sourceFlags.csvImport"));
assert.ok(page.includes('data-testid="no-attendance-source-banner"') && page.includes("NO_SOURCE_BANNER"));
assert.ok(page.includes("onEditCell={sourceFlags.manual ? handleGridCellEdit : undefined}") && page.includes("disabled={saving || !sourceFlags.manual}"), "grid editing and single-day save follow Manual");
assert.ok(page.includes('source: "csv_import"'), "upload sends source=csv_import");
const svc = readFileSync(new URL("../src/service/payrollService.js", import.meta.url), "utf8");
assert.ok(svc.includes("...(source ? { source } : {})"));
console.log("attendance sources validation passed");
