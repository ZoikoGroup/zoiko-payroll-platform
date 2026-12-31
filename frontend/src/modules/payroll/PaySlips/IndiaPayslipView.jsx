// India payslip on screen (ZP-IN-PSL-001, 2026-12-31; exact reference layout 2026-12-31): the same zones, order, labels and
// figures as the India PDF (backend india_payslip_pdf.py) — masthead (the organisation's logo, or an initials badge and the
// name), employer and pay-date boxes, ten employee details, attendance, earnings / deductions with the fixed lines at 0.00,
// net pay band, employer contributions, issuance footer with the Powered-by logo.
// Nothing is calculated; when the stored lines do not add up to the stored totals a warning says so (never adjusted).
import { useEffect } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, CalendarDays, Clock, ShieldCheck, User, Users, Wallet, X } from "lucide-react";
import { formatMoneyForCountry } from "../../../utils/currency";
import { payslipPaymentModeText } from "../Payroll_Employees/bankFieldsFor";
import { useOptionalOrganization } from "../../../context/OrganizationContext";
import {
  amountInWords, deductionRows, earningRows, employerRows, guardianRow, initials, overtimeHours, payPeriodText, totalsFix,
  totalsProblems, workLocation,
} from "./indiaPayslip";

const NAVY = "#0B2545";
const ORANGE = "#E8712B";
const NOT_PROVIDED = "Not provided";

const printStyles = `
@media print {
  body * { visibility: hidden !important; }
  .inps-paper, .inps-paper * { visibility: visible !important; }
  .inps-paper { position: absolute !important; left: 0; top: 0; width: 210mm !important; max-height: none !important; overflow: visible !important;
    box-shadow: none !important; border-radius: 0 !important; }
  .inps-no-print { display: none !important; }
}`;

const fmtDate = (value) => {
  if (!value) return NOT_PROVIDED;
  const d = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
};
const days = (v) => (v === null || v === undefined || v === "" ? "0" : String(Number(v)));
const maskAccount = (acc) => {
  const s = String(acc || "").trim();
  return !s ? NOT_PROVIDED : s.length > 4 ? `Ending ${s.slice(-4)}` : s;
};

function HeaderBar({ icon: Icon, children, light = false }) {
  return (
    <div className={`flex items-center gap-2 rounded-t-[8px] px-3 py-2 text-[12px] font-bold uppercase tracking-wide ${
      light ? "bg-[#EEF3FA] text-[#0B2545]" : "bg-[#0B2545] text-white"}`}>
      <Icon size={15} strokeWidth={2} aria-hidden="true" />
      <span>{children}</span>
    </div>
  );
}

function LinesTable({ icon, title, rows, totalLabel, total, fmt }) {
  return (
    <div className="min-w-0 flex-1 border border-[#D5DEEA]">
      <div className="flex items-center gap-2 bg-[#0B2545] px-3 py-2 text-[12px] font-bold uppercase tracking-wide text-white">
        {icon}<span>{title}</span>
      </div>
      <table className="w-full text-[13px]">
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.label}-${i}`} className="border-b border-[#D5DEEA]">
              <td className="px-3 py-1.5 text-slate-800">{r.label}</td>
              <td className="px-3 py-1.5 text-right tabular-nums text-slate-800">{fmt(r.amount)}</td>
            </tr>
          ))}
          <tr className="border-t-2 border-[#0B2545] bg-[#EEF3FA] font-bold text-[#0B2545]">
            <td className="px-3 py-2 uppercase">{totalLabel}</td>
            <td className="px-3 py-2 text-right tabular-nums">{fmt(total)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

export default function IndiaPayslipView({ payslip, onClose, company = null }) {
  const org = useOptionalOrganization()?.organization || null;
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);

  const fmt = (n) => formatMoneyForCountry(Number(n) || 0, "INR", "IN");
  const companyName = company?.name?.trim() || org?.name || "Employer";
  const companyAddress = company?.address?.trim() || "Registered address to be confirmed";
  const logo = org?.logo_data_uri || null;
  const state = workLocation(payslip, company);
  const earnings = earningRows(payslip);
  const deductions = deductionRows(payslip, state);
  const employer = employerRows(payslip);
  const problems = totalsProblems(earnings, deductions, payslip, fmt);
  const gross = Number(payslip.salary ?? payslip.totalEarnings) || 0;
  const totalDeductions = Number(payslip.totalDeductions) || 0;
  const net = Number(payslip.netPay) || 0;
  const paid = ["Paid", "Closed"].includes(payslip.runStatus) || payslip.status === "Paid";
  const periodStart = payslip.periodStart;
  const periodEnd = payslip.periodEnd;
  // A mid-month joiner: joined after the period started (the PDF reads the same fact from the frozen calculation).
  const doj = String(payslip.dateOfJoining || "").slice(0, 10);
  const joiner = Boolean(doj && periodStart && periodEnd && doj > String(periodStart) && doj <= String(periodEnd));
  const calendarDays = periodStart && periodEnd
    ? Math.round((new Date(`${periodEnd}T00:00:00`) - new Date(`${periodStart}T00:00:00`)) / 86400000) + 1 : null;
  const monthLabel = periodStart
    ? new Date(`${periodStart}T00:00:00`).toLocaleDateString("en-GB", { month: "long", year: "numeric" }).toUpperCase()
    : String(payslip.period || "").toUpperCase();

  const guardian = guardianRow(payslip.complianceFields) || ["Parent / spouse", NOT_PROVIDED];
  // Ten fields in two columns, row by row: left | right (the same pairs as the PDF).
  const details = [
    ["Name", payslip.employee], ["Employee ID", payslip.employeeCode || payslip.employeeId],
    ["Designation", payslip.designation], ["Department", payslip.department],
    ["Joined", fmtDate(payslip.dateOfJoining)], ["Work location", state],
    guardian, ["UAN", payslip.uan],
    ["Bank account", maskAccount(payslip.bankAccount)], ["Payment method", payslipPaymentModeText("IN")],
  ];
  const attendance = [
    joiner ? ["Working days", days(payslip.totalWorkingDays)] : ["Calendar days", days(calendarDays ?? payslip.totalWorkingDays)],
    ["Paid days", days(payslip.payableDays)], ["LOP days", days(payslip.unpaidLeaveDays || 0)],
    ["Overtime", `${overtimeHours(payslip.overtimeCalculation)} h`],
  ];
  const dateBoxes = [
    ["Pay period", periodStart && periodEnd ? payPeriodText(periodStart, periodEnd) : payslip.period],
    ["Issued", fmtDate(payslip.issuedOn || periodEnd)],
    ["Paid", paid && payslip.payDate ? fmtDate(payslip.payDate) : "Pending"],
  ];

  return createPortal(
    <>
      <style>{printStyles}</style>
      <div className="inps-no-print fixed inset-0 z-[9998] bg-background/40 backdrop-blur-sm" onClick={onClose} />
      <div className="fixed inset-0 z-[9999] flex items-center justify-center p-2 sm:p-4">
        <div role="dialog" aria-label={`Payslip ${monthLabel}`}
          className="inps-paper relative max-h-[92vh] w-full max-w-4xl overflow-auto rounded-[14px] bg-white text-slate-900 shadow-[0_24px_48px_rgba(0,0,0,0.18)]">
          <button onClick={onClose} aria-label="Close"
            className="inps-no-print absolute right-3 top-3 rounded-[10px] bg-slate-100 p-1.5 text-slate-600 hover:bg-slate-200">
            <X size={16} />
          </button>
          <div className="px-5 py-6 sm:px-8">
            {/* A. masthead: logo, or the initials badge + name | divider | title; orange rule */}
            <header className="flex flex-col gap-3 border-b-[3px] pb-3 sm:flex-row sm:items-center" style={{ borderColor: ORANGE }}>
              <div className="flex min-w-0 items-center gap-3 sm:w-[46%] sm:border-r sm:border-[#D5DEEA] sm:pr-4">
                {logo
                  ? <img src={logo} alt={`${companyName} logo`} className="h-14 max-w-[220px] object-contain object-left" />
                  : (
                    <>
                      <span aria-hidden="true" className="flex h-12 w-12 shrink-0 items-center justify-center rounded-[9px] text-lg font-bold text-white"
                        style={{ backgroundColor: NAVY }}>{initials(companyName)}</span>
                      <p className="min-w-0 truncate text-xl font-bold" style={{ color: NAVY }} title={companyName}>{companyName}</p>
                    </>
                  )}
              </div>
              <div className="sm:pl-2">
                <p className="text-2xl font-extrabold tracking-tight sm:text-3xl" style={{ color: NAVY }}>MONTHLY PAYSLIP</p>
                <p className="text-[12px] font-bold tracking-wide text-[#5B6B7F]">INDIA · {monthLabel}</p>
              </div>
            </header>

            {/* B. employer (name + registered address) | PAY PERIOD, ISSUED, PAID */}
            <section className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center">
              <div className="sm:w-2/5">
                <p className="text-[15px] font-bold" style={{ color: NAVY }}>{companyName}</p>
                <p className="text-[12px] text-[#5B6B7F]">{companyAddress}</p>
              </div>
              <div className="grid flex-1 grid-cols-1 gap-2 sm:grid-cols-[1.3fr_1fr_1fr]">
                {dateBoxes.map(([label, value]) => (
                  <div key={label} className="flex items-center gap-2 rounded-[8px] border border-[#D5DEEA] bg-white px-3 py-2">
                    <CalendarDays size={16} style={{ color: NAVY }} aria-hidden="true" />
                    <div>
                      <p className="text-[10px] font-bold uppercase tracking-wide text-[#5B6B7F]">{label}</p>
                      <p className="text-[13px] font-bold" style={{ color: NAVY }}>{value}</p>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            {problems.length > 0 && (
              <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-[13px] text-red-800">
                <AlertTriangle size={16} className="mt-0.5 shrink-0" />
                <div>
                  <p className="font-semibold">This payslip can&apos;t be issued yet.</p>
                  {problems.map((p) => <p key={p} className="mt-1">{p}</p>)}
                  <p className="mt-1"><span className="font-semibold">How to fix: </span>{totalsFix(earnings, payslip)}</p>
                </div>
              </div>
            )}

            {/* C. employee details */}
            <section className="mt-5">
              <HeaderBar icon={User}>Employee details</HeaderBar>
              <dl className="grid grid-cols-1 rounded-b-[8px] border border-t-0 border-[#D5DEEA] sm:grid-cols-2">
                {details.map(([label, value], i) => (
                  <div key={label} className={`grid grid-cols-[34%_66%] items-center border-b border-[#D5DEEA] text-[13px] ${
                    i % 2 === 0 ? "sm:border-r" : ""} ${i >= details.length - 2 ? "sm:border-b-0" : ""}`}>
                    <dt className="px-3 py-1.5 text-[11px] font-bold text-[#5B6B7F]">{label}</dt>
                    <dd className="px-3 py-1.5 font-bold" style={{ color: NAVY }}>{value || NOT_PROVIDED}</dd>
                  </div>
                ))}
              </dl>
            </section>

            {/* D. attendance */}
            <section className="mt-4 grid grid-cols-2 overflow-hidden rounded-[8px] border border-[#D5DEEA] bg-[#EEF3FA] sm:grid-cols-[1.25fr_1fr_1fr_1fr_1fr] sm:divide-x sm:divide-[#D5DEEA]">
              <p className="col-span-2 flex items-center gap-2 px-3 py-2 text-[12px] font-bold uppercase sm:col-span-1" style={{ color: NAVY }}>
                <Clock size={15} aria-hidden="true" />Attendance summary
              </p>
              {attendance.map(([label, value]) => (
                <div key={label} className="px-3 py-2 text-center">
                  <p className="text-[10px] font-bold uppercase tracking-wide text-[#5B6B7F]">{label}</p>
                  <p className="text-lg font-bold" style={{ color: NAVY }}>{value}</p>
                </div>
              ))}
            </section>

            {/* E + F. earnings | deductions */}
            <section className="mt-4 flex flex-col gap-4 md:flex-row">
              <LinesTable icon={<Wallet size={15} aria-hidden="true" />} title="Earnings" rows={earnings} totalLabel="Gross earnings"
                total={gross} fmt={fmt} />
              <LinesTable icon={<ShieldCheck size={15} aria-hidden="true" />} title="Employee deductions" rows={deductions}
                totalLabel="Total deductions" total={totalDeductions} fmt={fmt} />
            </section>

            {/* G. net pay */}
            <section className="mt-5 flex flex-col gap-2 rounded-[8px] px-5 py-4 text-white sm:flex-row sm:items-center" style={{ backgroundColor: NAVY }}>
              <div className="flex items-center gap-3 sm:w-1/2 sm:border-r sm:border-[#3A5373]">
                <Wallet size={28} aria-hidden="true" />
                <div>
                  <p className="text-2xl font-extrabold">NET PAY</p>
                  <p className="text-[12px] text-[#C9D6E8]">Gross earnings − employee deductions</p>
                </div>
              </div>
              <p className="text-3xl font-extrabold tabular-nums sm:w-1/2 sm:text-right" aria-label={`Net pay ${fmt(net)}`}>{fmt(net)}</p>
            </section>
            <p className="mt-2 border-l-4 bg-[#EEF3FA] px-3 py-2 text-[13px] font-bold" style={{ borderColor: ORANGE, color: NAVY }}>
              In words: {amountInWords(net)}
            </p>

            {/* H. employer contributions */}
            {employer.length > 0 && (
              <section className="mt-5">
                <HeaderBar icon={Users} light>Employer contributions — not deducted from net pay</HeaderBar>
                <div className="rounded-b-[8px] border border-t-0 border-[#D5DEEA]">
                  <table className="w-full text-[13px]">
                    <tbody>
                      {employer.map((r) => (
                        <tr key={r.label} className="border-b border-[#D5DEEA]">
                          <td className="px-3 py-1.5 font-semibold">{r.label}</td>
                          <td className="w-[28%] bg-[#FDEEE3] px-3 py-1.5 text-right font-semibold tabular-nums">{fmt(r.amount)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="px-3 py-1.5 text-[11px] italic text-[#5B6B7F]">Employer costs are not employee earnings.</p>
                </div>
              </section>
            )}

            {/* I. issuance */}
            <footer className="mt-6 border-t pt-2 text-center text-[11px] text-[#5B6B7F]" style={{ borderColor: ORANGE }}>
              <p className="flex flex-wrap items-center justify-center gap-1">
                <span>Issued by {companyName} · Detailed statutory wage-slip data available in secure employee record · Powered by</span>
                <img src="/zoikopayroll-logo-email.png" alt="Zoiko Payroll" className="inline h-4 w-auto" />
              </p>
              <p>Payslip {payslip.payslipNumber || `PS-${payslip.id}`}</p>
            </footer>
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}
