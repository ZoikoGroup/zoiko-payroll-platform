// Item 4: Policy -> Integrations -> Attendance switches take effect in the UI (the API refuses the same writes - see tests/test_attendance_sources.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { attendanceSourceFlags, noAttendanceSource, visibleAttendanceTabs } from "../src/modules/payroll/Attendance/attendanceSources.js";

const tabs = [{ id: "overview" }, { id: "bulk" }, { id: "records" }];
const row = (providerKey, enabled) => ({ category: "attendance", providerKey, enabled });
const ids = (f) => visibleAttendanceTabs(tabs, f).map((t) => t.id);

let f = attendanceSourceFlags(undefined);
assert.deepEqual(f, { manual: true, csvImport: true }, "no rows -> shipped default ON");
assert.deepEqual(ids(f), ["overview", "bulk", "records"], "Upload Sheet is inside Bulk, not a tab");

f = attendanceSourceFlags([row("manual_attendance", false), row("csv_import", true)]);
assert.deepEqual(ids(f), ["overview", "bulk", "records"], "Manual OFF: Bulk stays for Upload Sheet");
f = attendanceSourceFlags([row("manual_attendance", true), row("csv_import", false)]);
assert.deepEqual(ids(f), ["overview", "bulk", "records"], "CSV OFF: Bulk stays for the generator");

f = attendanceSourceFlags([row("manual_attendance", false), row("csv_import", false), row("zoiko_time", true), row("biometric", true)]);
assert.deepEqual(ids(f), ["overview", "records"], "both OFF hides Bulk");
assert.equal(noAttendanceSource(f), true, "Zoiko Time / Biometric never count as a source");
assert.equal(noAttendanceSource(attendanceSourceFlags([row("manual_attendance", false)])), false, "CSV still on -> a source exists");

const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
const upload = readFileSync(new URL("../src/modules/payroll/Attendance/UploadSheet.jsx", import.meta.url), "utf8");
assert.ok(page.includes("visibleAttendanceTabs(tabs, sourceFlags)") && page.includes('activeTab === "bulk" && !noAttendanceSource(sourceFlags)') && !page.includes('id: "upload"') && !page.includes('id: "overtime"'));
assert.ok(page.includes('["upload", "Upload Sheet"]'), "Upload Sheet is always offered in Bulk");
assert.ok(page.includes('bulkMode === "upload" && (sourceFlags.csvImport ? (') && page.includes('testId="csv-import-off"') && page.includes('navigate("/payroll/policy?tab=integrations")'), "CSV OFF: says so and links to the switch");
assert.ok(page.includes('bulkMode !== "upload" && sourceFlags.manual && (') && page.includes('testId="bulk-manual-off"'), "Manual OFF: the generator says so");
assert.ok(page.includes('data-testid="no-attendance-source-banner"') && page.includes("NO_SOURCE_BANNER"));
assert.ok(page.includes("disabled={saving || !sourceFlags.manual}"), "single-day save follows Manual");
assert.ok(upload.split('source: "csv_import"').length - 1 === 2, "the upload preview and save both send source=csv_import");
const svc = readFileSync(new URL("../src/service/payrollService.js", import.meta.url), "utf8");
assert.ok(svc.includes("...(source ? { source } : {})"));
console.log("attendance sources validation passed");
