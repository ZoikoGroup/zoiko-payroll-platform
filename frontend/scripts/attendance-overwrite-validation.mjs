// Overwrite-check wording and decisions for Attendance saves (item 2).
import assert from "node:assert/strict";
import { conflictDecision, conflictHeadline, recalcBanner, rangeLabel } from "../src/modules/payroll/Attendance/overwriteGuard.js";

assert.equal(conflictDecision({ hasConflicts: false, blocked: false }), "none");
assert.equal(conflictDecision({ hasConflicts: true, blocked: false }), "ask");
assert.equal(conflictDecision({ hasConflicts: true, blocked: true }), "block");
assert.equal(conflictDecision({ hasConflicts: false, blocked: true }), "block");
assert.equal(rangeLabel("2026-01-01", "2026-01-31"), "Jan 2026");
assert.equal(rangeLabel("2026-01-20", "2026-02-05"), "Jan 2026 – Feb 2026");
assert.equal(
  conflictHeadline({ totalEmployeesWithRecords: 12, totalExistingDays: 240 }, "2026-01-01", "2026-01-31"),
  "Attendance already exists for 12 employees in Jan 2026 (240 days).",
);
assert.equal(conflictHeadline({ totalEmployeesWithRecords: 1, totalExistingDays: 1 }, "2026-01-05", "2026-01-05"), "Attendance already exists for 1 employee in Jan 2026 (1 day).");
assert.equal(recalcBanner([]), "");
assert.equal(recalcBanner([{ periodStart: "2026-01-01" }, { periodStart: "2026-01-01" }]), "Recalculate the Jan 2026 run — attendance changed after it was prepared.");

// All three save paths share the conflict flow (source checks).
import { readFileSync } from "node:fs";
const att = ["AttendancePage.jsx", "UploadSheet.jsx"].map((f) => readFileSync(new URL(`../src/modules/payroll/Attendance/${f}`, import.meta.url), "utf8")).join("\n");
assert.ok(att.includes('saveWithOverwriteGuard(toSave)'), "bulk generate guarded");
assert.ok(att.includes('reason: "records grid overwrite"'), "records grid guarded with its reason");
assert.ok(att.includes('reason: "upload sheet overwrite"'), "upload sheet guarded with its reason");
assert.ok(!att.includes("promptOnOverwrite: false"), "no save path skips the dialog");
assert.ok(!att.includes("pendingOverrideRows"), "generic upload confirm removed");
const svc = readFileSync(new URL("../src/service/payrollService.js", import.meta.url), "utf8");
assert.ok(svc.includes('"/api/payroll/attendance/conflicts"') && svc.includes("saveAttendanceRecords(batch, { mode, reason, source })"), "mode + reason sent");
console.log("attendance overwrite validation passed");
