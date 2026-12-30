// Standard working day lives in Payroll Policy only (item 6); since Plan C (2026-12-29) on Employee Categories, behind "Working hours come from".
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const att = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
const pol = ["PayrollPolicyPage", "WorkingHoursCard", "EmployeeCategoriesTab"].map((f) => readFileSync(new URL(`../src/modules/payroll/PayrollPolicy/${f}.jsx`, import.meta.url), "utf8")).join("\n");
assert.ok(!att.includes("setStandardHoursPerDay"), "no editable day-length state on the Attendance page");
assert.ok(!att.includes("1 Day = ? Hours"), "old editable field removed");
assert.ok(att.includes('data-testid="standard-day-readonly"') && att.includes("Change in Policy") && att.includes('navigate("/payroll/policy?tab=categories")'));
assert.ok(att.includes("policy.standardDayEffectiveMinutes"), "effective day read from the policy API");
assert.ok(pol.includes('"standardDayMinutes"') && pol.includes("Standard working day") && pol.includes("Daily hours"));
assert.ok(pol.includes('payload.standardDayMinutes = toNumberOrNull'), "saved as minutes, null clears it");
// Editable: local text state (a field can be emptied while typing), valid totals go to the draft, "Use default" clears the override.
assert.ok(pol.includes("function DailyHours") && pol.includes("<DailyHours"), "daily hours editor used on Employee Categories");
assert.ok(pol.includes('payload.standardMinimumMinutes = toNumberOrNull') && pol.includes('payload.standardGraceMinutes = toNumberOrNull'), "minimum and grace saved, null = default");
assert.ok(pol.includes('testId="standard-minimum-hours"') && pol.includes('testId="standard-grace-minutes"') && pol.includes("Math.floor(standard / 2)"), "minimum defaults to half the day");
assert.ok(pol.includes("const [hours, setHours] = useState(") && pol.includes("const [minutes, setMinutes] = useState("), "inputs hold their own text");
assert.ok(pol.includes("onChange(total)") && pol.includes("onChange(null)") && pol.includes('data-testid="standard-day-use-default"') && pol.includes(">Use default<"));
assert.ok(pol.includes("Default from country:") && pol.includes("countryCodes={entitled}"), "help text names the country default and code");
assert.ok(!pol.includes('setDraftField("standardDayMinutes", total > 0 ? total : null)'), "old snap-back-to-default setter removed");
console.log("standard-day validation passed");
