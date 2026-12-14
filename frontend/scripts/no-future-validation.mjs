// Item 7: no future attendance (UI side; the API refuses future dates too - tests/test_no_future_dates.py) and the policy switch for payroll runs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chipForRange, presetRange } from "../src/modules/payroll/Attendance/periodPresets.js";
const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
const sel = readFileSync(new URL("../src/modules/payroll/Attendance/PeriodSelector.jsx", import.meta.url), "utf8");
const pol = readFileSync(new URL("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx", import.meta.url), "utf8");

assert.ok(!page.includes("+ Tomorrow") && !page.includes("+ Next Week"), "future shortcuts removed");
assert.ok(!/pre-schedule/i.test(page) && !page.includes("Scheduled — upcoming day"), "pre-schedule tip and badge removed");
assert.ok(page.includes("max={todayStr()}") && page.includes("clampToToday("), "bulk date inputs capped at today");
assert.ok(page.includes('maxDate={todayStr()}'), "calendars capped at today");
assert.ok(page.includes("Attendance can't be recorded for future dates"), "save guard message");
assert.ok(sel.includes("disabled={Boolean(maxDate && c.date > maxDate)}") && sel.includes("if (maxDate && date > maxDate) return;"), "future calendar days cannot be selected");

// chips clamp to today, and the highlighted chip still matches the clamped range
const today = new Date(2026, 11, 14);
const month = presetRange("this_month", today); // Dec 1 - Dec 31
assert.equal(month.end, "2026-12-31");
assert.notEqual(chipForRange({ start: "2026-12-01", end: "2026-12-14" }, today, [], "2026-12-14"), "custom", "clamped this-month range still highlights its chip (pay period = calendar month without runs)");
assert.equal(chipForRange({ start: "2026-12-01", end: "2026-12-14" }, today), "custom", "without a cap it is a custom range");

// Payroll Policy switch
assert.ok(pol.includes("Allow payroll before the period ends") && pol.includes("allowPayrollBeforePeriodEnd"), "policy switch present and saved");
assert.ok(pol.includes("policy.allowPayrollBeforePeriodEnd === true"), "default OFF");
console.log("no-future validation passed");
