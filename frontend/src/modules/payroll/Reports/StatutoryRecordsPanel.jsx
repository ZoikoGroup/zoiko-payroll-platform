import { useState } from "react";
import { listStatutoryRecords, recordStatutoryRecord, reverseStatutoryRecord } from "../../../service/payrollService";
import ConfirmDialog from "../../../components/ConfirmDialog";
import {
  EmployeeSelect, Field, LoadGate, Notice, PrimaryButton, cardClass, formatDate, inputClass, sectionTitleClass,
  useCountryEmployees, useLoadState,
} from "./reportsUi";

// UK / Canada / Australia / US / Caribbean statutory records (reports Phase 3; Australia P2; US P1; Caribbean P1). Facts the P45 / P60 / P11D /
// ROE / T4 Summary need that payroll does not produce, typed in from your own
// documents. Optional — payroll never waits for them; a report without one
// says "Not recorded". A wrong entry is reversed, never edited.
function currentUkTaxYear() {
  const now = new Date();
  const m = now.getMonth() + 1;
  const startYear = m > 4 || (m === 4 && now.getDate() >= 6) ? now.getFullYear() : now.getFullYear() - 1;
  return `${startYear}-${String(startYear + 1).slice(-2)}`;
}

const thisMonth = () => new Date().toISOString().slice(0, 7);
const thisYear = () => String(new Date().getFullYear());
const thisQuarter = () => { const d = new Date(); return `${d.getFullYear()}-Q${Math.floor(d.getMonth() / 3) + 1}`; };

// fields: [key, label, kind] — kind: "money" | "text" | "date" | "select:<optionsKey>" | "hours"
const TYPES = {
  UK: [
    {
      type: "UK_PREVIOUS_EMPLOYMENT", label: "Previous employment (P45 part 3)", employee: true,
      period: ["Tax year", currentUkTaxYear, "2026-27"],
      help: "Pay and tax from the employee's previous job this tax year, from their P45. Shown on the P45 and P60.",
      fields: [["pay", "Pay to date", "money"], ["tax", "Tax to date", "money"], ["employerName", "Previous employer", "text"],
               ["payeReference", "Previous employer PAYE reference", "text"], ["leavingDate", "Leaving date", "date"]],
      summary: (d) => `Pay ${d.pay} / tax ${d.tax}${d.employerName ? ` — ${d.employerName}` : ""}`,
    },
    {
      type: "UK_P11D_BENEFIT", label: "P11D benefit", employee: true,
      period: ["Tax year", currentUkTaxYear, "2026-27"],
      help: "One benefit in kind, as its cash equivalent worked out under HMRC's rules (Zoiko does not value benefits).",
      fields: [["section", "P11D section", "select:p11dSections"], ["description", "Description", "text"],
               ["cashEquivalent", "Cash equivalent", "money"]],
      summary: (d) => `${d.section} — ${d.description || ""} ${d.cashEquivalent}`,
    },
    {
      type: "UK_PAYE_PAYMENT", label: "HMRC PAYE payment", employee: false,
      period: ["Tax year", currentUkTaxYear, "2026-27"],
      help: "A payment you made to HMRC for a tax month's PAYE and NIC. The P32 and the PAYE / NIC payment report show the month as paid.",
      fields: [["taxMonth", "Tax month", "select:ukTaxMonths"], ["amount", "Amount paid", "money"], ["paidDate", "Date paid", "date"],
               ["reference", "Payment reference", "text"]],
      summary: (d) => `M${String(d.taxMonth).padStart(2, "0")} — ${d.amount} paid ${d.paidDate}${d.reference ? ` · ${d.reference}` : ""}`,
    },
  ],
  CA: [
    {
      type: "CA_ROE_DETAILS", label: "ROE details", employee: true,
      period: ["Last day for which paid (Block 11)", () => "", "2026-11-20"], periodKind: "date",
      help: "The ROE facts payroll does not hold. The ROE generated for the same last day paid shows them.",
      fields: [["serialNumber", "Serial number", "text"], ["reasonCode", "Reason code (Block 16)", "select:roeReasonCodes"],
               ["recall", "Expected recall (date, UNKNOWN or NOT_RETURNING)", "text"],
               ["totalInsurableHours", "Total insurable hours (15A)", "money"],
               ["hoursByPeriod", "Hours per pay period, latest first (e.g. 80, 80, 72)", "hours"],
               ["vacationPay", "Vacation pay on final pay period (17A)", "money"], ["comments", "Comments (Block 18)", "text"]],
      summary: (d) => `Reason ${d.reasonCode}${d.serialNumber ? ` · serial ${d.serialNumber}` : ""}${d.totalInsurableHours != null ? ` · ${d.totalInsurableHours} h` : ""}`,
    },
    {
      type: "CA_REMITTANCE_PAYMENT", label: "CRA remittance payment", employee: false,
      period: ["Remittance month", thisMonth, "2026-11"],
      help: "A payment you made to the CRA for a month's source deductions (CPP, EI, income tax). Used by the T4 Summary.",
      fields: [["amount", "Amount remitted", "money"], ["paidDate", "Date paid", "date"],
               ["confirmationNumber", "Confirmation number", "text"]],
      summary: (d) => `${d.amount} paid ${d.paidDate}${d.confirmationNumber ? ` · ${d.confirmationNumber}` : ""}`,
    },
    {
      type: "CA_RQ_REMITTANCE_PAYMENT", label: "Revenu Québec remittance payment", employee: false,
      period: ["Remittance month", thisMonth, "2026-11"],
      help: "A payment you made to Revenu Québec for a month's source deductions and employer contributions (QPP, QPIP, Québec tax, HSF, CNT). Used by the Revenu Québec return and the RL-1 Summary.",
      fields: [["amount", "Amount remitted", "money"], ["paidDate", "Date paid", "date"],
               ["confirmationNumber", "Confirmation number", "text"]],
      summary: (d) => `${d.amount} paid ${d.paidDate}${d.confirmationNumber ? ` · ${d.confirmationNumber}` : ""}`,
    },
    {
      type: "CA_T4A_PAYMENT", label: "Contractor payment (T4A)", employee: false,
      period: ["Calendar year", thisYear, "2026"],
      help: "Fees, commissions or other income you paid a contractor in the year (contractors are not paid through payroll). One entry per contractor per year, with the year's totals. Used by the T4A slips and T4A Summary.",
      fields: [["recipientName", "Recipient name", "text"], ["recipientNumber", "SIN or business number", "text"],
               ["address", "Address", "text"], ["province", "Province", "select:caProvinces"],
               ["box048", "Fees for services (box 048)", "money"], ["box020", "Self-employed commissions (box 020)", "money"],
               ["box028", "Other income (box 028)", "money"], ["box022", "Income tax deducted (box 022)", "money"]],
      summary: (d) => `${d.recipientName}${d.province ? ` (${d.province})` : ""} — fees ${d.box048 ?? 0}${d.box020 ? ` · commissions ${d.box020}` : ""}${d.box028 ? ` · other ${d.box028}` : ""}`,
    },
  ],
  AU: [
    {
      type: "AU_BAS_PAYMENT", label: "ATO BAS payment", employee: false,
      period: ["BAS period", () => "", "2026-27-Q1 or 2026-07"],
      help: "A payment you made to the ATO for a BAS period's PAYG withholding: 2026-27-Q1 for a quarterly BAS, 2026-07 for a monthly one. The BAS PAYG withholding report shows it.",
      fields: [["amount", "Amount paid", "money"], ["paidDate", "Date paid", "date"], ["reference", "Payment reference", "text"]],
      summary: (d) => `${d.amount} paid ${d.paidDate}${d.reference ? ` · ${d.reference}` : ""}`,
    },
    {
      type: "AU_SUPER_FUND_RESPONSE", label: "Super fund response", employee: true,
      period: ["Pay date of the contribution", () => "", "2026-07-31"], periodKind: "date",
      help: "What the super fund replied about one employee's payday contribution: received (with the date and amount) or rejected (with the reason). The Payday Super, SuperStream and SG charge exceptions reports use it.",
      fields: [["outcome", "Fund's reply", "select:superFundOutcomes"], ["responseDate", "Date of the reply", "date"],
               ["amount", "Amount received", "money"], ["reference", "Fund reference", "text"], ["reason", "Reason (if rejected)", "text"]],
      summary: (d) => `${d.outcome === "REJECTED" ? "Rejected" : "Received"} ${d.responseDate}${d.amount != null ? ` · ${d.amount}` : ""}${d.reason ? ` — ${d.reason}` : ""}`,
    },
  ],  // US reports P1 (2026-12-24): deposits and payments the US returns compare with what payroll withheld.
  US: [
    {
      type: "US_FEDERAL_DEPOSIT", label: "Federal tax deposit (EFTPS)", employee: false,
      period: ["Quarter", thisQuarter, "2026-Q3"],
      help: "A deposit you made through EFTPS: Form 941 taxes (income tax withheld plus both shares of Social Security and Medicare) or Form 940 FUTA tax. Form 941 line 13, Schedule B and Form 940 line 13 use it.",
      fields: [["form", "Deposit for", "select:usFederalDepositForms"], ["amount", "Amount deposited", "money"],
               ["paidDate", "Date deposited", "date"], ["liabilityDate", "Payday it covers (optional)", "date"],
               ["reference", "EFTPS confirmation number", "text"]],
      summary: (d) => `Form ${d.form} · ${d.amount} deposited ${d.paidDate}${d.liabilityDate ? ` for payday ${d.liabilityDate}` : ""}${d.reference ? ` · ${d.reference}` : ""}`,
    },
    {
      type: "US_STATE_WH_DEPOSIT", label: "State withholding deposit", employee: false,
      period: ["Month withheld", thisMonth, "2026-07"],
      help: "A deposit of state income tax you withheld in a month, made to the state revenue department. The state withholding return and its annual reconciliation use it.",
      fields: [["state", "State", "select:usStates"], ["amount", "Amount deposited", "money"], ["paidDate", "Date deposited", "date"],
               ["reference", "Payment reference", "text"]],
      summary: (d) => `${d.state} · ${d.amount} deposited ${d.paidDate}${d.reference ? ` · ${d.reference}` : ""}`,
    },
    {
      type: "US_LOCAL_TAX_PAYMENT", label: "Local tax payment (EIT / LST)", employee: false,
      period: ["Quarter", thisQuarter, "2026-Q3"],
      help: "A payment of local earned income tax and/or local services tax to the tax collector for a work location (Pennsylvania Act 32). The local tax return uses it.",
      fields: [["psdCode", "PSD code (6 digits)", "text"], ["taxType", "Tax paid", "select:usLocalTaxTypes"],
               ["amount", "Amount paid", "money"], ["paidDate", "Date paid", "date"], ["reference", "Payment reference", "text"]],
      summary: (d) => `PSD ${d.psdCode} · ${d.taxType} · ${d.amount} paid ${d.paidDate}${d.reference ? ` · ${d.reference}` : ""}`,
    },
  ],
  // Caribbean reports P1 (2026-12-27): payments the monthly returns are matched against, and the items they list.
  DO: [
    monthPayment("DO_DGII_PAYMENT", "DGII payment (IR-3)", "Month withheld",
      "A payment you made to DGII for a month's ISR withheld from salaries. The IR-3 return is matched against it."),
    monthPayment("DO_TSS_PAYMENT_RECORD", "TSS payment", "Contribution month",
      "A payment of the month's TSS notification (SFS, AFP, SRL and INFOTEP). The TSS notification and payment report is matched against it.",
      [["notificationNumber", "TSS notification number", "text"]]),
    {
      type: "DO_IR17_ITEM", label: "IR-17 supplementary payment", employee: true,
      period: ["Month paid", thisMonth, "2026-11"],
      help: "A payment or benefit outside salary that is declared on IR-17 (for example a company vehicle for personal use), with the rate DGII applies. Payroll does not calculate it.",
      fields: [["description", "Description", "text"], ["value", "Value", "money"], ["ratePct", "Rate (%)", "money"],
               ["tax", "Tax withheld (blank = value x rate)", "money"]],
      summary: (d) => `${d.description} — ${d.value} at ${d.ratePct}% = ${d.tax}`,
    },
  ],
  BB: [
    monthPayment("BB_PAYE_PAYMENT", "BRA PAYE payment (A47:004)", "Month withheld",
      "A payment you made to the Barbados Revenue Authority for a month's PAYE. The A47:004 remittance form and the PAYE annual reconciliation use it."),
    monthPayment("BB_NIS_PAYMENT", "NIS payment", "Contribution month",
      "A payment you made to the National Insurance and Social Security Service for a month's NIS and Resilience Fund contributions. The NIS schedule is matched against it."),
  ],
  BS: [
    monthPayment("BS_NIB_PAYMENT", "NIB payment", "Contribution month",
      "A payment you made to the National Insurance Board for a month's contributions. The NIB return and the payment and arrears reconciliation use it."),
    {
      type: "BS_NIB_ARREARS_ITEM", label: "NIB arrears (employee share not deducted)", employee: true,
      period: ["Month the arrears belong to", thisMonth, "2026-10"],
      help: "An employee share of NIB that was not deducted on time. The employer bears it; it is never taken back from later pay. The payment and arrears reconciliation lists it.",
      fields: [["amount", "Employee share not deducted", "money"], ["paidWithMonth", "Paid with the return for (e.g. 2026-11)", "text"],
               ["treatment", "Treatment", "text"]],
      summary: (d) => `${d.amount}${d.paidWithMonth ? ` paid with ${d.paidWithMonth}` : ""}${d.treatment ? ` — ${d.treatment}` : ""}`,
    },
  ],
  KY: [
    {
      type: "KY_PENSION_REMITTANCE", label: "Pension remittance", employee: false,
      period: ["Contribution month", thisMonth, "2026-11"],
      help: "A remittance of the month's pension contributions (employee and employer) to the pension provider, with the provider's acknowledgement. The pension reconciliation uses it.",
      fields: [["amount", "Amount remitted", "money"], ["paidDate", "Date paid", "date"], ["reference", "Payment reference", "text"],
               ["allocatedAmount", "Amount the provider allocated", "money"], ["acknowledgement", "Provider acknowledgement", "text"],
               ["acknowledgedDate", "Date acknowledged", "date"]],
      summary: (d) => `${d.amount} paid ${d.paidDate}${d.acknowledgement ? ` · acknowledged ${d.acknowledgement}` : ""}`,
    },
    monthPayment("KY_HEALTH_PREMIUM_PAYMENT", "Health insurance premium payment", "Premium month",
      "A premium payment you made to the health insurer for a month. The health premium reconciliation uses it."),
  ],
  // Caribbean reports 2 P1 (2026-12-28): Puerto Rico, Trinidad and Tobago, Jamaica and Guyana payments.
  PR: [
    monthPayment("PR_HACIENDA_DEPOSIT", "Hacienda deposit (499R-1A)", "Month withheld",
      "A deposit you made to Hacienda for a month's Puerto Rico income tax withheld. The 499R-1A, 499R-1B and 499R-3 are matched against it."),
    {
      type: "PR_IRS_DEPOSIT", label: "IRS deposit (Form 941 / 940)", employee: false,
      period: ["Month the deposit is for", thisMonth, "2026-11"],
      help: "A federal deposit (EFTPS) for Social Security and Medicare (Form 941) or FUTA (Form 940). Form 941 and Form 940 are matched against it.",
      fields: [["form", "Return it pays", "select:prIrsDepositForms"],
               ["amount", "Amount paid", "money"], ["paidDate", "Date paid", "date"], ["reference", "Payment reference", "text"]],
      summary: (d) => `Form ${d.form} · ${d.amount} paid ${d.paidDate}${d.reference ? ` · ${d.reference}` : ""}`,
    },
  ],
  TT: [
    monthPayment("TT_BIR_PAYMENT", "BIR payment (PAYE and Health Surcharge)", "Month withheld",
      "A payment you made to the Board of Inland Revenue for a month's PAYE and Health Surcharge. The monthly return and the TD4 Summary use it."),
    monthPayment("TT_NIB_PAYMENT", "NIBTT payment", "Contribution month",
      "A payment you made to the National Insurance Board for a month's contributions. The NIB schedule is matched against it."),
  ],
  JM: [
    monthPayment("JM_SO1_PAYMENT", "SO1 payment to TAJ", "Month withheld",
      "A payment you made to Tax Administration Jamaica with the month's SO1 (PAYE, NIS, NHT, Education Tax and HEART). The SO1 and SO2 are matched against it."),
  ],
  GY: [
    monthPayment("GY_GRA_PAYMENT", "GRA payment (Form 5)", "Month withheld",
      "A payment you made to the Guyana Revenue Authority for a month's PAYE. Form 5 and Form 2 are matched against it."),
    monthPayment("GY_NIS_PAYMENT", "NIS payment", "Contribution month",
      "A payment you made to the National Insurance Scheme for a month's contributions. The NIS schedules and summary are matched against it."),
  ],
  // NZ / IE / HK / AE forms P1 (2027-01-01): Revenue, MPF and GPSSA payments, and Hong Kong IR56M payees.
  IE: [
    monthPayment("IE_REVENUE_PAYMENT", "Revenue payment (PAYE, USC, PRSI, LPT)", "Month of the liability",
      "A payment you made to Revenue for a month's PAYE, USC, PRSI and LPT. The Revenue monthly statement is matched against it."),
  ],
  HK: [
    monthPayment("HK_MPF_PAYMENT", "MPF contribution payment", "Contribution month",
      "A payment you made to the MPF trustee (eMPF) for a month's employee and employer contributions. The MPF remittance statement is matched against it."),
    {
      type: "HK_IR56M_PAYEE", label: "Payment to a non-employee (IR56M)", employee: false,
      period: ["Year of assessment", currentHkYearOfAssessment, "2026-27"],
      help: "Commission, fees or royalties you paid in the year of assessment (1 April to 31 March) to a person who is not your employee. One entry per payee and kind of payment, with the year's total. Used by the IR56M.",
      fields: [["payeeName", "Payee name", "text"], ["idNumber", "HKID or passport number", "text"],
               ["businessRegistration", "Business registration number", "text"], ["address", "Address", "text"],
               ["nature", "Paid for", "select:hkIr56mNatures"], ["periodFrom", "Paid from", "date"],
               ["periodTo", "Paid to", "date"], ["amount", "Amount paid in the year", "money"]],
      summary: (d) => `${d.payeeName} — ${d.nature} ${d.amount}`,
    },
  ],
  AE: [
    monthPayment("AE_GPSSA_PAYMENT", "GPSSA pension payment", "Contribution month",
      "A payment you made to GPSSA (or ADPF) for a month's pension contributions. The GPSSA pension report is matched against it."),
  ],
};

// Hong Kong year of assessment: 1 April to 31 March, written 2026-27.
function currentHkYearOfAssessment() {
  const now = new Date();
  const startYear = now.getMonth() + 1 >= 4 ? now.getFullYear() : now.getFullYear() - 1;
  return `${startYear}-${String(startYear + 1).slice(-2)}`;
}

// A month's payment: amount, date paid, reference (plus any extra fields).
function monthPayment(type, label, periodLabel, help, extra = []) {
  return {
    type, label, employee: false, period: [periodLabel, thisMonth, "2026-11"], help,
    fields: [["amount", "Amount paid", "money"], ["paidDate", "Date paid", "date"], ["reference", "Payment reference", "text"], ...extra],
    summary: (d) => `${d.amount} paid ${d.paidDate}${d.notificationNumber ? ` · notification ${d.notificationNumber}` : ""}${d.reference ? ` · ${d.reference}` : ""}`,
  };
}

const TAX_YEAR = /^\d{4}-\d{2}$/;

// One stable fetcher per (record type, period), so useLoadState loads again
// only when either changes.
const FETCHERS = new Map();
function recordsFetcher(recordType, periodKey) {
  const key = `${recordType}|${periodKey}`;
  if (!FETCHERS.has(key)) {
    FETCHERS.set(key, () => (recordType && periodKey !== null
      ? listStatutoryRecords({ recordType, periodKey: periodKey || undefined }) : Promise.resolve(null)));
  }
  return FETCHERS.get(key);
}

export default function StatutoryRecordsPanel({ country }) {
  const types = TYPES[country] || [];
  const [typeKey, setTypeKey] = useState(types[0]?.type || "");
  const spec = types.find((t) => t.type === typeKey) || types[0];
  const [periodKey, setPeriodKey] = useState(spec ? spec.period[1]() : "");
  const employeeState = useCountryEmployees(country);
  const [employeeId, setEmployeeId] = useState("");
  const [values, setValues] = useState({});
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [reversing, setReversing] = useState(null);
  const specType = spec?.type;
  // A half-typed tax year ("2026-2") is not fetched; the list waits for a whole one.
  const yearLike = ["Tax year", "Year of assessment"].includes(spec?.period[0]);
  const queryPeriod = yearLike && periodKey && !TAX_YEAR.test(periodKey) ? null : periodKey;
  const recordsState = useLoadState(recordsFetcher(specType, queryPeriod));

  if (!spec) return null;
  const isTaxYear = yearLike;
  const periodInvalid = isTaxYear && periodKey && !TAX_YEAR.test(periodKey);

  function changeType(next) {
    const nextSpec = types.find((t) => t.type === next);
    setTypeKey(next);
    setValues({});
    setPeriodKey(nextSpec ? nextSpec.period[1]() : "");
  }

  function payload() {
    const out = {};
    spec.fields.forEach(([key, , kind]) => {
      const raw = values[key];
      if (raw === undefined || raw === "") return;
      out[key] = kind === "hours"
        ? String(raw).split(",").map((h) => h.trim()).filter(Boolean)
        : raw;
    });
    return out;
  }

  async function handleRecord() {
    setSaving(true);
    setError("");
    try {
      await recordStatutoryRecord({ recordType: spec.type, periodKey, employeeId: spec.employee ? employeeId : null, data: payload() });
      setValues({});
      recordsState.reload();
    } catch (err) {
      setError(err.message || "Could not record this entry.");
    } finally {
      setSaving(false);
    }
  }

  async function handleReverse(reason) {
    setSaving(true);
    setError("");
    try {
      await reverseStatutoryRecord(reversing.id, reason);
      setReversing(null);
      recordsState.reload();
    } catch (err) {
      setError(err.message || "Could not reverse this entry.");
      setReversing(null);
    } finally {
      setSaving(false);
    }
  }

  const data = recordsState.data;
  const options = data?.options || {};
  const active = data?.active || [];
  const showPeriod = (value) => (spec.periodKind === "date" ? formatDate(value) : value);
  return (
    <div className={`max-w-4xl ${cardClass}`} data-testid="statutory-records">
      <h3 className={`mb-1 ${sectionTitleClass}`}>Statutory records</h3>
      <p className="mb-4 text-[12px] text-foreground-secondary">
        Optional. Facts from your own documents that the reports print but payroll does not hold. Payroll never waits
        for them; a report without one says &quot;Not recorded&quot;. A wrong entry is reversed, not edited.
      </p>
      <div className="mb-2 grid grid-cols-1 sm:grid-cols-2 gap-3">
        <Field label="Record">
          <select className={inputClass} value={spec.type} onChange={(e) => changeType(e.target.value)}>
            {types.map((t) => <option key={t.type} value={t.type}>{t.label}</option>)}
          </select>
        </Field>
        <Field label={spec.period[0]}>
          <input className={inputClass} type={spec.periodKind === "date" ? "date" : "text"} value={periodKey}
                 placeholder={spec.period[2]} onChange={(e) => setPeriodKey(e.target.value.trim())}
                 aria-invalid={periodInvalid || undefined} />
          {periodInvalid && <span className="mt-1 block text-[11px] text-error">Use the form {spec.period[2]}.</span>}
        </Field>
      </div>
      <p className="mb-4 text-[12px] text-foreground-muted">{spec.help}</p>

      <h4 className="mb-2 text-[13px] font-bold text-foreground">Recorded{periodKey ? ` · ${showPeriod(periodKey)}` : ""}</h4>
      <LoadGate state={recordsState} loadingText="Loading the records…">
        {active.length > 0 ? (
          <div className="mb-5 overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead>
                <tr className="text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
                  {spec.employee && <th scope="col" className="py-1.5">Employee</th>}<th scope="col">Period</th><th scope="col">Details</th>
                  <th scope="col"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {active.map((r) => (
                  <tr key={r.id}>
                    {spec.employee && <td className="py-1.5 pr-3 font-semibold text-foreground">{r.employeeName || r.employeeId}</td>}
                    <td className="pr-3 text-foreground-secondary whitespace-nowrap">{showPeriod(r.periodKey)}</td>
                    <td className="pr-3 text-foreground-secondary">{spec.summary(r.data || {})}</td>
                    <td className="text-right">
                      <button type="button" onClick={() => setReversing(r)} className="text-[12px] font-semibold text-error hover:underline">
                        Reverse
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mb-5 text-[12px] text-foreground-muted">Nothing recorded{periodKey ? ` for ${showPeriod(periodKey)}` : ""}.</p>
        )}
      </LoadGate>

      <h4 className="mb-2 border-t border-border pt-4 text-[13px] font-bold text-foreground">Add a record</h4>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {spec.employee && (
          <EmployeeSelect employees={employeeState.data} value={employeeId} onChange={setEmployeeId}
            loading={employeeState.loading} error={employeeState.error} />
        )}
        {spec.fields.map(([key, label, kind]) => (
          <Field key={key} label={label}>
            {kind.startsWith("select:") ? (
              <select className={inputClass} value={values[key] || ""} onChange={(e) => setValues((p) => ({ ...p, [key]: e.target.value }))}>
                <option value="">Choose…</option>
                {Object.entries(options[kind.slice(7)] || {}).map(([code, text]) => (
                  <option key={code} value={code}>{text} ({code})</option>
                ))}
              </select>
            ) : (
              <input className={inputClass} type={kind === "date" ? "date" : kind === "money" ? "number" : "text"}
                     step={kind === "money" ? "0.01" : undefined} value={values[key] || ""}
                     onChange={(e) => setValues((p) => ({ ...p, [key]: e.target.value }))} />
            )}
          </Field>
        ))}
      </div>
      <div className="mt-4 flex justify-end">
        <PrimaryButton busy={saving && !reversing} busyLabel="Saving…" onClick={handleRecord}
          disabled={!periodKey || periodInvalid || (spec.employee && !employeeId)}>
          Record
        </PrimaryButton>
      </div>
      {error && <div className="mt-3"><Notice tone="error">{error}</Notice></div>}
      {reversing && (
        <ConfirmDialog
          title="Reverse this entry?"
          message={`${spec.label}${reversing.employeeName ? ` for ${reversing.employeeName}` : ""}. The entry stays on record as reversed.`}
          confirmLabel="Reverse entry"
          reason
          reasonLabel="Reason for the reversal"
          busy={saving}
          onConfirm={handleReverse}
          onClose={() => setReversing(null)}
        />
      )}
    </div>
  );
}
