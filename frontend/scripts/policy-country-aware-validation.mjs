// Item 3: the Payroll Policy page is country-aware. India-only items appear only for India orgs; countries whose engine never reads
// the Basic/HRA split do not see that control.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { policyScope } from "../src/modules/payroll/PayrollPolicy/policyCountryScope.js";
const pol = ["PayrollPolicyPage", "LeaveOvertimeTab"].map((f) => readFileSync(new URL(`../src/modules/payroll/PayrollPolicy/${f}.jsx`, import.meta.url), "utf8")).join("\n");

const fr = policyScope(["FR"], true);
assert.equal(fr.hasIndia, false); assert.equal(fr.showIndiaCtc, false); assert.equal(fr.showSalaryStructure, false, "FR engine is gross-only");
const inn = policyScope(["IN"], true);
assert.ok(inn.hasIndia && inn.showIndiaCtc && inn.showSalaryStructure, "India unchanged");
assert.equal(policyScope(["FR", "IN"], true).showSalaryStructure, true);
assert.equal(policyScope(["DE", "FR", "MX"], true).showSalaryStructure, false);
assert.equal(policyScope(["AE"], true).showSalaryStructure, true, "UAE engine reads basic/hra");
const unknown = policyScope([], false);
assert.ok(!unknown.hasIndia && !unknown.showIndiaCtc && !unknown.showSalaryStructure, "nothing country-specific until loaded");

// India-only copy is behind the India gates; the always-rendered copy never names India deductions.
assert.ok(pol.includes("scope.showIndiaCtc &&") && pol.includes("scope.hasIndia ?"));
assert.ok(pol.includes('"Default (monthly gross)"'), "non-India overtime base default text is neutral");
const simple = pol.match(/Net = Gross − Unpaid Leave\. No statutory deductions\./);
assert.ok(simple, "non-India Simple text has no PF/ESI/PT/TDS");
assert.ok(pol.includes("scope.showSalaryStructure && <option value=\"basic\">") && pol.includes("scope.showSalaryStructure && <option value=\"basic_da\">"), "Basic options only where an engine reads Basic");
assert.ok(pol.includes('data-testid="overtime-base-fallback"') && pol.includes("basedFallback ? \"gross\""), "saved Basic base falls back to gross with a visible note");
// Per country: only IN sees India content; Basic/HRA follows the engine audit; unknown never means India.
for (const c of ["FR", "HK", "ZA", "JP"]) {
  const sc = policyScope([c], true);
  assert.equal(sc.hasIndia, false, c + " sees no India content"); assert.equal(sc.showIndiaCtc, false);
}
assert.equal(policyScope(["FR"], true).showSalaryStructure, false, "FR: no Basic/HRA section");
assert.equal(policyScope(["JP"], true).showSalaryStructure, false); assert.equal(policyScope(["ZA"], true).showSalaryStructure, false);
assert.equal(policyScope(["HK"], true).showSalaryStructure, true, "HK engine reads the split");
for (const unknown of [policyScope([], true), policyScope(["FR"], false), policyScope(undefined, true), policyScope(null, false)]) {
  assert.ok(!unknown.hasIndia && !unknown.showIndiaCtc && !unknown.showSalaryStructure, "unknown -> hide, never India");
}
assert.ok(pol.includes("policy.displayName || policy.name") && !pol.includes('"· Default"'), "badge shows the org policy name, no '· Default'");
console.log("policy country-aware validation passed");
