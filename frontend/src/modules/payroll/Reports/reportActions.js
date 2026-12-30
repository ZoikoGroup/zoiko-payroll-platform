// "Action needed" on a generated report (2026-12-30, Caribbean reports): the warnings about a value nobody has entered,
// each with a link to the screen where the Org Admin enters it. The backend marks them (`fix` and `employees` on the
// warning, caribbean_reports.warning); a warning without `fix` stays an ordinary note.
// Plain JS (no JSX) so scripts/report-template-ui-validation.mjs can run it under Node.
const NAMES_SHOWN = 5;

export const CARIBBEAN_COUNTRIES = new Set(["DO", "BB", "BS", "KY", "PR", "TT", "JM", "GY"]);

export const employeeEditPath = (id) => `/payroll/employees?employee=${id}&focus=edit`;
export const ORGANIZATION_EDIT_PATH = "/organization-admin/organization?edit=tax";
export const recordsPath = (country) =>
  `/payroll/reports?country=${country}&tab=${String(country).toLowerCase()}-statutory-records`;

function linksFor(warning, report) {
  if (warning.fix === "organization") return [{ label: "Edit organization", to: ORGANIZATION_EDIT_PATH }];
  if (warning.fix === "records") return [{ label: "Open Statutory records", to: recordsPath(report.jurisdictionCountry) }];
  const people = warning.employees || [];
  if (people.length) return people.map((p) => ({ label: p.name, to: employeeEditPath(p.id) }));
  if (report.employeeId) return [{ label: "Open the employee", to: employeeEditPath(report.employeeId) }];
  return [{ label: "Open Employees", to: "/payroll/employees" }];
}

// -> { actions: [{ code, message, links, more: [links hidden behind "+ n more"] }], notes: [the other warnings] }
export function splitValidation(report) {
  const validation = report?.renderedData?.validation || [];
  const actions = validation.filter((w) => w.fix).map((w) => {
    const links = linksFor(w, report);
    return { code: w.code, message: w.message, fix: w.fix, links: links.slice(0, NAMES_SHOWN), more: links.slice(NAMES_SHOWN) };
  });
  return { actions, notes: validation.filter((w) => !w.fix) };
}

// Missing employee / organization values make the form itself incomplete; a payment not recorded yet does not.
export const isIncomplete = (report) =>
  splitValidation(report).actions.some((a) => a.fix === "employee" || a.fix === "organization");

// The sentence added to "Generated — report #12." when something still has to be entered.
export function actionNote(report) {
  const count = splitValidation(report).actions.length;
  if (!count) return "";
  const what = isIncomplete(report) ? "This report is incomplete" : "Action needed";
  return ` ${what}: ${count} item${count === 1 ? "" : "s"} to enter — see "Action needed" in the report.`;
}
