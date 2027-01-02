import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, ExternalLink, FileText } from "lucide-react";
import { EmployeeSelect, Field, Notice, PrimaryButton, formatDate, inputClass, useCountryEmployees } from "./reportsUi";
import {
  generateBe274,
  generateBe28110,
  generateBe32510,
  generateBeDmfa,
  generateBeHolidayContribution,
  generateBeOnssEmployee,
  generateBeOnssEmployer,
  generateBeOnssPayment,
  generateBeSpecialContributions,
  generateBeWhtRegister,
  generateAuBas,
  generateAuIncomeStatement,
  generateAuStpFinalisation,
  generateAuStpUpdate,
  generateAuTfnDeclaration,
  generateAuPaydaySuper,
  generateAuSgExceptions,
  generateAuStp,
  generateAuSuperstream,
  generateBsC10,
  generateBsNibPaymentEvidence,
  generateBsNibArrears,
  generateBsWageRegister,
  generateBsNibAnnualStatement,
  generateTtTd4,
  generateZaEmp201,
  generateZaEmp501,
  generateZaIrp5,
  generateZaEmp601701,
  generateZaUifDeclaration,
  generateZaUi19,
  generateJmS01,
  generateJmS02,
  generateJmNht,
  generateJmHeart,
  generateJmNisHistory,
  generateJmC7,
  generateKyPensionSubmission,
  generateKyPensionEvents,
  generateKyPensionRecon,
  generateKyHealthRegister,
  generateKyHealthPremium,
  generateDoIr3,
  generateDoIr4,
  generateDoTssSuir,
  generateDoTssPayment,
  generateDoTssNovelties,
  generateDoInfotep,
  generateDoIr17,
  generateDoIr13Annual,
  generateTtMonthlyReturn,
  generateTtNibttData,
  generateTtNisRemittance,
  generateTtPayeAnnualReturn,
  generateUkEmployeeReport,
  generateUkEps,
  generateUkPayePayment,
  generateUkStatutoryPayRecords,
  generateUkP32,
  generateUkP11d,
  generateCaT4Summary,
  generateCaRqReturn,
  generateCaRl1Summary,
  generateCaCppEiReconciliation,
  generateCaT4a,
  generateCaT4aSummary,
  generateFrPasStatement,
  generateFrCertificatTravail,
  generateNlModelOpgaaf,
  generateBbTamisMonthlyPaye,
  generateBbNisEarningsSchedule,
  generateBbNisPaymentRecord,
  generateBbAnnualPayeReturn,
  generateBbNisTerminationCertificate,
  generateBbA47001,
  generateIeRevenueStatement,
  generateIeMonthlyReturn,
  generateIeLiabilityPaymentRecord,
  generateIeRpnRecord,
  generateIePayrollSubmission,
  generateIePrsiReconciliation,
  generateIePensionRecord,
  generateIeEds,
  generateNzEmploymentInformation,
  generateNzIr348,
  generateNzIr349,
  generateNzKiwiSaverReconciliation,
  generateNzAccEarnings,
  generateNzIr346k,
  generateHkBir56a,
  generateHkIr56b,
  generateHkIr56m,
  generateHkMpfEnrolment,
  generateHkMpfTermination,
  generateAeGpssaPension,
  generateAeHealthRegister,
  generateSeAgiMain,
  generateSePensionPremium,
  generateSeSlpAnnual,
  generateSgAppendix8a,
  generateJpDeclarationRecord,
  generateSaWpsWageFile,
  generateSaGosiRegister,
  generateSaGosiJoinerLeaver,
  generateSaGosiWageAmendment,
  generateSaFinalSettlementStatement,
  generateChQstDeclaration,
  generateChAhvFakAnnual,
  generateChUvgKtgAnnual,
  generateCaEmployeeForm,
  generateCaPd7a,
  generateGyForm2,
  generateGyForm5,
  generateGyNisSchedule,
  generateGyNisF200f6,
  generateGyNisF200f3,
  generateIndiaForm122,
  generateIndiaForm123,
  generateIndiaForm124,
  generateIndiaForm130,
  generatePr499r1a,
  generatePr499r1b,
  generatePr499r3,
  generatePr940,
  generatePr941,
  generatePrDtrhQuarterly,
  generatePrW2pr,
  generatePrW3pr,
  generatePrWithholdingCertificate,
  generateReport,
  generateUs940,
  generateUs941,
  generateUs941ScheduleB,
  generateUs944943Check,
  generateUsLocalEitAnnual,
  generateUsLocalEitReturn,
  generateUsStateWhAnnual,
  generateUsStateWhReturn,
  generateUsW2,
  generateUsW2c,
  generateUsW3,
  generateUsW3c,
  generateUsW4Record,
  getApplicableReportTemplate,
} from "../../../service/payrollService";
import { actionNote } from "./reportActions";
import INForm138Panel from "./INForm138Panel";
import INTdsLedgerPanel from "./INTdsLedgerPanel";
import IndiaStatutoryImportPanel from "./IndiaStatutoryImportPanel";
import IndiaEmployeeRecordsStatus from "./IndiaEmployeeRecordsStatus";
import IndiaStatutoryFormsModal from "../Payroll_Employees/IndiaStatutoryFormsModal";
import { useIndiaRecordsOverview } from "./useIndiaRecordsOverview";

// One statutory form from the Super Admin report catalog
// (GET /payroll/report-templates/catalog), with its own generate panel:
// reporting year, period / run or employee, Generate, and the due dates
// Super Admin published in the filing calendar. Which inputs it needs
// follows the form's `generator`:
//   in_form_138               quarter-level, employer-wide (INForm138Panel)
//   in_form_130 / in_form_122 / in_form_123 / in_form_124  one document per employee
//   ca_employee_form          one statement per employee (TD1, TD1X, TP-1015.3-V, CPT30, ...)
//   gy_form_2                 one employer-wide return per calendar year
//   au_bas / au_fy_period     Australia BAS PAYG withholding (W1 / W2), Payday Super liability and SG charge
//                             exceptions per month or quarter of a financial year
//   au_fy                     Australia STP Update Event and STP Finalisation per financial year
//   au_employee_year / au_employee  Australia income statement per employee and financial year / TFN declaration
//   bs_month / bs_employee_year  one employer-wide document per calendar month (Bahamas C10, NIB payment evidence,
//                             NIB payment and arrears) / annual NIB statement per employee and calendar year
//   ky_month                  one employer-wide Cayman Islands document per month (pension schedule, events,
//                             reconciliation, health register, health premium)
//   do_month / do_year        one employer-wide document per calendar month (Dominican Republic IR-3, IR-4, IR-17,
//                             TSS SUIR, TSS payment, TSS novelties, INFOTEP) / per year (IR-13 annual declaration)
//   uk_employee               one UK P45 / P60 per employee (P60: tax-year end; P45: the employee's leaving date)
//   uk_eps / uk_tax_month     one UK EPS / PAYE-NIC payment statement per tax month (6th - 5th)
//   uk_tax_year               one UK statutory pay record, P32 or P11D / P11D(b) per tax year
//   ca_certificate / ca_pd7a  Canada T4 / RL-1 / ROE per employee (year end; ROE: leaving date) / PD7A per month
//   ca_year / ca_month        Canada T4 Summary, RL-1 Summary, CPP / EI reconciliation, T4A, T4A Summary per calendar
//                             year / Revenu Québec source deductions return per month
//   fr_month / fr_employee    France PAS statement per month / certificat de travail per employee who has left
//   nl_employee               Netherlands Model opgaaf statement per employee
//   bb_month / bb_year / bb_employee / bb_a47  Barbados A47:004 PAYE remittance, NIS schedule, NIS payment per month /
//                             PAYE annual reconciliation per year / NIS termination certificate per employee who has left /
//                             A47:001 Employee Declaration per employee
//   nz_month / nz_year / nz_employee  New Zealand EI, IR348, IR349, KiwiSaver per month / ACC earnings per tax year
//                              (the year it ends) / IR346K per employee
//   hk_ya / hk_month / hk_employee_ya  Hong Kong BIR56A, IR56M per year of assessment / MPF enrolment and termination
//                              per month / IR56B per employee and year of assessment
//   ae_month                  UAE pension contributions and health insurance register per month
//   ie_month / ie_employee    Ireland Revenue monthly statement, monthly return, payment record per month / RPN record
//   se_month / se_year        Sweden AGI main statement and pension premiums per month / SLP reconciliation per year
//   sg_year                   Singapore IR8A Appendix 8A (benefits-in-kind) per income year
//   jp_employee               Japan employee tax declaration record per employee and tax year
//   sa_month / sa_employee    Saudi Arabia WPS wage file, GOSI register, joiner / leaver, wage amendment per month /
//                             final settlement statement per employee
//   ch_month / ch_year        Switzerland QST declaration per month / AHV-FAK and UVG-KTG reports per year
//   tt_month / tt_year        one employer-wide Trinidad and Tobago document per month (monthly return, NIBTT data,
//                             NIS remittance) or per year (PAYE annual return / TD4 summary)
//   pr_month                  the Puerto Rico 499R-1A monthly deposit
//   pr_quarter / pr_year      one employer-wide Puerto Rico return per quarter (499 R-1B, 941, DTRH) or year (940, 499 R-3, W-3PR)
//   us_quarter / us_year      one employer-wide US return per calendar quarter (941, Schedule B) or year (940, 944 / 943 check)
//   us_w2 / us_w2c / us_w4    US W-2, W-2c and W-4 record per employee and calendar year
//   pr_employee_year          one W-2PR per employee and calendar year
//   pr_certificate            one 499 R-4 / R-4.1 certificate statement per employee
//   za_month / za_year       South Africa EMP201, UIF declaration, UI-19 per month of the SARS tax year (March -
//                             February) / EMP501 interim and annual, EMP601 / EMP701 register per tax year
//   za_employee_year          South Africa IRP5 / IT3(a) per employee and tax year
//   be_month / be_quarter / be_year  Belgium withholding register, 274, ONSS and special contributions per month /
//                             DmfA and ONSS payment per quarter / 325.10 and holiday contribution per year
//   be_employee_year          Belgium 281.10 per employee and income year
//   generic_run / au_superstream / au_stp  one finalized payroll run of this country
//   dedicated                 generated from the country's own workspace

const FINALIZED = ["Approved", "Authorized", "Paid", "Closed"];

// Upcoming due dates first; once all have passed, the latest ones.
function upcomingDueDates(calendar = [], year, limit = 4) {
  const rows = calendar.filter((c) => !year || c.reportingYear === year);
  const today = new Date().toISOString().slice(0, 10);
  const upcoming = rows.filter((c) => c.dueDate >= today);
  return (upcoming.length ? upcoming : rows.slice(-limit)).slice(0, limit);
}

function DueDates({ calendar, year }) {
  const rows = upcomingDueDates(calendar, year);
  if (!rows.length) {
    return <p className="text-[12px] text-foreground-muted">No due dates published for {year || "this form"} yet.</p>;
  }
  return (
    <div className="flex flex-wrap gap-2" data-testid="form-due-dates">
      {rows.map((r) => (
        <span key={`${r.reportingYear}-${r.periodKey}`} className="inline-flex items-center gap-1.5 rounded-full bg-warning/10 px-2.5 py-1 text-[11px] font-semibold text-foreground">
          <CalendarClock size={12} className="text-warning" />
          {r.periodLabel || r.periodKey}: due {formatDate(r.dueDate)}
          {r.paymentDueDate ? ` · pay by ${formatDate(r.paymentDueDate)}` : ""}
          {r.originalDueDate ? ` (extended from ${formatDate(r.originalDueDate)})` : ""}
        </span>
      ))}
    </div>
  );
}

function Result({ status, message }) {
  if (!message) return null;
  return <div className="mt-3"><Notice tone={status === "error" ? "error" : "success"}>{message}</Notice></div>;
}

function GenerateButton({ busy, disabled, onClick, label }) {
  return <PrimaryButton busy={busy} busyLabel="Generating…" disabled={disabled} onClick={onClick}>{label}</PrimaryButton>;
}

function useYear(form) {
  const years = form.years.map((y) => y.reportingYear);
  const [year, setYear] = useState(years[0] || "");
  const selected = form.years.find((y) => y.reportingYear === year) || form.years[0] || null;
  return { years, year, setYear, selected };
}

function YearSelect({ years, year, setYear }) {
  return (
    <Field label="Reporting year">
      <select className={inputClass} value={year} onChange={(e) => setYear(e.target.value)}>
        {years.map((y) => <option key={y} value={y}>{y}</option>)}
      </select>
    </Field>
  );
}

function RunFormPanel({ form, country, runs, onGenerated }) {
  const { years, year, setYear, selected } = useYear(form);
  const countryRuns = useMemo(
    () => runs.filter((r) => FINALIZED.includes(r.status)
      && (!(r.totalsByCountry || []).length || r.totalsByCountry.some((t) => t.country === country))),
    [runs, country],
  );
  const [runId, setRunId] = useState("");
  const run = countryRuns.find((r) => String(r.id) === String(runId)) || null;
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");

  // Before Generate: does this year's template fit the chosen run (country,
  // finalized, period)? The server checks again when generating.
  const [check, setCheck] = useState({ key: "", validation: null, error: "" });
  const checkKey = runId && selected ? `${selected.templateId}:${runId}` : "";
  useEffect(() => {
    if (!checkKey) return undefined;
    let cancelled = false;
    getApplicableReportTemplate({ reportingYear: year, reportType: form.reportType, payrollRunId: runId, country: form.country || country })
      .then(
        (res) => !cancelled && setCheck({ key: checkKey, validation: res?.validation || null, error: "" }),
        (err) => !cancelled && setCheck({ key: checkKey, validation: null, error: err?.message || "The template could not be checked." }),
      );
    return () => { cancelled = true; };
  }, [checkKey, year, form.reportType, form.country, runId, country]);
  const checking = Boolean(checkKey) && check.key !== checkKey;
  const validation = check.key === checkKey ? check.validation : null;
  const checkError = check.key === checkKey ? check.error : "";
  const fits = !validation || (validation.jurisdictionMatch && validation.runFinalized && validation.periodMatch && validation.templatePublished);

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const payload = { reportTemplateId: selected.templateId, payrollRunId: Number(runId) };
      const report = form.generator === "au_superstream"
        ? await generateAuSuperstream(payload)
        : form.generator === "au_stp"
        ? await generateAuStp(payload)
        : await generateReport({ ...payload, reportingPeriod: run?.period });
      setStatus("done");
      setMessage(`Generated — report #${report.id}. It is listed in Report History.`);
      onGenerated?.(report);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this report.");
    }
  }

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <YearSelect years={years} year={year} setYear={setYear} />
        <Field label="Period (finalized payroll run)">
          <select className={inputClass} value={runId} onChange={(e) => setRunId(e.target.value)}>
            <option value="">{countryRuns.length ? "Select a run…" : "No finalized runs for this country yet"}</option>
            {countryRuns.map((r) => (
              <option key={r.id} value={r.id}>{r.period || r.runCode} · {r.runCode} · {r.status}</option>
            ))}
          </select>
        </Field>
      </div>
      {checking && <p className="mt-3 text-[12px] text-foreground-muted">Checking the {year} template against this run…</p>}
      {validation && !fits && (
        <div className="mt-3 space-y-1.5">
          {(validation.reasons || ["This template does not fit the chosen run."]).map((reason) => (
            <Notice key={reason} tone="warning">{reason}</Notice>
          ))}
        </div>
      )}
      {checkError && <div className="mt-3"><Notice tone="info">The template could not be checked first ({checkError}). Generating still checks it.</Notice></div>}
      <div className="mt-4 flex justify-end">
        <GenerateButton busy={status === "generating"} disabled={!runId || !selected || checking || !fits} onClick={handleGenerate} label={`Generate ${form.name}`} />
      </div>
      <Result status={status} message={message} />
    </>
  );
}

// India Forms 122 / 123 / 124 / 130: status line for the chosen employee; 122 / 123 / 124 also get the import card.
const IN_STATUS_FORMS = ["in_form_122", "in_form_123", "in_form_124", "in_form_130"];
const IN_IMPORT_FORMS = ["in_form_122", "in_form_123", "in_form_124"];
const IN_TAB_FOR_FORM = { in_form_122: "declaration", in_form_124: "claims", in_form_123: "benefits" };

function EmployeeFormPanel({ form, country, onGenerated }) {
  const { years, year, setYear, selected } = useYear(form);
  const employeeState = useCountryEmployees(country);
  const employees = employeeState.data;
  const [employeeId, setEmployeeId] = useState("");
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const isIndia = country === "IN" && IN_STATUS_FORMS.includes(form.generator);
  const india = useIndiaRecordsOverview(year, isIndia);
  const [managing, setManaging] = useState(null);   // employee opened from the import summary

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const base = { reportTemplateId: selected.templateId, employeeId: Number(employeeId) };
      const startYear = Number((year || "").split("-")[0]);
      const byTaxYear = {
        in_form_122: generateIndiaForm122, in_form_123: generateIndiaForm123, in_form_124: generateIndiaForm124,
        pr_employee_year: generatePrW2pr, jp_employee: generateJpDeclarationRecord,
        au_employee_year: generateAuIncomeStatement, bs_employee_year: generateBsNibAnnualStatement,
        tt_employee_year: generateTtTd4, jm_employee_year: generateJmC7, za_employee_year: generateZaIrp5, be_employee_year: generateBe28110,
        ie_employee_year: generateIeEds,
        hk_employee_ya: ({ reportTemplateId, employeeId, taxYear }) => generateHkIr56b(reportTemplateId, employeeId, taxYear),
        us_w2: generateUsW2, us_w2c: generateUsW2c, us_w4: generateUsW4Record,
      };
      const byEmployee = {
        ca_employee_form: generateCaEmployeeForm, pr_certificate: generatePrWithholdingCertificate,
        fr_employee: generateFrCertificatTravail, nl_employee: generateNlModelOpgaaf,
        bb_employee: generateBbNisTerminationCertificate, bb_a47: generateBbA47001, ie_employee: generateIeRpnRecord, nz_employee: generateNzIr346k,
        sa_employee: generateSaFinalSettlementStatement, au_employee: generateAuTfnDeclaration,
      };
      // UK (Bug 19): a P60 covers the tax year to 5 April; a P45 runs to the employee's leaving date.
      const ukAsOf = () => {
        if (form.reportType !== "P45") return startYear ? `${startYear + 1}-04-05` : undefined;
        const emp = (employees || []).find((e) => String(e.id) === String(employeeId));
        return (emp?.dateOfLeaving || emp?.date_of_leaving || new Date().toISOString()).slice(0, 10);
      };
      // Canada (Bugs 36/37): a T4 / RL-1 covers the calendar year; an ROE runs to the employee's leaving date.
      const caAsOf = () => {
        if (form.reportType !== "ROE") return `${startYear || new Date().getFullYear()}-12-31`;
        const emp = (employees || []).find((e) => String(e.id) === String(employeeId));
        return (emp?.dateOfLeaving || emp?.date_of_leaving || new Date().toISOString()).slice(0, 10);
      };
      const report = form.generator === "uk_employee"
        ? await generateUkEmployeeReport({ ...base, asOfDate: ukAsOf() })
        : form.generator === "ca_certificate"
        ? await generateUkEmployeeReport({ ...base, asOfDate: caAsOf() })
        : byEmployee[form.generator]
        ? await byEmployee[form.generator](base)
        : byTaxYear[form.generator]
        ? await byTaxYear[form.generator]({ ...base, taxYear: year })
        : await generateIndiaForm130({ ...base, taxYear: year });
      setStatus("done");
      setMessage(`Generated — report #${report.id} for this employee. It is listed in Report History.${actionNote(report)}`);
      onGenerated?.(report);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this form.");
    }
  }

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <YearSelect years={years} year={year} setYear={setYear} />
        <EmployeeSelect employees={employees} value={employeeId} onChange={setEmployeeId}
          loading={employeeState.loading} error={employeeState.error} />
      </div>
      {isIndia && (
        <IndiaEmployeeRecordsStatus form={form.generator} taxYear={year} employeeId={employeeId} overview={india.overview} onChanged={india.reload} />
      )}
      <div className="mt-4 flex justify-end">
        <GenerateButton busy={status === "generating"} disabled={!employeeId || !selected} onClick={handleGenerate} label={`Generate ${form.name}`} />
      </div>
      <Result status={status} message={message} />
      {isIndia && india.error && <p className="mt-3 text-[12px] text-error">{india.error}</p>}
      {isIndia && IN_IMPORT_FORMS.includes(form.generator) && !india.forbidden && (
        <div className="mt-4">
          <IndiaStatutoryImportPanel
            overview={india.overview} loading={india.loading} selectedEmployeeId={employeeId} onSaved={india.reload}
            onManage={(code) => setManaging((india.overview?.employees || []).find((e) => e.employeeCode === code) || null)}
          />
        </div>
      )}
      {managing && (
        <IndiaStatutoryFormsModal employee={{ id: managing.id, name: managing.name }} initialTab={IN_TAB_FOR_FORM[form.generator] || "claims"}
          onClose={() => { setManaging(null); india.reload(); }} />
      )}
    </>
  );
}

// Australia reports generated for a whole financial year (Australia reports P4/P5).
const AU_YEAR_GENERATORS = { AU_STP_UPDATE: generateAuStpUpdate, AU_STP_FINALISATION: generateAuStpFinalisation };

function YearFormPanel({ form, onGenerated }) {
  const { years, year, setYear, selected } = useYear(form);
  const [asAt, setAsAt] = useState("");
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const isAu = form.generator === "au_fy";

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const report = isAu
        ? await AU_YEAR_GENERATORS[form.reportType]({ reportTemplateId: selected.templateId, financialYear: year, asAt })
        : await generateGyForm2({ reportTemplateId: selected.templateId, year: Number(year) });
      const warns = (report.renderedData?.validation || []).some((w) => w.level === "WARNING");
      const check = report.reconciliation?.status === "ATTENTION"
        ? " Some months have no matching Form 5 — see the report's Form 5 check."
        : actionNote(report) || (warns ? " Some checks need attention — see the report." : "");
      setStatus("done");
      setMessage(`Generated — report #${report.id}. It is listed in Report History.${check}`);
      onGenerated?.(report);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this return.");
    }
  }

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <YearSelect years={years} year={year} setYear={setYear} />
        {form.reportType === "AU_STP_UPDATE" && (
          <Field label="Year to date as at (optional — today or 30 June)">
            <input type="date" className={inputClass} value={asAt} onChange={(e) => setAsAt(e.target.value)} />
          </Field>
        )}
      </div>
      <div className="mt-4 flex justify-end">
        <GenerateButton busy={status === "generating"} disabled={!selected} onClick={handleGenerate} label={`Generate ${form.name}`} />
      </div>
      <Result status={status} message={message} />
    </>
  );
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
// Employer-wide forms generated for one month, quarter or calendar year. Also used by "Generate again" (regenerateReport.js).
// eslint-disable-next-line react-refresh/only-export-components
export const PERIOD_GENERATORS = {
  BS_C10: ["month", generateBsC10],
  BS_NIB_PAYMENT_EVIDENCE: ["month", generateBsNibPaymentEvidence],
  BS_NIB_ARREARS: ["month", generateBsNibArrears],
  BS_WAGE_REGISTER: ["month", generateBsWageRegister],
  KY_PENSION_SUBMISSION: ["month", generateKyPensionSubmission],
  KY_PENSION_EVENTS: ["month", generateKyPensionEvents],
  KY_PENSION_RECON: ["month", generateKyPensionRecon],
  KY_HEALTH_REGISTER: ["month", generateKyHealthRegister],
  KY_HEALTH_PREMIUM: ["month", generateKyHealthPremium],
  DO_IR3: ["month", generateDoIr3],
  DO_IR4: ["month", generateDoIr4],
  DO_TSS_SUIR: ["month", generateDoTssSuir],
  DO_TSS_PAYMENT: ["month", generateDoTssPayment],
  DO_TSS_NOVELTIES: ["month", generateDoTssNovelties],
  DO_INFOTEP: ["month", generateDoInfotep],
  DO_IR17: ["month", generateDoIr17],
  IR13: ["year", generateDoIr13Annual],
  TT_MONTHLY_RETURN: ["month", generateTtMonthlyReturn],
  ZA_EMP201: ["month", generateZaEmp201],
  ZA_EMP501_INTERIM: ["year", generateZaEmp501],
  ZA_EMP501_ANNUAL: ["year", generateZaEmp501],
  ZA_EMP601_701: ["year", generateZaEmp601701],
  ZA_UIF_DECLARATION: ["month", generateZaUifDeclaration],
  ZA_UI19: ["month", generateZaUi19],
  BE_WHT_REGISTER: ["month", generateBeWhtRegister],
  BE_274: ["month", generateBe274],
  BE_ONSS_EMPLOYEE: ["month", generateBeOnssEmployee],
  BE_ONSS_EMPLOYER: ["month", generateBeOnssEmployer],
  BE_SPECIAL_CONTRIBUTIONS: ["month", generateBeSpecialContributions],
  BE_DMFA: ["quarter", generateBeDmfa],
  BE_ONSS_PAYMENT: ["quarter", generateBeOnssPayment],
  BE_325_10: ["year", generateBe32510],
  BE_HOLIDAY_CONTRIBUTION: ["year", generateBeHolidayContribution],
  TT_NIBTT_DATA: ["month", generateTtNibttData],
  TT_NIS_REMITTANCE: ["month", generateTtNisRemittance],
  TT_PAYE_ANNUAL_RETURN: ["year", generateTtPayeAnnualReturn],
  JM_S01: ["month", generateJmS01],
  JM_NHT: ["month", generateJmNht],
  JM_HEART: ["month", generateJmHeart],
  JM_S02: ["year", generateJmS02],
  JM_NIS_HISTORY: ["year", generateJmNisHistory],
  GY_FORM_5: ["month", generateGyForm5],
  GY_NIS_SCHEDULE: ["month", generateGyNisSchedule],
  GY_NIS_F200F6: ["month", generateGyNisF200f6],
  GY_NIS_F200F3: ["month", generateGyNisF200f3],
  CA_T4_SUMMARY: ["year", generateCaT4Summary],
  CA_RQ_RETURN: ["month", generateCaRqReturn],
  // Bug 36 (2027-01-01): PD7A is one CRA remittance statement per month (the period's first to last day).
  PD7A: ["month", ({ reportTemplateId, year, month }) => {
    const last = new Date(Date.UTC(Number(year), Number(month), 0)).getUTCDate();
    const mm = String(month).padStart(2, "0");
    return generateCaPd7a({ reportTemplateId, periodStart: `${year}-${mm}-01`, periodEnd: `${year}-${mm}-${last}` });
  }],
  CA_RL1_SUMMARY: ["year", generateCaRl1Summary],
  CA_CPP_EI_RECON: ["year", generateCaCppEiReconciliation],
  CA_T4A: ["year", generateCaT4a],
  CA_T4A_SUMMARY: ["year", generateCaT4aSummary],
  FR_PAS_MONTHLY: ["month", generateFrPasStatement],
  BB_TAMIS_MONTHLY_PAYE: ["month", generateBbTamisMonthlyPaye],
  BB_NIS_EARNINGS_SCHEDULE: ["month", generateBbNisEarningsSchedule],
  BB_NIS_PAYMENT_RECORD: ["month", generateBbNisPaymentRecord],
  BB_ANNUAL_PAYE_RETURN: ["year", generateBbAnnualPayeReturn],
  IE_REVENUE_STATEMENT_MONTHLY: ["month", generateIeRevenueStatement],
  IE_PAYROLL_SUBMISSION: ["month", generateIePayrollSubmission],
  NZ_EMPLOYMENT_INFORMATION: ["month", generateNzEmploymentInformation],
  NZ_IR348: ["month", generateNzIr348],
  NZ_IR349: ["month", generateNzIr349],
  NZ_KIWISAVER_RECON: ["month", generateNzKiwiSaverReconciliation],
  NZ_ACC_EARNINGS: ["year", generateNzAccEarnings],
  HK_BIR56A: ["year", (p) => generateHkBir56a(p.reportTemplateId, p.reportingYear)],
  HK_IR56M: ["year", (p) => generateHkIr56m(p.reportTemplateId, p.reportingYear)],
  HK_MPF_ENROLMENT: ["month", generateHkMpfEnrolment],
  HK_MPF_TERMINATION: ["month", generateHkMpfTermination],
  AE_GPSSA_PENSION: ["month", generateAeGpssaPension],
  AE_HEALTH_REGISTER: ["month", generateAeHealthRegister],
  IE_PRSI_SCHEDULE: ["month", generateIePrsiReconciliation],
  IE_MFF_SCHEDULE: ["month", generateIePensionRecord],
  IE_MONTHLY_RETURN: ["month", generateIeMonthlyReturn],
  IE_LIABILITY_PAYMENT_RECORD: ["month", generateIeLiabilityPaymentRecord],
  SE_AGI_MAIN: ["month", generateSeAgiMain],
  SE_PENSION_PREMIUM: ["month", generateSePensionPremium],
  SE_SLP_ANNUAL: ["year", generateSeSlpAnnual],
  SG_APPENDIX_8A: ["year", generateSgAppendix8a],
  SA_WPS_WAGE_FILE: ["month", generateSaWpsWageFile],
  SA_GOSI_REGISTER: ["month", generateSaGosiRegister],
  SA_GOSI_JOINER_LEAVER: ["month", generateSaGosiJoinerLeaver],
  SA_GOSI_WAGE_AMENDMENT: ["month", generateSaGosiWageAmendment],
  CH_QST_DECLARATION: ["month", generateChQstDeclaration],
  CH_AHV_FAK_ANNUAL: ["year", generateChAhvFakAnnual],
  CH_UVG_KTG_ANNUAL: ["year", generateChUvgKtgAnnual],
  PR_499R1A: ["month", generatePr499r1a],
  PR_499R1B: ["quarter", generatePr499r1b],
  PR_941: ["quarter", generatePr941],
  PR_DTRH_QUARTERLY: ["quarter", generatePrDtrhQuarterly],
  PR_940: ["year", generatePr940],
  PR_499R3: ["year", generatePr499r3],
  PR_W3PR: ["year", generatePrW3pr],
  // United States (US reports P2, 2026-12-24): Form 941 and Schedule B per quarter; Form 940 and the Forms 944 / 943
  // check per calendar year.
  "941": ["quarter", generateUs941],
  US_941_SCHEDULE_B: ["quarter", generateUs941ScheduleB],
  "940": ["year", generateUs940],
  US_944_943_CHECK: ["year", generateUs944943Check],
  // US reports P3: the state withholding return per quarter and the annual state reconciliation (PA REV-1667).
  US_STATE_WH_RETURN: ["quarter", generateUsStateWhReturn],
  US_STATE_WH_ANNUAL: ["year", generateUsStateWhAnnual],
  // US reports P4: Pennsylvania Act 32 local earned income tax / local services tax, per quarter and per year.
  US_LOCAL_EIT_RETURN: ["quarter", generateUsLocalEitReturn],
  US_LOCAL_EIT_ANNUAL: ["year", generateUsLocalEitAnnual],
  // US reports P5: the W-3 transmittal and the W-3c per calendar year.
  W3: ["year", generateUsW3],
  W3C: ["year", generateUsW3c],
};
// Australia BAS (PAYG withholding): months and quarters of the financial year (1 July - 30 June).
const AU_FY_MONTHS = ["July", "August", "September", "October", "November", "December", "January", "February", "March", "April", "May", "June"];
const AU_FY_QUARTERS = ["Q1 (Jul–Sep)", "Q2 (Oct–Dec)", "Q3 (Jan–Mar)", "Q4 (Apr–Jun)"];

// Australia reports generated for a month or quarter of the financial year.
const AU_PERIOD_GENERATORS = { AU_BAS: generateAuBas, AU_PAYDAY_SUPER: generateAuPaydaySuper, AU_SG_EXCEPTIONS: generateAuSgExceptions };

function AuBasFormPanel({ form, onGenerated }) {
  const { years, year, setYear, selected } = useYear(form);
  const [cycle, setCycle] = useState("QUARTERLY");
  const [period, setPeriod] = useState("");
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const options = cycle === "MONTHLY" ? AU_FY_MONTHS : AU_FY_QUARTERS;

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const generate = AU_PERIOD_GENERATORS[form.reportType] || generateAuBas;
      const report = await generate({ reportTemplateId: selected.templateId, financialYear: year, cycle, period: Number(period) });
      const check = (report.renderedData?.validation || []).some((w) => w.level === "WARNING") ? " Some checks need attention — see the report." : "";
      setStatus("done");
      setMessage(`Generated — report #${report.id}. It is listed in Report History.${check}`);
      onGenerated?.(report);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this report.");
    }
  }

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <YearSelect years={years} year={year} setYear={setYear} />
        <Field label={form.reportType === "AU_BAS" ? "BAS cycle" : "Period"}>
          <select className={inputClass} value={cycle} onChange={(e) => { setCycle(e.target.value); setPeriod(""); }}>
            <option value="QUARTERLY">Quarterly</option>
            <option value="MONTHLY">Monthly</option>
          </select>
        </Field>
        <Field label={cycle === "MONTHLY" ? "Month" : "Quarter"}>
          <select className={inputClass} value={period} onChange={(e) => setPeriod(e.target.value)}>
            <option value="">{cycle === "MONTHLY" ? "Select a month…" : "Select a quarter…"}</option>
            {options.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
          </select>
        </Field>
      </div>
      <p className="mt-2 text-[12px] text-foreground-secondary">
        {form.reportType === "AU_BAS"
          ? "W1 and W2 come from finalized Australia pay runs with a pay date in the period, checked against their STP Pay Events."
          : "Every payday in the period, the date the fund must receive the super (7 business days, public holidays excluded) and the fund's reply recorded under Statutory records."}
      </p>
      <div className="mt-4 flex justify-end">
        <GenerateButton busy={status === "generating"} disabled={!period || !selected} onClick={handleGenerate} label={`Generate ${form.name}`} />
      </div>
      <Result status={status} message={message} />
    </>
  );
}

const QUARTERS = ["Q1 (Jan–Mar)", "Q2 (Apr–Jun)", "Q3 (Jul–Sep)", "Q4 (Oct–Dec)"];
// South Africa tax-year months (tax year 2027 = March 2026 - February 2027).
const ZA_TAX_YEAR_MONTHS = ["March", "April", "May", "June", "July", "August", "September", "October", "November", "December", "January", "February"];

const UK_TAX_MONTHS = Array.from({ length: 12 }, (_, i) => {
  const months = ["Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr"];
  return `M${String(i + 1).padStart(2, "0")} (6 ${months[i]} – 5 ${months[i + 1]})`;
});

// UK EPS / PAYE-NIC payment (per tax month) and statutory pay records (per tax year), Bugs 19/20. The tax year is the
// template's own reporting year ("2026-27"); tax months run from the 6th to the 5th.
function UkPeriodFormPanel({ form, onGenerated }) {
  const { years, year, setYear, selected } = useYear(form);
  const [taxMonth, setTaxMonth] = useState("");
  const [flags, setFlags] = useState({ employerHasClaimedAllowance: false, noEmployeesPaid: false, finalSubmission: false });
  const [recovered, setRecovered] = useState("");
  const [cis, setCis] = useState("");
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const perMonth = form.generator !== "uk_tax_year";

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      const base = { reportTemplateId: selected.templateId, taxYear: year };
      const report = form.generator === "uk_eps"
        ? await generateUkEps({ ...base, periodKey: `M${String(taxMonth).padStart(2, "0")}`, ...flags, totalStatutoryPayRecovered: recovered, cisDeductionsSuffered: cis })
        : form.generator === "uk_tax_month"
        ? await generateUkPayePayment({ ...base, taxMonth: Number(taxMonth) })
        : form.reportType === "UK_P32"
        ? await generateUkP32(base)
        : form.reportType === "UK_P11D"
        ? await generateUkP11d(base)
        : await generateUkStatutoryPayRecords(base);
      setStatus("done");
      setMessage(`Generated — report #${report.id}. It is listed in Report History.`);
      onGenerated?.(report);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this report.");
    }
  }

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <YearSelect years={years} year={year} setYear={setYear} />
        {perMonth && (
          <Field label="Tax month">
            <select className={inputClass} value={taxMonth} onChange={(e) => setTaxMonth(e.target.value)}>
              <option value="">Select a tax month…</option>
              {UK_TAX_MONTHS.map((label, i) => <option key={label} value={i + 1}>{label}</option>)}
            </select>
          </Field>
        )}
      </div>
      {form.generator === "uk_eps" && (
        <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-2 text-[13px] text-foreground">
          {[["employerHasClaimedAllowance", "Employment Allowance claimed"], ["noEmployeesPaid", "No employees paid this period"],
            ["finalSubmission", "Final submission for the tax year"]].map(([key, label]) => (
            <label key={key} className="flex items-center gap-2">
              <input type="checkbox" checked={flags[key]} onChange={(e) => setFlags((f) => ({ ...f, [key]: e.target.checked }))} />
              {label}
            </label>
          ))}
          <Field label="Statutory pay recovered (optional)">
            <input className={inputClass} type="number" min="0" step="0.01" value={recovered} onChange={(e) => setRecovered(e.target.value)} />
          </Field>
          <Field label="CIS deductions suffered (optional)">
            <input className={inputClass} type="number" min="0" step="0.01" value={cis} onChange={(e) => setCis(e.target.value)}
              data-testid="uk-eps-cis" />
          </Field>
        </div>
      )}
      <div className="mt-4 flex justify-end">
        <GenerateButton busy={status === "generating"} disabled={!selected || (perMonth && !taxMonth)} onClick={handleGenerate} label={`Generate ${form.name}`} />
      </div>
      <Result status={status} message={message} />
    </>
  );
}

function PeriodFormPanel({ form, onGenerated }) {
  const { years, year, setYear, selected } = useYear(form);
  const [period, setPeriod] = useState("");
  const [status, setStatus] = useState("idle");
  const [message, setMessage] = useState("");
  const [kind, generate] = PERIOD_GENERATORS[form.reportType] || ["year", null];
  // South Africa: the reporting year is the SARS tax year (2027 = March 2026 - February 2027), so its months run
  // March to February and March - December belong to the calendar year before.
  const taxYearMonths = form.generator === "za_month";
  const options = kind === "month" ? (taxYearMonths ? ZA_TAX_YEAR_MONTHS : MONTHS) : kind === "quarter" ? QUARTERS : [];

  async function handleGenerate() {
    setStatus("generating");
    setMessage("");
    try {
      // reportingYear: the template's own year as written (Hong Kong: the year of assessment "2025/26").
      const payload = { reportTemplateId: selected.templateId, year: Number(year), reportingYear: year };
      if (kind !== "year") payload[kind] = Number(period);
      if (taxYearMonths && Number(period) >= 3) payload.year = Number(year) - 1;
      const report = await generate(payload);
      const check = actionNote(report) || (report.reconciliation?.status === "ATTENTION" ? " Some checks need attention — see the report." : "");
      setStatus("done");
      setMessage(`Generated — report #${report.id}. It is listed in Report History.${check}`);
      onGenerated?.(report);
    } catch (err) {
      setStatus("error");
      setMessage(err.message || "Could not generate this report.");
    }
  }

  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <YearSelect years={years} year={year} setYear={setYear} />
        {kind !== "year" && (
          <Field label={kind === "month" ? "Month" : "Quarter"}>
            <select className={inputClass} value={period} onChange={(e) => setPeriod(e.target.value)}>
              <option value="">{kind === "month" ? "Select a month…" : "Select a quarter…"}</option>
              {options.map((m, i) => <option key={m} value={taxYearMonths ? ((i + 2) % 12) + 1 : i + 1}>{m}</option>)}
            </select>
          </Field>
        )}
      </div>
      <div className="mt-4 flex justify-end">
        <GenerateButton busy={status === "generating"} disabled={(kind !== "year" && !period) || !selected || !generate} onClick={handleGenerate} label={`Generate ${form.name}`} />
      </div>
      <Result status={status} message={message} />
    </>
  );
}

export default function StatutoryFormPanel({ form, country, countryName, runs = [], onGenerated }) {
  const [year, setYear] = useState(form.years[0]?.reportingYear || "");

  if (form.generator === "in_form_138") {
    return (
      <div className="space-y-4">
        <INForm138Panel
          years={form.years.map((y) => y.reportingYear)}
          templates={form.years}
          filingCalendar={form.filingCalendar}
          onGenerated={onGenerated}
        />
        <INTdsLedgerPanel years={form.years.map((y) => y.reportingYear)} />
      </div>
    );
  }

  const perEmployee = [
    "in_form_122", "in_form_123", "in_form_124", "in_form_130", "ca_employee_form", "ca_certificate", "pr_employee_year", "pr_certificate",
    "uk_employee", "fr_employee", "nl_employee", "bb_employee", "bb_a47", "ie_employee", "nz_employee", "jp_employee", "sa_employee",
    "au_employee_year", "au_employee", "us_w2", "us_w2c", "us_w4", "bs_employee_year", "tt_employee_year", "jm_employee_year",
    "za_employee_year", "be_employee_year", "ie_employee_year", "hk_employee_ya",
  ].includes(form.generator);
  return (
    <div className="max-w-3xl rounded-[14px] border border-border bg-surface p-5 space-y-4" data-testid={`statutory-form-${form.reportType}`}>
      <div>
        <h3 className="flex items-center gap-2 text-[15px] font-bold text-foreground">
          <FileText size={16} className="text-primary" /> {form.name}
        </h3>
        <p className="mt-1 text-[12px] text-foreground-secondary">
          {form.description || `${countryName} statutory report`}
          {form.regulatoryAuthority ? ` · ${form.regulatoryAuthority}` : ""}
          {` · ${perEmployee || form.documentScope === "PER_EMPLOYEE" ? "one document per employee" : "employer-level"}`}
        </p>
      </div>

      <div>
        <p className="mb-1.5 text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Due dates</p>
        <DueDates calendar={form.filingCalendar} year={form.generator === "dedicated" ? year : undefined} />
      </div>

      {form.generator === "dedicated" ? (
        <div className="rounded-[12px] border border-border bg-background p-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <YearSelect years={form.years.map((y) => y.reportingYear)} year={year} setYear={setYear} />
          </div>
          <p className="mt-3 text-[12px] text-foreground-secondary">
            {form.name} is generated in {countryName} Compliance, where its own statutory checks run.
          </p>
          <Link to="/payroll/compliances" className="mt-3 inline-flex items-center gap-1.5 text-[13px] font-semibold text-primary hover:underline">
            Open Compliance <ExternalLink size={13} />
          </Link>
        </div>
      ) : ["au_bas", "au_fy_period"].includes(form.generator) ? (
        <AuBasFormPanel form={form} onGenerated={onGenerated} />
      ) : ["gy_form_2", "au_fy"].includes(form.generator) ? (
        <YearFormPanel form={form} onGenerated={onGenerated} />
      ) : ["uk_eps", "uk_tax_month", "uk_tax_year"].includes(form.generator) ? (
        <UkPeriodFormPanel form={form} onGenerated={onGenerated} />
      ) : ["bs_month", "do_month", "do_year", "ky_month", "tt_month", "tt_year", "jm_month", "jm_year", "gy_month", "fr_month", "bb_month", "bb_year", "ie_month", "nz_month", "nz_year", "hk_ya", "hk_month", "ae_month", "se_month", "se_year", "sg_year", "sa_month", "ch_month", "ch_year", "pr_month", "pr_quarter", "pr_year", "ca_year", "ca_month", "ca_pd7a", "us_quarter", "us_year", "za_month", "za_year", "be_month", "be_quarter", "be_year"].includes(form.generator) ? (
        <PeriodFormPanel form={form} onGenerated={onGenerated} />
      ) : perEmployee ? (
        <EmployeeFormPanel form={form} country={country} onGenerated={onGenerated} />
      ) : (
        <RunFormPanel form={form} country={country} runs={runs} onGenerated={onGenerated} />
      )}
    </div>
  );
}
