import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { X, ListTree, LayoutTemplate, Table } from "lucide-react";
import StatutoryTraceDrawer from "../../../components/payroll/StatutoryTraceDrawer";
import { formatCurrency, getCurrencyForJurisdiction } from "../../../utils/currency";
import { earningLabels, netInWordsLine } from "../../../utils/payslipProfile";
import { getPayrollLabels, getIdentityField, getIncomeTaxLines } from "../../../utils/jurisdictionLabels";
import { payslipPaymentModeText, bankBtfLabel, combineRoutingValue } from "../Payroll_Employees/bankFieldsFor";
import { nlEmployeeLines, nlEmployerLines } from "../PayRollRuns/nlPayslipLines";
import { beEmployeeLines, beEmployerLines, beObligationLines } from "../PayRollRuns/bePayslipLines";
import { getPayslipById, getPayslipRenderedHtml } from "../../../service/payrollService";
import MexicoRecibo from "./MexicoRecibo";

const printStyles = `
@media print {
  @page { size: A4; margin: 0; }
  body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .ps-backdrop { display: none !important; }
  .ps-outer { position: fixed !important; inset: 0 !important; display: flex !important; align-items: stretch !important; justify-content: center !important; padding: 0 !important; z-index: 9999 !important; }
  .ps-inner { width: 210mm !important; height: 297mm !important; max-height: none !important; max-width: none !important; border-radius: 0 !important; box-shadow: none !important; display: flex !important; flex-direction: column !important; overflow: hidden !important; }
  .ps-close-btn { display: none !important; }
  .ps-main { flex: 1 !important; display: flex !important; flex-direction: column !important; }
  .ps-body { flex: 1 !important; }
  .ps-footer { margin-top: auto !important; }
  .ps-no-print { display: none !important; }
}
`;

// isIndia gates the Indian numbering system (Lakh/Crore) and "Paise" — every
// other jurisdiction (including the 6 core countries this previously
// affected too, not just the newer Caribbean/PR ones) uses standard
// international Thousand/Million/Billion grouping and "Cents" instead.
const amountToWords = (n, isIndia = true) => {
  if (n == null || isNaN(n)) return "Zero";
  const a = ["","One","Two","Three","Four","Five","Six","Seven","Eight","Nine","Ten","Eleven","Twelve","Thirteen","Fourteen","Fifteen","Sixteen","Seventeen","Eighteen","Nineteen"];
  const b = ["","","Twenty","Thirty","Forty","Fifty","Sixty","Seventy","Eighty","Ninety"];
  const num = Math.round(n * 100) / 100;
  const whole = Math.floor(num);
  const dec = Math.round((num - whole) * 100);
  const convert = (m) => {
    if (m < 20) return a[m];
    if (m < 100) return b[Math.floor(m / 10)] + (m % 10 ? " " + a[m % 10] : "");
    if (m < 1000) return a[Math.floor(m / 100)] + " Hundred" + (m % 100 ? " " + convert(m % 100) : "");
    if (isIndia) {
      if (m < 100000) return convert(Math.floor(m / 1000)) + " Thousand" + (m % 1000 ? " " + convert(m % 1000) : "");
      if (m < 10000000) return convert(Math.floor(m / 100000)) + " Lakh" + (m % 100000 ? " " + convert(m % 100000) : "");
      return convert(Math.floor(m / 10000000)) + " Crore" + (m % 10000000 ? " " + convert(m % 10000000) : "");
    }
    if (m < 1000000) return convert(Math.floor(m / 1000)) + " Thousand" + (m % 1000 ? " " + convert(m % 1000) : "");
    if (m < 1000000000) return convert(Math.floor(m / 1000000)) + " Million" + (m % 1000000 ? " " + convert(m % 1000000) : "");
    return convert(Math.floor(m / 1000000000)) + " Billion" + (m % 1000000000 ? " " + convert(m % 1000000000) : "");
  };
  let words = whole === 0 ? "Zero" : convert(whole);
  if (dec > 0) words += " and " + convert(dec) + (isIndia ? " Paise" : " Cents");
  return words;
};

// Switzerland: employee-side lines read from the payslip's own frozen snapshot
// (totalsAll, per obligation) — the generic PF/ESI/... columns do not exist
// for CH. Labels name the Swiss social insurance; amounts are never computed here.
const CH_EMPLOYEE_LINES = [
  ["ch_ahv_employee", "AHV — old-age & survivors insurance"],
  ["ch_iv_employee", "IV — invalidity insurance"],
  ["ch_eo_employee", "EO — loss-of-earnings allowance"],
  ["ch_alv_employee", "ALV — unemployment insurance"],
  ["ch_bvg_employee", "BVG — occupational pension"],
  ["ch_uvg_employee", "NBU — non-occupational accident insurance"],
  ["ch_ktg_employee", "KTG — daily sickness allowance insurance"],
  ["ch_fak_employee", "FAK — family allowance fund (employee share)"],
  ["ch_qst_total", "Source tax (QST)"],
];

const isUkCountry = (c) => ["UK", "GB"].includes((c || "").toUpperCase());

const ukDate = (iso) => {
  if (!iso) return "\u2014";
  const d = new Date(`${String(iso).slice(0, 10)}T00:00:00`);
  return isNaN(d) ? iso : d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
};

export default function PayslipStub({ payslip, onClose, currencyCode = "INR", company = null }) {
  const [traceOpen, setTraceOpen] = useState(false);
  // Payslip templates: only when the organisation has assigned one (and the
  // payslip can be shown through it) does the server return a rendered
  // document; otherwise (404/409) the standard statutory payslip stays.
  const [templateState, setTemplateState] = useState({ id: null, doc: null });
  const [viewMode, setViewMode] = useState("template");
  useEffect(() => {
    if (!payslip?.id) return undefined;
    let cancelled = false;
    getPayslipRenderedHtml(payslip.id)
      .then((res) => { if (!cancelled && res?.renderedHtml) setTemplateState({ id: payslip.id, doc: res }); })
      .catch(() => { /* no template for this payslip: statutory view */ });
    return () => { cancelled = true; };
  }, [payslip?.id]);
  const templateDoc = templateState.id === payslip?.id ? templateState.doc : null;
  const showTemplate = viewMode === "template" && !!templateDoc;
  // UK: tax code/basis, NI category, tax period, employer refs and
  // year-to-date totals come from the single-payslip API (ukPayslip).
  const [ukDetails, setUkDetails] = useState(null);
  const isUk = isUkCountry(payslip?.country || payslip?.countryCode);
  useEffect(() => {
    if (!payslip?.id || !isUk) return undefined;
    let cancelled = false;
    getPayslipById(payslip.id)
      .then((d) => { if (!cancelled) setUkDetails(d?.ukPayslip || null); })
      .catch(() => { if (!cancelled) setUkDetails(null); });
    return () => { cancelled = true; };
  }, [payslip?.id, isUk]);
  useEffect(() => {
    if (!payslip) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [payslip]);

  if (!payslip) return null;

  // Mexico: Recibo de nómina v2.0 — its own document (CFDI and payment states,
  // SAT codes, employer costs apart), drawn from the server's recibo view. A
  // blocked Mexican payslip (no result) keeps the blocked view below.
  if ((payslip.country || payslip.countryCode) === "MX" && payslip.mxCalculationSnapshot?.result
      && payslip.status !== "FAILED") {
    return <MexicoRecibo payslip={payslip} onClose={onClose} />;
  }

  const companyName = company?.name?.trim() || "Company name not set";
  const companyAddress = company?.address?.trim() || "Address not set — add it in Compliance › Company Details";

  const fmt = (n) => formatCurrency(n || 0, currencyCode);
  const labels = getPayrollLabels(payslip.country);
  const identity = getIdentityField(payslip);

  const chSnapshot = (payslip.country || payslip.countryCode) === "CH" ? payslip.chCalculationSnapshot : null;
  const chTotals = chSnapshot?.totalsAll || {};
  // paid on top of salary (engine/standard.py adds them to net pay)
  const chPaidOnTop = chSnapshot ? [
    { label: "Family allowances (FAK)", amount: chTotals.ch_family_allowance_total || chSnapshot.totals?.ch_family_allowance_total || 0 },
    { label: "Absence benefit allowances", amount: chTotals.ch_absence_earnings_total || chSnapshot.totals?.ch_absence_earnings_total || 0 },
  ].filter((r) => Number(r.amount) > 0) : [];

  const earnLabels = earningLabels(payslip.country || payslip.countryCode);
  const earningsRows = isUk ? [
    { label: "Basic pay", amount: payslip.basicPay },
    ...(payslip.allowanceItems || []).map((a) => ({ label: a.label, amount: a.amount })),
    { label: "Fixed allowance", amount: (Number(payslip.hra) || 0) + (Number(payslip.specialAllowance) || 0) },
    { label: "Overtime", amount: payslip.overtime || 0 },
    { label: "Bonus / additional pay", amount: payslip.additionalCompensation || 0 },
  ].filter((r) => Number(r.amount) > 0) : [
    { label: earnLabels.basic, amount: payslip.basicPay },
    { label: earnLabels.hra, amount: payslip.hra },
    ...(payslip.allowanceItems || []).map((a) => ({ label: a.label, amount: a.amount })),
    { label: earnLabels.special, amount: payslip.specialAllowance },
    { label: "Overtime", amount: payslip.overtime || 0 },
    { label: "Additional Compensation", amount: payslip.additionalCompensation || 0 },
    ...chPaidOnTop,
  ].filter((r) => Number(r.amount) > 0);

  // Netherlands: employee-side lines straight from the frozen snapshot; the
  // employer's premiums are shown in their own section below (NL-048).
  const nlSnapshot = (payslip.country || payslip.countryCode) === "NL" ? payslip.nlCalculationSnapshot : null;
  // Belgium (ZP-BE-ENG-001 spec §11): every line from the frozen snapshot —
  // employee lines here, the employer composition and obligations in their own
  // section below; the national number only masked; nothing computed.
  const beSnapshot = (payslip.country || payslip.countryCode) === "BE" ? payslip.beCalculationSnapshot : null;
  const nlEmployerRows = nlSnapshot ? nlEmployerLines(nlSnapshot).map(([label, amount]) => ({ label, amount })) : [];
  // Mexico (ZP-MX-ENG-001): every line from the frozen engine result; the SBC
  // (IMSS contribution base) is shown apart from pay (MX-037); employer cost
  // in its own section. A blocked payslip has no result.
  const mxResult = (payslip.country || payslip.countryCode) === "MX" ? payslip.mxCalculationSnapshot?.result : null;
  const mxEmployeeRows = mxResult ? [
    { label: "ISR withheld (after employment subsidy)", amount: mxResult.isr_withheld },
    { label: "IMSS — employee contributions", amount: mxResult.imss_employee },
    { label: "INFONAVIT credit", amount: mxResult.infonavit_credit },
  ].filter((r) => Number(r.amount) > 0) : [];
  const mxEmployerRows = mxResult ? [
    { label: "IMSS — employer contributions (incl. RCV)", amount: mxResult.imss_employer },
    { label: "INFONAVIT — employer housing", amount: mxResult.infonavit_employer },
    { label: `State payroll tax (ISN ${mxResult.isn?.state || ""})`, amount: mxResult.isn?.amount },
  ].filter((r) => Number(r.amount) > 0) : [];

  const deductionRows = beSnapshot ? beEmployeeLines(beSnapshot) : mxResult ? mxEmployeeRows : chSnapshot ? CH_EMPLOYEE_LINES
    .map(([key, label]) => ({ label, amount: chTotals[key] || 0 }))
    .filter((r) => Number(r.amount) > 0) : nlSnapshot ? nlEmployeeLines(nlSnapshot)
    .map(([label, amount]) => ({ label, amount })) : [
    ...getIncomeTaxLines(payslip).map(([label, amount]) => ({ label, amount })),
    ...(labels.churchTax ? [{ label: labels.churchTax, amount: payslip.churchTax || 0 }] : []),
    // Solidaritätszuschlag (Soli) — real, persisted (PayslipItem.soli),
    // already emitted by the API (_serialize_payslip), but this on-screen
    // payslip never rendered it — same "computed but never surfaced"
    // defect class the churchTax line above already fixed for Germany.
    ...(labels.solidaritySurcharge ? [{ label: labels.solidaritySurcharge, amount: payslip.soli || 0 }] : []),
    { label: labels.pf, amount: payslip.pf },
    { label: labels.esi, amount: payslip.esi },
    { label: labels.professionalTax, amount: payslip.professionalTax },
    { label: labels.socialSecurity, amount: payslip.socialSecurity || 0 },
    { label: labels.medicare, amount: payslip.medicare || 0 },
    { label: labels.niEmployee, amount: payslip.niEmployee || 0 },
    { label: labels.employeePension, amount: payslip.employeePension || 0 },
    { label: "Student Loan Deduction", amount: payslip.studyLoanDeduction || 0 },
    // UK: was reaching the API response (once the schema fix landed) but
    // still had no row here — found 2026-09-09 gap-closure Phase 3.
    { label: "Postgraduate Loan Deduction", amount: payslip.postgradLoanDeduction || 0 },
    // US: State Disability Insurance / other state payroll-program employee
    // deductions (CA SDI, NY/NJ/RI TDI, CT/MA/WA/CO/OR/etc. paid-leave
    // employee share) — computed and persisted but never shown here until
    // the 2026-09-15 Org Admin visibility audit (schema was silently
    // stripping them from the API response before this fix too).
    // Australia: child support / garnishee orders are part of total deductions.
    ...((payslip.country || payslip.countryCode) === "AU"
      ? [{ label: "Child Support / Garnishee Orders", amount: payslip.auStatutoryDeductionsTotal || 0 }] : []),
    { label: "State Disability Insurance", amount: payslip.stateDisabilityInsurance || 0 },
    { label: "State Payroll Programs (e.g. Paid Leave/TDI)", amount: payslip.stateProgramDeductions || 0 },
  ].filter((r) => Number(r.amount) > 0);
  const chPaidOnTopTotal = chPaidOnTop.reduce((s, r) => s + (Number(r.amount) || 0), 0);

  // Employer-side contributions (PF/ESI/Social Security/Medicare/Pension/NI)
  // are deliberately NOT shown here — this is the employee's own payslip,
  // and none of these are amounts deducted from the employee's pay. They
  // remain visible to admins on the Run Detail / Payroll Register views.
  const allDeductionRows = deductionRows;

  const computedEarnings = earningsRows.reduce((s, r) => s + (Number(r.amount) || 0), 0);
  const computedDeductions = allDeductionRows.reduce((s, r) => s + (Number(r.amount) || 0), 0);
  const totalEarnings = ((Number(payslip.totalEarnings) || 0) + (Number(payslip.totalEarnings) ? chPaidOnTopTotal : 0))
    || computedEarnings;
  const totalDeductions = (Number(payslip.totalDeductions) || 0) || computedDeductions;
  const netPay = payslip.netPay != null ? Number(payslip.netPay) : totalEarnings - totalDeductions;
  const netInWords = amountToWords(netPay, (payslip.country || "IN").toUpperCase() === "IN");

  const employeeFields = isUk ? [
    ["Employee", payslip.employee],
    ["Employee ID", payslip.employeeCode || payslip.employeeId],
    ["NI number", identity.value || ukDetails?.nino || null],
    ["NI category", ukDetails?.niCategory || null],
    ["Tax code", ukDetails?.taxCode || null],
    ["Tax basis", ukDetails?.taxBasis || null],
    ["Department", payslip.department],
    ["Pay date", ukDetails ? ukDate(ukDetails.payDate) : payslip.payDate],
    ["Bank account", payslip.bankAccount],
    ["Sort code", ukDetails?.sortCode || null],
  ].filter(([, val]) => val !== null) : [
    ["Employee", payslip.employee],
    ["Employee ID", payslip.employeeCode || payslip.employeeId],
    ["Payslip No.", payslip.payslipNumber || null],
    ["Department", payslip.department],
    ["Pay Date", payslip.payDate],
    ["Bank Name", payslip.bankName || null],
    ["Bank Account", payslip.bankAccount],
    // Jurisdiction-correct routing code (IFSC / Sort Code / ABA / Transit /
    // IBAN / BSB) from the payslip snapshot — falls back to the legacy ifsc
    // field for payslips generated before the `routing` block existed.
    [bankBtfLabel(payslip.country),
      payslip.routing?.length
        ? combineRoutingValue(payslip.country, (key) => payslip.routing.find((r) => r.key === key)?.value)
        : payslip.ifsc || null],
    [identity.label, identity.value],
    ["Payable Days", payslip.payableDays != null && payslip.totalWorkingDays != null
      ? `${payslip.payableDays} / ${payslip.totalWorkingDays}` : null],
  ].filter(([, val]) => (String(payslip.country || payslip.countryCode || "IN").toUpperCase() === "IN"
    ? val !== null
    // QA BUG-004: another country's payslip never shows an empty field.
    : val !== null && val !== undefined && String(val).trim() !== "" && val !== "—"));

  const half = Math.ceil(employeeFields.length / 2);
  const leftFields = employeeFields.slice(0, half);
  const rightFields = employeeFields.slice(half);

  // A blocked payslip (PayslipStatus.FAILED — e.g. Germany's
  // GERMANY_PAP_NOT_AVAILABLE/GERMANY_STATUTORY_PROFILE_MISSING/etc.)
  // persists ZERO monetary figures. Without this check, this on-screen
  // view rendered an all-zero payslip indistinguishable from a
  // legitimate zero-pay slip — the backend's own PDF renderer already
  // shows an explicit "STATUS: BLOCKED" document for exactly this case
  // (see generate_payslip_pdf_bytes/_render_blocked_payslip_pdf_bytes);
  // this on-screen stub previously had no equivalent.
  const isBlocked = payslip.status === "Failed";

  // Phase 8BU: a PARTIAL payslip (Part 21 — "remove unnecessary internal
  // blocking") DOES carry real figures for whichever components resolved
  // (gross/RV/ALV/GKV/PV) — unlike a Failed one, earnings/deductions ARE
  // shown — but wage tax/Soli/church tax (whichever are named in
  // germanyUnavailableComponents) are forced to 0 server-side and net pay
  // is ALWAYS forced to 0 too (engine/standard.py never presents a
  // plausible net pay built on an unavailable wage tax). Net pay must
  // therefore read "UNAVAILABLE" here, never a numeric €0.00.
  const isPartial = payslip.status === "Partial";
  const unavailableComponents = payslip.germanyUnavailableComponents || [];
  const unavailableLabels = {
    wage_tax: "Lohnsteuer (wage tax)",
    soli: "Solidaritätszuschlag (Soli)",
    church_tax: "Kirchensteuer (church tax)",
  };

  return createPortal(
    <>
      <style>{printStyles}</style>
      <div className="ps-backdrop fixed inset-0 z-[9998] bg-background/40 backdrop-blur-sm" onClick={onClose} />
      <div className="ps-outer fixed inset-0 z-[9999] flex items-center justify-center p-4">
        <div className="ps-inner relative bg-surface rounded-[18px] shadow-[0_24px_48px_rgba(0,0,0,0.15)] w-full max-w-4xl max-h-[90vh] overflow-auto">
          {/* HEADER */}
          <div className="bg-brand-navy-deep px-8 py-5 text-white flex items-center justify-between rounded-t-[18px]">
            <div>
              <p className="text-2xl font-extrabold tracking-tight">{companyName}</p>
              <p className="text-[13px] opacity-80 mt-1">{companyAddress}</p>
              {isUk && (
                <p className="text-[12px] opacity-80 mt-1">
                  Employer PAYE ref: {ukDetails?.payeReference || "\u2014"} · Accounts Office ref: {ukDetails?.accountsOfficeReference || "\u2014"}
                </p>
              )}
            </div>
            <div className="flex items-center gap-2">
              {templateDoc && (
                <div className="ps-no-print flex items-center rounded-[10px] bg-white/10 p-0.5">
                  <button type="button" onClick={() => setViewMode("template")}
                    title={`Template: ${templateDoc.metadata?.templateName || ""} v${templateDoc.metadata?.versionNumber || ""}`}
                    className={`flex items-center gap-1 rounded-[8px] px-2.5 py-1 text-xs font-semibold transition-all duration-200 ${
                      viewMode === "template" ? "bg-white text-brand-navy-deep" : "text-white/80 hover:text-white"}`}>
                    <LayoutTemplate size={13} /> Template
                  </button>
                  <button type="button" onClick={() => setViewMode("standard")}
                    className={`flex items-center gap-1 rounded-[8px] px-2.5 py-1 text-xs font-semibold transition-all duration-200 ${
                      viewMode === "standard" ? "bg-white text-brand-navy-deep" : "text-white/80 hover:text-white"}`}>
                    <Table size={13} /> Standard
                  </button>
                </div>
              )}
              {chSnapshot?.trace && (
                <button type="button" onClick={() => setTraceOpen(true)}
                  className="ps-no-print flex items-center gap-1.5 rounded-[10px] bg-white/15 px-2.5 py-1.5 text-xs font-semibold hover:bg-white/25 transition-all duration-200">
                  <ListTree size={14} /> Statutory trace
                </button>
              )}
              <button onClick={onClose} aria-label="Close" className="ps-close-btn rounded-[10px] p-1.5 bg-white/15 hover:bg-white/25 transition-all duration-200">
                <X size={16} />
              </button>
            </div>
          </div>

          {/* MAIN CONTENT */}
          {showTemplate ? (
            <div className="ps-main bg-white">
              {/* Empty sandbox: no scripts, no same-origin access, no navigation.
                  The document also carries its own script-blocking CSP. */}
              <iframe
                srcDoc={templateDoc.renderedHtml}
                title="Payslip"
                sandbox=""
                referrerPolicy="no-referrer"
                className="w-full h-[1000px] border-0 bg-white"
              />
            </div>
          ) : (
          <div className="ps-main px-7 py-6">
            {payslip.jpCalculationSnapshot?.trace?.testPack && (
              <div role="alert" data-testid="jp-test-banner" className="mb-4 rounded-lg bg-red-700 px-3 py-2 text-center text-[12px] font-bold uppercase tracking-wide text-white">
                {payslip.jpCalculationSnapshot.trace.testBanner || "TEST DATA – synthetic Japan values, not statutory"}
              </div>
            )}
            {/* PAYSLIP TITLE */}
            <div className="text-center mb-6">
              <p className="text-lg font-extrabold text-foreground tracking-wide">PAYSLIP</p>
              <p className="text-[13px] font-semibold text-foreground-muted mt-1">
                {isUk && ukDetails
                  ? `Pay period: ${ukDate(ukDetails.periodStart)} – ${ukDate(ukDetails.periodEnd)} · Tax year ${ukDetails.taxYear}, Month ${ukDetails.taxMonth}`
                  : `Salary Month : ${payslip.period}`}
              </p>
            </div>

            {/* EMPLOYEE DETAILS */}
            <p className="text-[14px] font-bold text-foreground mb-3">Employee Details</p>
            <div className="border border-border rounded-[8px] overflow-hidden mb-6">
              {[leftFields, rightFields].map((side, si) => (
                <div key={si} className={si === 0 ? "border-b border-border" : ""}>
                  {side.map(([label, val], i) => (
                    <div key={label} className={`flex border-b border-border last:border-b-0 ${i % 2 === 0 ? 'bg-surface-muted' : 'bg-surface'}`}>
                      <span className="w-1/4 px-4 py-3 text-[12px] font-bold text-foreground-muted uppercase tracking-wider border-r border-border">{label}</span>
                      <span className="w-3/4 px-4 py-3 text-[13px] font-medium text-foreground">{val || "\u2014"}</span>
                    </div>
                  ))}
                </div>
              ))}
            </div>

            {/* BLOCKED STATE — mirrors the backend's dedicated blocked-payslip PDF */}
            {isBlocked && (
              <div className="rounded-[8px] bg-error/10 border border-error/40 px-4 py-3 mb-6">
                <p className="text-[13px] font-bold text-error">STATUS: BLOCKED — NO PAYSLIP ISSUED</p>
                <p className="text-[12px] text-foreground-muted mt-1">
                  This payroll could NOT be calculated for {payslip.employee || "this employee"}.
                  {payslip.blockedReasonCode ? ` Reason code: ${payslip.blockedReasonCode}.` : ""}
                </p>
                {payslip.blockedReasonMessage ? (
                  <p className="text-[12px] text-foreground-muted mt-1">{payslip.blockedReasonMessage}</p>
                ) : null}
                <p className="text-[11px] text-foreground-disabled mt-2">
                  No monetary figures below are real — every amount is zero because none was ever calculated.
                </p>
              </div>
            )}

            {/* PARTIAL STATE — real figures shown below, but net pay and
                the named unavailable component(s) are never a fabricated
                zero */}
            {isPartial && (
              <div className="rounded-[8px] bg-amber-50 dark:bg-amber-900/20 border border-amber-300 dark:border-amber-700/50 px-4 py-3 mb-6">
                <p className="text-[13px] font-bold text-amber-700 dark:text-amber-400">STATUS: PARTIALLY CALCULATED</p>
                <p className="text-[12px] text-foreground-muted mt-1">
                  The figures below that ARE shown are real, calculated amounts. {" "}
                  {unavailableComponents.length > 0
                    ? `${unavailableComponents.map((c) => unavailableLabels[c] || c).join(", ")} could NOT be calculated.`
                    : "One or more tax components could NOT be calculated."}
                </p>
                <p className="text-[11px] text-foreground-disabled mt-2">
                  Net Pay is shown as UNAVAILABLE, not zero — it is never computed as if the unavailable amount were €0.00.
                </p>
              </div>
            )}

            {/* PRORATION WARNING */}
            {!isBlocked && payslip.payableDays != null && payslip.totalWorkingDays != null &&
              payslip.payableDays < payslip.totalWorkingDays && (
              <div className="rounded-[8px] bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800/40 px-4 py-2.5 flex items-start gap-2 mb-6">
                <span className="text-amber-500 text-[13px] mt-0.5">⚠</span>
                <p className="text-[12px] text-amber-700 dark:text-amber-400">
                  Prorated for <strong>{payslip.payableDays} of {payslip.totalWorkingDays}</strong> payable working days
                  this period ({Math.round((payslip.payableDays / payslip.totalWorkingDays) * 100)}% of full pay) —
                  {isUk ? "basic pay and fixed allowance" : "basic, HRA, and special allowance"} below are already scaled down for recorded absence/unpaid leave.
                </p>
              </div>
            )}

            {/* EARNINGS & DEDUCTIONS \u2014 hidden for a blocked payslip: every
                figure would be a real, persisted zero, but showing a full
                zeroed-out breakdown next to the BLOCKED banner above reads
                as "calculated to zero" rather than "never calculated". */}
            {!isBlocked && (
            <div className="ps-body grid grid-cols-2 gap-6 mb-5">
              {/* EARNINGS TABLE */}
              <div>
                <p className="text-[14px] font-bold text-foreground mb-3">Earnings</p>
                <div className="border border-border rounded-[8px] overflow-hidden">
                  <div className="bg-brand-navy-deep px-4 py-3 text-white text-[12px] font-bold uppercase tracking-wider flex justify-between">
                    <span>Component</span>
                    <span>Amount</span>
                  </div>
                  {earningsRows.map((r, i) => (
                    <div key={r.label} className={`flex justify-between px-4 py-3 border-b border-border last:border-b-0 text-[13px] ${i % 2 === 1 ? 'bg-surface-muted' : 'bg-surface'}`}>
                      <span className="text-foreground-muted">{r.label}</span>
                      <span className="font-semibold text-foreground">{fmt(r.amount)}</span>
                    </div>
                  ))}
                  <div className="flex justify-between px-4 py-3 bg-brand-navy-deep text-white text-[13px] font-bold">
                    <span>Total Earnings</span>
                    <span>{fmt(totalEarnings)}</span>
                  </div>
                </div>
              </div>

              {/* DEDUCTIONS TABLE */}
              <div>
                <p className="text-[14px] font-bold text-foreground mb-3">Deductions</p>
                <div className="border border-border rounded-[8px] overflow-hidden">
                  <div className="bg-brand-navy-deep px-4 py-3 text-white text-[12px] font-bold uppercase tracking-wider flex justify-between">
                    <span>Component</span>
                    <span>Amount</span>
                  </div>
                  {allDeductionRows.map((r, i) => (
                    <div key={r.label} className={`flex justify-between px-4 py-3 border-b border-border last:border-b-0 text-[13px] ${i % 2 === 1 ? 'bg-surface-muted' : 'bg-surface'}`}>
                      <span className="text-foreground-muted">{r.label}</span>
                      <span className="font-semibold text-foreground">{fmt(r.amount)}</span>
                    </div>
                  ))}
                  <div className="flex justify-between px-4 py-3 bg-brand-navy-deep text-white text-[13px] font-bold">
                    <span>Total Deductions</span>
                    <span>{fmt(totalDeductions)}</span>
                  </div>
                </div>
              </div>
            </div>
            )}

            {/* SALARY SUMMARY */}
            {!isBlocked && (
            <div className="flex justify-end mb-5">
              <div className="w-[50%] border border-border rounded-[8px] overflow-hidden">
                <div className="flex justify-between px-4 py-3 border-b border-border text-[13px] bg-surface">
                  <span className="font-bold text-foreground-muted">Gross Salary</span>
                  <span className="font-semibold text-foreground">{fmt(totalEarnings)}</span>
                </div>
                <div className="flex justify-between px-4 py-3 border-b border-border text-[13px] bg-surface-muted">
                  <span className="font-bold text-foreground-muted">Total Deductions</span>
                  <span className="font-semibold text-foreground">{fmt(totalDeductions)}</span>
                </div>
                <div className="flex justify-between px-4 py-3.5 bg-success-light dark:bg-primary/10 text-[14px] font-bold text-success border-t-2 border-success">
                  <span>NET PAY</span>
                  <span>{fmt(netPay)}</span>
                </div>
              </div>
            </div>
            )}

            {/* HONG KONG: no Salaries Tax withholding; an IR56G hold is a
                legal hold on payment, shown apart from deductions. */}
            {!isBlocked && labels.noPayrollIncomeTax && String(payslip.country || "").toUpperCase() === "AE" && (
            <div className="mb-5 rounded-[8px] border border-border bg-surface p-4 text-[12px] text-foreground-secondary">
              <p>No personal income tax is withheld from this pay in the UAE.</p>
            </div>
            )}

            {!isBlocked && labels.noPayrollIncomeTax && String(payslip.country || "").toUpperCase() === "HK" && (
            <div className="mb-5 space-y-2 rounded-[8px] border border-border bg-surface p-4 text-[12px] text-foreground-secondary">
              <p>
                No Salaries Tax is withheld from this pay. Hong Kong Salaries Tax is assessed by the Inland Revenue
                Department on the employee; the employer reports remuneration to the IRD.
              </p>
              {payslip.hkTaxClearanceHold && (
                <p role="status" className="font-semibold text-warning">
                  IR56G tax-clearance hold ({payslip.hkTaxClearanceHold.status}): {fmt(payslip.hkTaxClearanceHold.amount)} of
                  this net pay is held pending the IRD letter of release. It is not a deduction and remains owed to you.
                </p>
              )}
            </div>
            )}

            {/* NETHERLANDS EMPLOYER COST (NL-048) — paid by the employer, never deducted */}
            {!isBlocked && nlEmployerRows.length > 0 && (
            <div className="mb-5 rounded-[8px] border border-border p-4">
              <p className="mb-2 text-[12px] font-bold uppercase tracking-wider text-foreground-muted">
                Employer cost — paid by your employer on top of your salary, not deducted from your pay
              </p>
              <dl className="space-y-1 text-[13px]">
                {nlEmployerRows.map((r) => (
                  <div key={r.label} className="flex justify-between gap-3">
                    <dt className="text-foreground-muted">{r.label}</dt><dd className="text-foreground">{fmt(r.amount)}</dd>
                  </div>
                ))}
                <div className="flex justify-between gap-3 border-t border-border pt-1 font-semibold">
                  <dt className="text-foreground">Total employer cost</dt>
                  <dd className="text-foreground">{fmt(nlSnapshot.totals?.employerCost)}</dd>
                </div>
              </dl>
            </div>
            )}

            {!isBlocked && beSnapshot && !beSnapshot.correctionOf && (
            <div className="mb-5 rounded-[8px] border border-border p-4" data-testid="be-payslip-section">
              {beSnapshot.demo && <p className="mb-2 rounded-md border-2 border-error bg-error/10 px-2 py-1 text-center text-[13px] font-bold uppercase tracking-wider text-error" data-testid="be-demo-watermark">DEMO — NOT FOR PAYROLL</p>}
              <p className="mb-2 text-[12px] font-bold uppercase tracking-wider text-foreground-muted">
                Belgium — employer contributions and obligations (not deducted from your pay)
              </p>
              <p className="mb-2 text-[12px] text-foreground-muted" data-testid="be-payslip-identity">
                National number {beSnapshot.identifierMasked || "not on file"} · Joint Committee{" "}
                {beSnapshot.sector?.jointCommittee || "—"} · function {beSnapshot.sector?.functionClass || "—"} ·
                document {beSnapshot.documentVersion || "—"}
              </p>
              <dl className="space-y-1 text-[13px]">
                {[...beEmployerLines(beSnapshot), ...beObligationLines(beSnapshot)].map((r) => (
                  <div key={r.key} className="flex justify-between gap-3">
                    <dt className="text-foreground-muted">{r.label}</dt><dd className="text-foreground">{fmt(r.amount)}</dd>
                  </div>
                ))}
              </dl>
            </div>
            )}

            {!isBlocked && mxResult && (
            <div className="mb-5 rounded-[8px] border border-border p-4" data-testid="mx-payslip-section">
              <p className="mb-2 text-[12px] font-bold uppercase tracking-wider text-foreground-muted">
                Mexico — employer cost and contribution base (not deducted from your pay)
              </p>
              <dl className="space-y-1 text-[13px]">
                {mxEmployerRows.map((r) => (
                  <div key={r.label} className="flex justify-between gap-3">
                    <dt className="text-foreground-muted">{r.label}</dt><dd className="text-foreground">{fmt(r.amount)}</dd>
                  </div>
                ))}
                <div className="flex justify-between gap-3 border-t border-border pt-1 font-semibold">
                  <dt className="text-foreground">Total employer cost</dt>
                  <dd className="text-foreground">{fmt(mxResult.employer_total)}</dd>
                </div>
                {(mxResult.sbc?.segments || []).map((seg) => (
                  <div key={seg.start} className="flex justify-between gap-3 text-[12px]">
                    <dt className="text-foreground-muted">SBC (IMSS daily contribution base) from {seg.start}</dt>
                    <dd className="text-foreground">{fmt(seg.sbc)}</dd>
                  </div>
                ))}
              </dl>
            </div>
            )}

            {/* UK: tax-year-to-date totals and the employer's contributions */}
            {!isBlocked && isUk && ukDetails && (
            <div className="mb-5 grid grid-cols-2 gap-6" data-testid="uk-payslip-ytd">
              <div className="rounded-[8px] border border-border p-4">
                <p className="mb-2 text-[12px] font-bold uppercase tracking-wider text-foreground-muted">Year to date ({ukDetails.taxYear})</p>
                <dl className="space-y-1 text-[13px]">
                  {[
                    ["Gross pay", ukDetails.ytd.gross],
                    ["Income tax (PAYE)", ukDetails.ytd.tax],
                    ["National Insurance", ukDetails.ytd.ni],
                    ["Workplace pension", ukDetails.ytd.pension],
                    ...(ukDetails.ytd.studentLoan ? [["Student loan", ukDetails.ytd.studentLoan]] : []),
                    ...(ukDetails.ytd.postgradLoan ? [["Postgraduate loan", ukDetails.ytd.postgradLoan]] : []),
                  ].map(([label, amount]) => (
                    <div key={label} className="flex justify-between gap-3">
                      <dt className="text-foreground-muted">{label}</dt><dd className="text-foreground">{fmt(amount)}</dd>
                    </div>
                  ))}
                  <div className="flex justify-between gap-3 border-t border-border pt-1 font-semibold">
                    <dt className="text-foreground">Net pay</dt><dd className="text-foreground">{fmt(ukDetails.ytd.net)}</dd>
                  </div>
                </dl>
              </div>
              <div className="rounded-[8px] border border-border p-4">
                <p className="mb-2 text-[12px] font-bold uppercase tracking-wider text-foreground-muted">
                  Employer contributions — not deducted from your pay
                </p>
                <dl className="space-y-1 text-[13px]">
                  {[
                    ["Employer National Insurance", payslip.employerNi],
                    ["Employer pension", payslip.employerPension],
                    ["Employer NI to date", ukDetails.ytd.employerNi],
                    ["Employer pension to date", ukDetails.ytd.employerPension],
                  ].map(([label, amount]) => (
                    <div key={label} className="flex justify-between gap-3">
                      <dt className="text-foreground-muted">{label}</dt><dd className="text-foreground">{fmt(amount)}</dd>
                    </div>
                  ))}
                </dl>
                {payslip.autoEnrolmentStatus && (
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Pension auto-enrolment: {String(payslip.autoEnrolmentStatus).replace(/_/g, " ").toLowerCase()}
                  </p>
                )}
              </div>
            </div>
            )}

            {/* COMPONENTS NOT CALCULATED (component-level skip-and-continue, 2026-12-06) */}
            {!isBlocked && (payslip.calculationWarnings?.skipped?.length > 0 || payslip.calculationWarnings?.warnings?.length > 0) && (
            <div className="mb-5 rounded-[8px] border border-warning/30 bg-warning/10 px-4 py-3" data-testid="payslip-calculation-warnings">
              <p className="text-[13px] font-bold text-warning mb-1">Components not calculated</p>
              <ul className="list-disc pl-5 text-[12px] text-warning">
                {(payslip.calculationWarnings.skipped || []).map((s, i) => (
                  <li key={`s${i}`}>{s.component}: {s.kind === "EMPLOYER_ONLY" ? "employer cost not calculated" : "not calculated"} ({s.reason})</li>
                ))}
                {(payslip.calculationWarnings.skipped || []).length === 0 && (payslip.calculationWarnings.warnings || []).map((w, i) => (
                  <li key={`w${i}`}>{w}</li>
                ))}
              </ul>
            </div>
            )}

            {/* NET SALARY IN WORDS */}
            {!isBlocked && !isUk && (
            <div className="mb-5">
              <p className="text-[13px] font-bold text-foreground mb-2">Net Salary in Words</p>
              <p className="text-[13px] text-foreground-muted">
                {netInWordsLine(payslip.country || payslip.countryCode, netInWords, netPay, getCurrencyForJurisdiction(payslip.country || payslip.countryCode)?.code)}
              </p>
            </div>
            )}

            {/* PAYMENT DETAILS */}
            {!isBlocked && (
            <div className="border border-border rounded-[8px] overflow-hidden mb-6">
              <div className="grid grid-cols-2 border-b border-border">
                <div className="px-4 py-3 text-[12px] font-bold text-foreground-muted uppercase tracking-wider border-r border-border">Payment Mode</div>
                <div className="px-4 py-3 text-[12px] font-bold text-foreground-muted uppercase tracking-wider">{isUk ? "Pay Date" : "Salary Credit Date"}</div>
              </div>
              <div className="grid grid-cols-2">
                <div className="px-4 py-3 text-[13px] font-medium text-foreground border-r border-border">{payslipPaymentModeText(payslip.country || payslip.countryCode)}</div>
                <div className="px-4 py-3 text-[13px] font-medium text-foreground">{isUk && ukDetails ? ukDate(ukDetails.payDate) : payslip.payDate || "\u2014"}</div>
              </div>
            </div>
            )}

            {/* FOOTER */}
            <div className="ps-footer border-t border-border pt-4 text-center">
              <p className="text-[11px] text-foreground-muted">This is a computer-generated payslip and does not require a signature.</p>
            </div>
          </div>
          )}
        </div>
      </div>
      <StatutoryTraceDrawer open={traceOpen} onClose={() => setTraceOpen(false)} snapshot={chSnapshot}
        title={`Statutory trace — ${payslip.employee || ""}`} subtitle="Switzerland · as frozen on this payslip"
        currency="CHF" layerClass="z-[10000]" />
    </>,
    document.body
  );
}