// Item 4: Save changes / Discard live in the policy tab bar, sticky, with the unsaved count; no bottom bar; leave-page warning.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const pol = readFileSync(new URL("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx", import.meta.url), "utf8");
assert.ok(!pol.includes("<SaveBar") && !pol.includes("function SaveBar") && !pol.includes("sticky bottom-4"), "bottom bar removed");
const bar = pol.slice(pol.indexOf('data-testid="policy-tab-bar"'), pol.indexOf("{/* General */}"));
assert.ok(pol.includes("sticky top-16"), "tab bar is sticky");
assert.ok(bar.includes("{tabs.map(") && bar.includes("<SaveControls"), "Save controls sit in the same bar as the tabs (right of Integrations)");
assert.ok(bar.indexOf("{tabs.map(") < bar.indexOf("<SaveControls"));
assert.ok(pol.includes("unsaved change") && pol.includes('data-testid="policy-unsaved-count"') && pol.includes("Save changes") && pol.includes("Discard"));
assert.ok(pol.includes('addEventListener("beforeunload"') && pol.includes("You have unsaved policy changes") && pol.includes('document.addEventListener("click", onClick, true)'));
assert.ok(!pol.includes("bottom of the page"), "copy no longer points at the bottom");

// Back guard behaviour with a fake window/history
import { installBackGuard } from "../src/modules/payroll/PayrollPolicy/unsavedBackGuard.js";
function fakeWin() {
  const w = { pushes: 0, backs: 0, listeners: [], location: { href: "http://x/payroll/policy" },
    history: { pushState() { w.pushes++; }, back() { w.backs++; } },
    addEventListener(t, f) { if (t === "popstate") w.listeners.push(f); }, removeEventListener(t, f) { w.listeners = w.listeners.filter((x) => x !== f); },
    pop() { w.listeners.slice().forEach((f) => f()); } };
  return w;
}
let w = fakeWin(); let ok = false;
const off = installBackGuard(w, () => ok);
assert.equal(w.pushes, 1, "guard entry pushed");
w.pop(); assert.equal(w.pushes, 2, "cancel re-pushes the current entry"); assert.equal(w.backs, 0, "cancel stays on the page");
w.pop(); assert.equal(w.pushes, 3, "Back keeps warning after a cancel");
ok = true; w.pop(); assert.equal(w.backs, 1, "confirm leaves (one more Back)"); assert.equal(w.listeners.length, 0, "guard removed after leaving");
w = fakeWin(); const off2 = installBackGuard(w, () => false); off2(); w.pop(); assert.equal(w.pushes, 1, "removed guard does nothing"); off();
assert.ok(pol.includes("installBackGuard(window"), "page installs the Back guard only while dirty");

// Employee Categories and Leave & Overtime belong to the organization: paid leave moved, no locks, no Super Admin copy.
import { categoryHelp, categoryProblems, categorySummary, changedCategories, draftChanges, policyTabIndex } from "../src/modules/payroll/PayrollPolicy/policyMath.js";
const src = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf8");
const cats = src("modules/payroll/PayrollPolicy/EmployeeCategoriesTab.jsx"), leave = src("modules/payroll/PayrollPolicy/LeaveOvertimeTab.jsx");
assert.ok(!cats.includes("paidLeaveEligible") && leave.includes("paidLeaveEligible"), "paid leave is under Leave & Overtime only");
for (const text of [cats, leave]) assert.ok(!/policyLocks|LockNote|isIntern/.test(text), "no Super Admin lock and no Intern exception");
assert.ok(!/employee_categories|overtime_rule/.test(src("pages/PolicyModule/shared/PolicyLayout.jsx")), "Super Admin screen no longer edits them");

const full = { category: "full_time", workingDays: 5, expectedHours: 8, minimumHours: 4, graceTimeMinutes: 10, expectedWeeklyHours: null, paidLeaveEligible: true };
const free = { ...full, category: "freelancer", workingDays: 0, expectedHours: 0, minimumHours: 0 };
assert.equal(categorySummary(full), "5 d/wk · 8h/day · 40h/wk");
assert.equal(categoryHelp(full), "5 days × 8h = 40h/week · about 173h/month");
assert.ok(categoryHelp({ ...full, expectedWeeklyHours: "37.5" }).startsWith("37.5h/week (your own value)"));
assert.equal(categorySummary(free), "No fixed schedule"); assert.deepEqual(categoryProblems(free), {});
assert.deepEqual(Object.keys(categoryProblems({ ...full, workingDays: 8, expectedHours: "", graceTimeMinutes: -1, expectedWeeklyHours: 169 })),
  ["workingDays", "expectedHours", "graceTimeMinutes", "expectedWeeklyHours"]);
assert.ok(categoryProblems({ ...full, minimumHours: 9 }).minimumHours && categoryProblems({ ...full, expectedHours: "7.5" }).expectedHours.includes("whole"));
const old = { ...free, expectedHours: 160 };                        // saved before the limits existed
assert.deepEqual(changedCategories([{ ...full, paidLeaveEligible: false }, old], [full, old]), [], "an old value never blocks another change");
const saved = { employeeCategories: [full, free] };
assert.deepEqual(draftChanges({ employeeCategories: [full, { ...free, paidLeaveEligible: false }] }, saved), [{ tab: 2, label: "Paid leave" }]);
assert.deepEqual(draftChanges({ employeeCategories: [{ ...full, workingDays: 6 }, free], name: "x" }, saved), [{ tab: 1, label: "Employee categories" }, { tab: 0, label: "Policy name" }]);
assert.deepEqual(["leave-overtime", "INTEGRATIONS", "nope", null].map(policyTabIndex), [2, 3, 0, 0]);
// Plan C: the Working hours switch is saved on the overtime rule but listed under Employee Categories.
const ot = { overtimeRule: { enabled: true, thresholdSource: "standard_day", minimumOvertimeMinutes: 30 } };
assert.deepEqual(draftChanges({ overtimeRule: { ...ot.overtimeRule, thresholdSource: "category_hours" } }, ot), [{ tab: 1, label: "Working hours come from" }]);
assert.deepEqual(draftChanges({ overtimeRule: { ...ot.overtimeRule, minimumOvertimeMinutes: 15 } }, ot), [{ tab: 2, label: "Overtime rules" }]);
assert.deepEqual(draftChanges({ standardMinimumMinutes: 180, standardGraceMinutes: 5 }, ot), [{ tab: 1, label: "Standard half-day hours" }, { tab: 1, label: "Standard grace" }]);
console.log("policy save-controls validation passed");
