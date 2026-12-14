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
console.log("attendance overwrite validation passed");
