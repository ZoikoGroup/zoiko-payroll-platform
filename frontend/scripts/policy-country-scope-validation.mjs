// Payroll > Policy must not show India terms to non-India organizations (ZA leakage regression).
import { policyScope } from "../src/modules/payroll/PayrollPolicy/policyCountryScope.js";
import { readFileSync } from "node:fs";

let failed = 0;
const eq = (name, got, want) => {
  if (got !== want) { failed += 1; console.error(`FAIL ${name}: got ${got}, want ${want}`); }
};

const za = policyScope(["ZA"], true);
eq("ZA hides India CTC", za.showIndiaCtc, false);
eq("ZA hides salary split", za.showSalaryStructure, false);
eq("ZA shows ZA card", za.hasSouthAfrica, true);
for (const cc of ["NZ", "PL", "MY", "BE"]) eq(`${cc} hides salary split`, policyScope([cc], true).showSalaryStructure, false);
eq("IN+NZ keeps salary split", policyScope(["IN", "NZ"], true).showSalaryStructure, true);

const inn = policyScope(["IN"], true);
eq("IN shows India CTC", inn.showIndiaCtc, true);
eq("IN shows salary split", inn.showSalaryStructure, true);
eq("IN no ZA card", inn.hasSouthAfrica, false);

const both = policyScope(["IN", "ZA"], true);
eq("IN+ZA shows both", both.showIndiaCtc && both.showSalaryStructure && both.hasSouthAfrica, true);

for (const de of ["DE", "JP"]) {
  const s = policyScope([de], true);
  eq(`${de} hides India CTC`, s.showIndiaCtc, false);
  eq(`${de} hides salary split`, s.showSalaryStructure, false);
}
const ae = policyScope(["AE"], true);
eq("AE keeps salary split, no India CTC", ae.showSalaryStructure && !ae.showIndiaCtc, true);

// Unknown / not-loaded / empty: nothing country-specific, never India.
for (const [codes, loaded] of [[[], true], [["IN"], false], [null, true]]) {
  const s = policyScope(codes, loaded);
  eq("unknown shows nothing", s.showIndiaCtc || s.showSalaryStructure || s.hasSouthAfrica, false);
}

// Org switch: the scope is a pure function of the current country list.
eq("switch IN->ZA", policyScope(["ZA"], true).showIndiaCtc, false);
eq("switch ZA->IN", policyScope(["IN"], true).showIndiaCtc, true);

// The page must route the India blocks through the scope.
const page = readFileSync(new URL("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx", import.meta.url), "utf8");
eq("page gates India CTC", /scope\.showIndiaCtc && \(\s*<>[\s\S]*CTC includes employer contributions \(India\)/.test(page), true);
eq("page hides PF/ESI text outside India", /scope\.hasIndia \? "Net = Gross/.test(page), true);
eq("page gates salary split", /scope\.showSalaryStructure && \(\s*<>[\s\S]*Salary Structure/.test(page), true);

if (failed) process.exit(1);
console.log("policy country scope validation passed");
