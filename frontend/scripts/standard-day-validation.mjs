// Standard working day lives in Payroll Policy only (item 6).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const att = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
const pol = readFileSync(new URL("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx", import.meta.url), "utf8");
assert.ok(!att.includes("setStandardHoursPerDay"), "no editable day-length state on the Attendance page");
assert.ok(!att.includes("1 Day = ? Hours"), "old editable field removed");
assert.ok(att.includes('data-testid="standard-day-readonly"') && att.includes("Change in Policy") && att.includes('navigate("/payroll/policy")'));
assert.ok(att.includes("policy.standardDayEffectiveMinutes"), "effective day read from the policy API");
assert.ok(pol.includes('"standardDayMinutes"') && pol.includes("Standard working day") && pol.includes("1 working day ="));
assert.ok(pol.includes('payload.standardDayMinutes = toNumberOrNull'), "saved as minutes, null clears it");
console.log("standard-day validation passed");
