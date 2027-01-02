// "Generate again" on a Caribbean report's preview: the same form, year, period and employee as the report shown, read
// from the saved report. The new report replaces it (the backend marks the old one Superseded).
import {
  generateBe28110, generateBbA47001, generateBbNisTerminationCertificate, generateBsNibAnnualStatement, generateGyForm2, generateJmC7,
  generatePrW2pr, generatePrWithholdingCertificate, generateTtTd4,
} from "../../../service/payrollService";
import { PERIOD_GENERATORS } from "./StatutoryFormPanel";
import { FORM_COUNTRIES } from "./reportActions";

const PER_EMPLOYEE = {
  BB_A47_001: generateBbA47001, BB_NIS_TERMINATION_CERTIFICATE: generateBbNisTerminationCertificate,
  PR_499R4: generatePrWithholdingCertificate, PR_499R4_1: generatePrWithholdingCertificate,
};
const PER_EMPLOYEE_YEAR = {
  BS_NIB_ANNUAL_STATEMENT: generateBsNibAnnualStatement, TD4: generateTtTd4, JM_C7: generateJmC7,
  PR_W2PR: generatePrW2pr, PR_W2PR_SSA: generatePrW2pr, BE_281_10: generateBe28110,
};

// -> a function that generates the report again, or null when this report can't be repeated from here.
export function regenerator(report) {
  if (!report || report.status !== "Generated" || !FORM_COUNTRIES.has(report.jurisdictionCountry)) return null;
  const { reportType: type, reportTemplateId, employeeId, reportingYear, reportingPeriod } = report;
  if (!reportTemplateId) return null;
  if (PER_EMPLOYEE[type]) return employeeId ? () => PER_EMPLOYEE[type]({ reportTemplateId, employeeId }) : null;
  if (PER_EMPLOYEE_YEAR[type]) {
    return employeeId ? () => PER_EMPLOYEE_YEAR[type]({ reportTemplateId, employeeId, taxYear: reportingYear }) : null;
  }
  const year = Number(reportingYear);
  if (type === "GY_FORM_2") return year ? () => generateGyForm2({ reportTemplateId, year }) : null;
  const [kind, generate] = PERIOD_GENERATORS[type] || [];
  if (!generate || !year) return null;
  if (kind === "year") return () => generate({ reportTemplateId, year });
  const match = kind === "month" ? /^(\d{4})-(\d{2})$/.exec(reportingPeriod || "") : /^(?:\d{4}-?)?Q([1-4])$/.exec(reportingPeriod || "");
  if (!match) return null;
  return kind === "month"
    ? () => generate({ reportTemplateId, year: Number(match[1]), month: Number(match[2]) })
    : () => generate({ reportTemplateId, year, quarter: Number(match[1]) });
}
