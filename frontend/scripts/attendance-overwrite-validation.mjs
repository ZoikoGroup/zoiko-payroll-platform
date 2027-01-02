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
assert.ok(svc.includes('"/api/payroll/attendance/conflicts"') && svc.includes("saveAttendanceRecords(batch, { mode, reason, source, skipLocked })"), "mode + reason sent");
// Approved / paid run: skip only the locked employees and save the rest (2026-12-31).
{
  const g = await import("../src/modules/payroll/Attendance/overwriteGuard.js");
  const summary = { blocked: true, employeesChecked: 54, employees: [{ employeeId: 1, existingDays: 0, lockedDays: 22 }] };
  const opt = g.lockedSkipOptions(summary);
  assert.ok(opt.canSkip && opt.lockedEmployees === 1 && opt.lockedDays === 22 && opt.otherEmployees === 53 && !opt.othersHaveExisting,
    "one locked employee of 54: offer to save the other 53");
  assert.equal(g.lockedSkipOptions({ blocked: true, employeesChecked: 1, employees: [{ employeeId: 1, lockedDays: 3 }] }).canSkip, false,
    "everyone locked: nothing to save, no skip button");
  assert.ok(g.lockedSkipOptions({ ...summary, employees: [...summary.employees, { employeeId: 2, existingDays: 4, lockedDays: 0 }] }).othersHaveExisting,
    "unlocked employees with saved days still choose overwrite or fill empty");
  assert.deepEqual(g.parseOverwriteChoice("skip_locked:fill_empty"), { mode: "fill_empty", skipLocked: true });
  assert.deepEqual(g.parseOverwriteChoice("skip_locked:overwrite"), { mode: "overwrite", skipLocked: true });
  assert.deepEqual(g.parseOverwriteChoice("fill_empty"), { mode: "fill_empty", skipLocked: false });
  assert.equal(g.lockedSkippedNotice({ lockedSkipped: [] }), "");
  assert.equal(g.lockedSkippedNotice({ lockedSkipped: [{ days: 22, message: "Gollapally Venu: 22 days not saved. Sep 2026 payroll (SO1PY202612004) is already Paid. Reopen or correct that run to change this attendance." }] }),
    "22 days for 1 employee in an approved payroll run were not saved. Gollapally Venu: 22 days not saved. Sep 2026 payroll (SO1PY202612004) is already Paid. Reopen or correct that run to change this attendance.");
  const reason = "Sep 2026 payroll (SO1PY202612004) is already Paid for 1 of these employee(s) — reopen or correct the run first.";
  const grouped = g.groupLockedProblems([
    { Employee: "Gollapally Venu", Date: "2026-09-16", Reason: reason }, { Employee: "Gollapally Venu", Date: "2026-09-15", Reason: reason },
    { Employee: "Gollapally Venu", Date: "2026-09-30", Reason: reason }, { Employee: "Asha", Date: "2026-09-15", Reason: "Not an active employee" },
  ]);
  assert.equal(grouped.length, 2, "one line per locked employee, other problems unchanged");
  assert.equal(grouped[0].Date, "2026-09-15 – 2026-09-30 (3 days)");
  const dialog = readFileSync(new URL("../src/modules/payroll/Attendance/OverwriteDialog.jsx", import.meta.url), "utf8");
  assert.ok(dialog.includes("Skip locked employees and save the rest") && dialog.includes('resolve("skip_locked:overwrite")'), "dialog offers the skip");
  assert.ok(svc.includes("skip_locked: true"), "the save sends skip_locked");
}

console.log("attendance overwrite validation passed");
