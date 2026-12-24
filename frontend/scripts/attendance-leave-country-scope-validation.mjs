#!/usr/bin/env node
/**
 * Attendance + Leave country filter (2026-12-07). Checked by source.
 *
 * One page-level country dropdown (useCountryScope + CountryScopeSelect) on
 * each page. Every tab, save, export and upload must use the filtered list,
 * edits must be keyed by employee id (the table is filtered, so a row index
 * no longer points at the same employee), and the server-paged Records /
 * Summary must send the country instead of filtering one page in the browser.
 */
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");

let passed = 0;
const failures = [];
const check = (name, ok) => (ok ? (passed += 1) : failures.push(name));

const hook = read("modules/payroll/useCountryScope.js");
const select = read("modules/payroll/CountryScopeSelect.jsx");
const att = ["AttendancePage.jsx", "UploadSheet.jsx", "uploadParser.js"].map((f) => read(`modules/payroll/Attendance/${f}`)).join("\n");
const leave = read("modules/payroll/Attendance/Payroll_Leaves.jsx");
const service = read("service/payrollService.js");
const employees = read("modules/payroll/Payroll_Employees/EmployeeListPage.jsx");

// shared hook
check("options come from the plan-entitled countries", hook.includes("entitledEmployeeCodes"));
check("employees outside the plan get their own bucket", hook.includes("Not on your plan ("));
check("UK/GB compared through one spelling", hook.includes("toEmployeeCountryCode"));
check("choice remembered per page for the session", hook.includes("sessionStorage.setItem(storageKey, value)"));
check("dropdown hidden when there is nothing to choose", select.includes("if (!scope.show) return null;"));
check("the 'other' bucket is sent to the server as its country codes",
  hook.includes('.filter((code) => code && !entitled.includes(code)).join(",")'));

// service passthrough
check("roster keeps the employee's status and code", service.includes("employeeStatus: emp.status || null")
  && service.includes('employeeCode: emp.employee_code || ""'));
check("summary sends country", service.includes("params: { startDate, endDate, search, country, limit, offset }"));
check("holiday bulk-add can target a country", service.includes("{ holidays, ...(country ? { country } : {}) }"));

// attendance page
check("attendance renders the dropdown", att.includes('<CountryScopeSelect scope={scope} testId="attendance-country-filter"'));
check("one filtered list for the page", att.includes("const visibleRecords = useMemo(() => records.filter(scope.matches)"));
check("edits keyed by employee id", att.includes("function updateRecord(employeeId, field, value)")
  && !att.includes("updateRecord(i, "));
check("save sends only the visible employees", att.includes("const payload = visibleRecords.map((r) => ({"));
check("bulk targets the visible employees", att.includes("const targetEmployees = visibleRecords.filter((r) => selectedSet.has(Number(r.employeeId)));"));
check("records/summary send the country", att.includes("country: countryParam,")
  && att.includes("country: countryParam, search, limit: pageSize, offset,"));
check("Summary grid follows the country", att.includes("country={countryParam} countryLabel={scope.label}"));
check("overview export uses the visible rows", att.includes("const rows = visibleRecords.map((r) => ({"));
check("upload flags other-country rows", att.includes('choose "All countries" at the top to upload them'));
check("upload flags non-Active employees", att.includes("attendance is only recorded for Active employees`"));
check("template lists the selected country only", att.includes(".filter(scope.matches).map((e) => ({"));
check("overwrite check is scoped to the saved employees; the server re-checks if the pre-check fails",
  att.includes("summariseAttendanceRecords(records)")
  && att.includes("checkAttendanceConflicts(employeeIds, startDate, endDate, dates)")
  && att.includes("the save itself re-checks on the server"));
check("Total Employees counts every status", att.includes("allEmployees.filter(scope.matches).length"));
check("weekly off days: the Payroll Policy's, else each employee's country (bug 23)",
  att.includes("weeklyOffResolver(policy?.attendanceWeeklyOffDays, policy?.weeklyOffDefaults)")
  && att.includes("weeklyOffFor(country).includes(day)") && att.includes("weeklyOffFor={weeklyOffFor}"));
check("recorded days are not called working days", att.includes("const daysRecorded = summaryTotals.totalDays || 0")
  && !att.includes(">Total Working Days<"));
check("export toasts use (message, type)", !att.includes('addToast("success"') && !att.includes('addToast("error"'));

// leave page
check("leave renders the dropdown", leave.includes('<CountryScopeSelect scope={scope} testId="leave-country-filter"'));
check("leave uses the roster (effective country)", leave.includes("getEmployeeRoster(),") && !leave.includes("getEmployees("));
check("requests filtered to the country", leave.includes("requests={visibleRequests}"));
check("balances filtered to the country", leave.includes("allocations={visibleAllocations}"));
check("apply lists Active employees of the country", leave.includes("{applyCandidates.map((e) => ("));
check("holidays follow the selected country", leave.includes("getPayrollHolidays(currentYear, holidayCountry || undefined)")
  && leave.includes("upsertPayrollHolidays([{ date: holiday.date, name: holiday.name }], holidayCountry || undefined)"));
check("approve/reject show the server's reason", leave.includes("Failed to approve request${err?.message"));

// employees page: same blank-country fallback as the server
check("employees fall back to the company jurisdiction first",
  employees.includes("emp?.countryCode || emp?.country_code || orgCountryCode || defaultCountryCode"));

if (failures.length) {
  console.error(`attendance-leave-country-scope-validation: ${failures.length} failed, ${passed} passed\n - ${failures.join("\n - ")}`);
  process.exit(1);
}
console.log(`attendance-leave-country-scope-validation: ${passed} checks passed`);
