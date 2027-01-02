// "Action needed" on a generated report (2026-12-30, Caribbean reports): the warnings about a value nobody has entered,
// each with a link to the screen where the Org Admin enters it. The backend marks them (`fix` and `employees` on the
// warning, caribbean_reports.warning); a warning without `fix` stays an ordinary note.
// Plain JS (no JSX) so scripts/report-template-ui-validation.mjs can run it under Node.
const NAMES_SHOWN = 5;

export const CARIBBEAN_COUNTRIES = new Set(["DO", "BB", "BS", "KY", "PR", "TT", "JM", "GY"]);

export const employeeEditPath = (id) => `/payroll/employees?employee=${id}&focus=edit`;
export const ORGANIZATION_EDIT_PATH = "/organization-admin/organization?edit=tax";
// Belgium forms (2026-12-31): the employer registration and the filings are in the Belgium Compliance Centre.
export const BELGIUM_COMPLIANCE_PATH = "/payroll/compliances?tab=be";
// Countries whose generated forms show cents and can be generated again from the preview.
// NZ / IE / HK / AE forms (2027-01-01) too.
export const FORM_COUNTRIES = new Set([...CARIBBEAN_COUNTRIES, "BE", "NZ", "IE", "HK", "AE"]);
// Countries whose generated reports show amounts with pence / cents on screen, as their form PDFs do: the form countries
// and the UK, Canada, the US and Australia (Bugs 30-32, 2027-01-01: £770 on screen vs £769.50 on the PDF).
export const CENTS_COUNTRIES = new Set([...FORM_COUNTRIES, "UK", "GB", "CA", "US", "AU"]);
// A UK form that carries its own sections shows those only: the template's fields (the strip at the top) would repeat
// them, and on a whole-run report list per-employee fields as blank / £0 (Bugs 29-32, 2027-01-01).
// Canada too (Bugs 34-41, 2027-01-01).
export const showsOwnSectionsOnly = (report) => ["UK", "GB", "CA"].includes(report?.jurisdictionCountry)
  && (report?.renderedData?.formSections || []).length > 0;
// Reconciliation rows by name, not by their stored key ("grossPay").
const RECONCILIATION_LABELS = { grossPay: "Gross pay", totalDeductions: "Total deductions", totalNet: "Net pay",
  netPay: "Net pay", tds: "Income tax", totalEmployerCost: "Total employer cost" };
export const reconciliationLabel = (field) => RECONCILIATION_LABELS[field]
  || String(field || "").replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^./, (c) => c.toUpperCase());
// A country's own Compliance Centre tab (NZ / IE / HK / AE forms, 2027-01-01: New Zealand and Hong Kong keep their
// employer and employee registrations there).
export const compliancePath = (country) => `/payroll/compliances?tab=${String(country || "").toLowerCase()}`;
export const recordsPath = (country) =>
  `/payroll/reports?country=${country}&tab=${String(country).toLowerCase()}-statutory-records`;

function linksFor(warning, report) {
  if (warning.fix === "organization") return [{ label: "Edit organization", to: ORGANIZATION_EDIT_PATH }];
  const belgium = (report?.jurisdictionCountry || "BE") === "BE";
  if (warning.fix === "compliance") return [belgium ? { label: "Open Belgium employer registration", to: BELGIUM_COMPLIANCE_PATH }
    : { label: "Open the Compliance Centre", to: compliancePath(report.jurisdictionCountry) }];
  if (warning.fix === "filings") return [{ label: "Open Filings & settlement",
    to: belgium ? BELGIUM_COMPLIANCE_PATH : compliancePath(report.jurisdictionCountry) }];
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

// Missing employee / organization / employer-registration values make the form itself incomplete; a filing or payment
// not recorded yet does not.
export const isIncomplete = (report) =>
  splitValidation(report).actions.some((a) => ["employee", "organization", "compliance"].includes(a.fix));

// The sentence added to "Generated — report #12." when something still has to be entered.
export function actionNote(report) {
  const count = splitValidation(report).actions.length;
  if (!count) return "";
  const what = isIncomplete(report) ? "This report is incomplete" : "Action needed";
  return ` ${what}: ${count} item${count === 1 ? "" : "s"} to enter — see "Action needed" in the report.`;
}
