// HK master prompt item 2: a refusal's `detail` must reach the operator verbatim. Fails when the approve dialog, the submit button
// or the HK checks list drop the server's own text for a generic message, or the HK BLOCK checks lose their Fill in link.
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src");
const read = (p) => readFileSync(join(SRC, p), "utf-8").replace(/\r\n/g, "\n");
const failures = [];
const need = (name, cond) => { if (!cond) failures.push(name); };

const dialog = read("modules/payroll/PayRollRuns/ApprovalDialog.jsx");
need("ApprovalDialog confirm shows err.message", /catch \(err\) \{[^}]*setError\(err\?\.message \|\|/s.test(dialog));
const button = read("modules/payroll/PayRollRuns/ApproveRunButton.jsx");
need("ApproveRunButton shows err.message", /addToast\?\.\(err\?\.message \|\| "Failed to approve payroll run\."/.test(button));
const advance = read("modules/payroll/PayRollRuns/useRunAdvance.jsx");
need("useRunAdvance shows err.message", /\$\{err\.message\}/.test(advance));
const list = read("components/jurisdiction/hong_kong/HKChecksList.jsx");
need("HK BLOCK checks link to the employee (Fill in)", /c\.severity === "BLOCK" && c\.employeeId/.test(list) && /Fill in/.test(list));
const page = read("modules/payroll/Payroll_Employees/EmployeeListPage.jsx");
need("Employees page opens ?employee=<id>", /searchParams\.get\("employee"\)/.test(page));
// api.js turns the response's detail into the error message, verbatim
const api = read("service/api.js");
need("api layer throws the response detail as the message", /detail = data\?\.detail \|\| data\?\.message/.test(api) && /createApiError\(detail/.test(api));

// Item 6: the Bank branch placeholder must not show an Indian address to a non-India employee.
const form = read("modules/payroll/Payroll_Employees/EmployeeForm.jsx");
need("Bank branch placeholder is India-only", !/placeholder="e\.g\. MG Road, Bengaluru"/.test(form)
  && /form\.countryCode === "IN" \? "e\.g\. MG Road, Bengaluru" : "Branch name or area"/.test(form));

if (failures.length) { console.error("run-approval-error validation FAILED:\n - " + failures.join("\n - ")); process.exit(1); }
console.log("run-approval-error validation passed");
