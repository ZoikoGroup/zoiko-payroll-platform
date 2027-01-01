// United Kingdom payslip on screen (ZP-UK-PSL-001 wireframe, 2027-01-01): the same zones, order, labels and figures as the
// UK PDF (backend uk_payslip_pdf.py) — masthead (the organisation's logo, or an initials badge and the name; DRAFT until the
// run is approved), legal employer and employee cards, pay / tax strips, 01 earnings | 02 deductions, net pay band and
// equation, 03 cumulative | 04 employer paid, conditional fields, issuance footer with the Powered-by logo.
// Nothing is calculated; when the stored lines do not add up to the stored totals a warning says so (never adjusted).
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, X } from "lucide-react";
import { formatMoneyForCountry } from "../../../utils/currency";
import { getPayslipById } from "../../../service/payrollService";
import { payslipPaymentModeText } from "../Payroll_Employees/bankFieldsFor";
import { useOptionalOrganization } from "../../../context/OrganizationContext";
import {
  LINES_FIX, conditionalFields, deductionRows, earningRows, isApproved, maskNino, reconcile, regime, taxYearLabel,
} from "./ukPayslip";
import { payPeriodText } from "./indiaPayslip";
import { maskedAccount, organisationLogo } from "./payslipBranding";
import { OrgIdentity, PoweredBy } from "./PayslipIdentity";

const NAVY = "#082E4A";
const BLUE = "#0679B8";
const CYAN = "#0BB5DD";
const DASH = "\u2014";

const printStyles = `
@media print {
  body * { visibility: hidden !important; }
  .ukps-paper, .ukps-paper * { visibility: visible !important; }
  .ukps-paper { position: absolute !important; left: 0; top: 0; width: 210mm !important; max-height: none !important; overflow: visible !important;
    box-shadow: none !important; border-radius: 0 !important; }
  .ukps-no-print { display: none !important; }
}`;

const fmtDate = (value) => {
  if (!value) return DASH;
  const d = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
};

function Fact({ label, value }) {
  return (
    <div className="rounded-[8px] border border-[#CFE3EE] bg-[#E9F7FD] px-3 py-2">
      <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>{label}</p>
      <p className="text-[13px] font-bold" style={{ color: NAVY }}>{value || DASH}</p>
    </div>
  );
}

function Panel({ title, rows, fmt, totalLabel, total, note }) {
  return (
    <div className="min-w-0 flex-1 border border-[#CFE3EE]">
      <p className="px-3 py-2 text-[12px] font-bold uppercase tracking-wide text-white" style={{ backgroundColor: NAVY }}>{title}</p>
      <table className="w-full text-[13px]">
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.label}-${i}`} className="border-b border-[#CFE3EE]">
              <td className="px-3 py-1.5 text-slate-800">{r.label}</td>
              <td className="px-3 py-1.5 text-right tabular-nums text-slate-800">{typeof r.amount === "number" ? fmt(r.amount) : r.amount}</td>
            </tr>
          ))}
          {totalLabel && (
            <tr className="font-bold text-white" style={{ backgroundColor: BLUE }}>
              <td className="px-3 py-2 uppercase">{totalLabel}</td>
              <td className="px-3 py-2 text-right tabular-nums">{fmt(total)}</td>
            </tr>
          )}
        </tbody>
      </table>
      {note && <p className="px-3 py-1.5 text-[11px] text-[#5B6B7F]">{note}</p>}
    </div>
  );
}

export default function UKPayslipView({ payslip, onClose, company = null }) {
  const org = useOptionalOrganization()?.organization || null;
  // Tax code, NI category, tax period, PAYE reference and year to date come from the single-payslip API (ukPayslip).
  const [uk, setUk] = useState(null);
  useEffect(() => {
    let cancelled = false;
    getPayslipById(payslip.id)
      .then((d) => { if (!cancelled) setUk(d?.ukPayslip || null); })
      .catch(() => { if (!cancelled) setUk(null); });
    return () => { cancelled = true; };
  }, [payslip.id]);
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);

  const fmt = (n) => formatMoneyForCountry(Number(n) || 0, "GBP", "UK");
  const companyName = company?.name?.trim() || org?.name || "Employer";
  const companyAddress = company?.address?.trim() || "Registered address to be confirmed";
  const logo = organisationLogo(org);
  const { earnings, deductions, problems } = reconcile(earningRows(payslip), deductionRows(payslip), payslip, fmt);
  const gross = Number(payslip.salary ?? payslip.totalEarnings) || 0;
  const totalDeductions = Number(payslip.totalDeductions) || 0;
  const net = Number(payslip.netPay) || 0;
  const ytd = uk?.ytd || {};
  const periodStart = uk?.periodStart || payslip.periodStart;
  const periodEnd = uk?.periodEnd || payslip.periodEnd;
  const conditional = conditionalFields(payslip, uk);
  const account = maskedAccount(payslip.bankAccount) || "Not provided";

  const payFacts = [
    ["Pay period", periodStart && periodEnd ? payPeriodText(periodStart, periodEnd) : payslip.period],
    ["Pay date", fmtDate(uk?.payDate || payslip.payDate)],
    ["Tax period", uk?.taxMonth ? `MONTH ${String(uk.taxMonth).padStart(2, "0")}` : DASH],
  ];
  const taxFacts = [["Tax code", uk?.taxCode], ["NI category", uk?.niCategory], ["Regime", uk ? regime(uk.taxCode) : DASH], ["Pension", DASH]];
  const cumulative = [
    { label: "Gross pay YTD", amount: Number(ytd.gross) || 0 }, { label: "PAYE YTD", amount: Number(ytd.tax) || 0 },
    { label: "Employee NI YTD", amount: Number(ytd.ni) || 0 }, { label: "Pension (employee) YTD", amount: Number(ytd.pension) || 0 },
    { label: "Taxable pay YTD", amount: DASH }, { label: "Tax basis", amount: uk?.taxBasis || DASH },
  ];
  const employerPaid = [
    { label: "Employer pension", amount: Number(payslip.employerPension) || 0 },
    { label: "Employer Class 1 NI", amount: Number(payslip.employerNi) || 0 },
    { label: "Employer pension YTD", amount: Number(ytd.employerPension) || 0 },
    { label: `BACS to account ${account}`, amount: net },
  ];

  return createPortal(
    <>
      <style>{printStyles}</style>
      <div className="ukps-no-print fixed inset-0 z-[9998] bg-background/40 backdrop-blur-sm" onClick={onClose} />
      <div className="fixed inset-0 z-[9999] flex items-center justify-center p-2 sm:p-4">
        <div role="dialog" aria-label="UK payslip"
          className="ukps-paper relative max-h-[92vh] w-full max-w-4xl overflow-auto rounded-[14px] bg-white text-slate-900 shadow-[0_24px_48px_rgba(0,0,0,0.18)]">
          <button onClick={onClose} aria-label="Close"
            className="ukps-no-print absolute right-3 top-3 rounded-[10px] bg-slate-100 p-1.5 text-slate-600 hover:bg-slate-200">
            <X size={16} />
          </button>
          <div className="px-5 py-6 sm:px-8">
            {/* A. masthead */}
            <header className="flex flex-col gap-3 border-b-[3px] pb-3 sm:flex-row sm:items-center sm:justify-between" style={{ borderColor: CYAN }}>
              <div className="flex min-w-0 items-center gap-3 sm:w-1/2">
                <OrgIdentity companyName={companyName} logo={logo} color={NAVY} />
              </div>
              <div className="sm:pr-8 sm:text-right">
                <p className="text-2xl font-extrabold tracking-tight sm:text-3xl" style={{ color: NAVY }}>MONTHLY PAYSLIP</p>
                <p className="text-[12px] font-bold tracking-wide" style={{ color: BLUE }}>UK / TAX YEAR {taxYearLabel(uk?.taxYear)}</p>
                {!isApproved(payslip.runStatus) && (
                  <span className="mt-1 inline-block rounded-full px-4 py-0.5 text-[11px] font-bold text-white" style={{ backgroundColor: BLUE }}>DRAFT</span>
                )}
              </div>
            </header>

            {/* B. legal employer | employee */}
            <section className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-[8px] border border-[#CFE3EE] px-3 py-2">
                <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>Legal employer</p>
                <p className="text-[15px] font-bold" style={{ color: NAVY }}>{companyName}</p>
                <p className="text-[12px] text-[#5B6B7F]">{companyAddress}</p>
                <p className="text-[12px] font-bold" style={{ color: NAVY }}>PAYE ref: {uk?.payeReference || DASH}</p>
              </div>
              <div className="rounded-[8px] border border-[#CFE3EE] px-3 py-2">
                <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>Employee</p>
                <p className="text-[15px] font-bold" style={{ color: NAVY }}>{payslip.employee}</p>
                <p className="text-[12px] text-[#5B6B7F]">Employee: {payslip.employeeCode || payslip.employeeId || DASH} · NI: {maskNino(uk?.nino)}</p>
                <p className="text-[12px] font-bold" style={{ color: NAVY }}>Department: {payslip.department || DASH}</p>
              </div>
            </section>

            {/* C + D. pay and tax strips */}
            <section className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              {payFacts.map(([label, value]) => <Fact key={label} label={label} value={value} />)}
            </section>
            <section className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {taxFacts.map(([label, value]) => <Fact key={label} label={label} value={value} />)}
            </section>

            {problems.length > 0 && (
              <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-[13px] text-red-800">
                <AlertTriangle size={16} className="mt-0.5 shrink-0" />
                <div>
                  <p className="font-semibold">This payslip can&apos;t be issued yet.</p>
                  {problems.map((p) => <p key={p} className="mt-1">{p}</p>)}
                  <p className="mt-1"><span className="font-semibold">How to fix: </span>{LINES_FIX}</p>
                </div>
              </div>
            )}

            {/* E. 01 earnings | 02 deductions */}
            <section className="mt-4 flex flex-col gap-4 md:flex-row">
              <Panel title="01  Earnings" rows={earnings} fmt={fmt} totalLabel="Gross pay" total={gross} />
              <Panel title="02  Deductions" rows={deductions} fmt={fmt} totalLabel="Total deductions" total={totalDeductions} />
            </section>

            {/* F. net pay band + equation */}
            <section className="mt-4 grid grid-cols-1 items-center gap-2 rounded-[8px] px-5 py-4 text-white sm:grid-cols-3" style={{ backgroundColor: NAVY }}>
              <div>
                <p className="text-2xl font-extrabold">NET PAY</p>
                <p className="text-[11px] font-bold text-[#BFE6F5]">THIS PERIOD</p>
              </div>
              <p className="text-3xl font-extrabold tabular-nums sm:text-center" aria-label={`Net pay ${fmt(net)}`}>{fmt(net)}</p>
              <div className="sm:text-right">
                <p className="text-[10px] font-bold text-[#BFE6F5]">TAX YEAR TO DATE NET</p>
                <p className="text-lg font-bold tabular-nums">{fmt(ytd.net)}</p>
              </div>
            </section>
            <section className="mt-2 grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center rounded-[8px] border border-[#CFE3EE] bg-[#E9F7FD] px-3 py-2 text-center">
              {[["Gross pay", gross], "\u2212", ["Deductions", totalDeductions], "=", ["Net pay", net]].map((cell, i) => (typeof cell === "string"
                ? <span key={`op-${i}`} className="px-3 text-xl font-bold" style={{ color: BLUE }}>{cell}</span>
                : (
                  <div key={cell[0]}>
                    <p className="text-[10px] font-bold uppercase" style={{ color: BLUE }}>{cell[0]}</p>
                    <p className="text-[14px] font-bold tabular-nums" style={{ color: NAVY }}>{fmt(cell[1])}</p>
                  </div>
                )))}
            </section>

            {/* G. 03 cumulative | 04 employer paid */}
            <section className="mt-4 flex flex-col gap-4 md:flex-row">
              <Panel title="03  Cumulative / tax basis" rows={cumulative} fmt={fmt} />
              <Panel title="04  Employer paid / payment" rows={employerPaid} fmt={fmt}
                note={`Employer contributions are not deducted from your pay. Payment: ${payslipPaymentModeText("UK") || "BACS"}.`} />
            </section>

            {/* H. conditional fields */}
            <section className="mt-4 rounded-[8px] border bg-[#E9F7FD] px-3 py-2" style={{ borderColor: CYAN }}>
              <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>Conditional fields</p>
              <ul className="mt-1 list-disc pl-5 text-[13px]" style={{ color: NAVY }}>
                {(conditional.length ? conditional : ["None this period"]).map((line) => <li key={line}>{line}</li>)}
              </ul>
            </section>

            {/* I. issuance */}
            <footer className="mt-6 border-t pt-2 text-center text-[11px] text-[#5B6B7F]" style={{ borderColor: CYAN }}>
              <PoweredBy text={`Issued by ${companyName}`} />
              <p>Payslip {payslip.payslipNumber || `PS-${payslip.id}`}</p>
            </footer>
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}
