// India payslip on screen (ZP-IN-PSL-001, 2026-12-31): the same zones, order and figures as the India PDF
// (backend india_payslip_pdf.py) — masthead, pay context, employee details with the guardian and UAN, attendance,
// earnings / deductions with the statutory lines at 0.00, net pay, employer contributions, issuance footer.
// Nothing is calculated; when the stored lines do not add up to the stored totals a warning says so (never adjusted).
import { useEffect } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, X } from "lucide-react";
import { formatMoneyForCountry } from "../../../utils/currency";
import { payslipPaymentModeText } from "../Payroll_Employees/bankFieldsFor";
import { useOptionalOrganization } from "../../../context/OrganizationContext";
import {
  amountInWords, deductionRows, earningRows, employerRows, guardianRow, overtimeHours, totalsFix, totalsProblems, workLocation,
} from "./indiaPayslip";

const printStyles = `
@media print {
  body * { visibility: hidden !important; }
  .inps-paper, .inps-paper * { visibility: visible !important; }
  .inps-paper { position: absolute !important; left: 0; top: 0; width: 210mm !important; max-height: none !important; overflow: visible !important;
    box-shadow: none !important; border-radius: 0 !important; }
  .inps-no-print { display: none !important; }
}`;

const fmtDate = (value) => {
  if (!value) return "-";
  const d = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
};
const days = (v) => (v === null || v === undefined || v === "" ? "-" : String(Number(v)));
const maskAccount = (acc) => {
  const s = String(acc || "").trim();
  return !s ? "-" : s.length > 4 ? `Ending ${s.slice(-4)}` : s;
};

function SectionBar({ children }) {
  return <div className="bg-[#0B2A4A] px-3 py-1.5 text-[12px] font-bold uppercase tracking-wide text-white">{children}</div>;
}

function LinesTable({ title, rows, totalLabel, total, fmt }) {
  return (
    <div className="min-w-0 flex-1">
      <SectionBar>{title}</SectionBar>
      <table className="w-full text-[13px]">
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.label}-${i}`} className="border-b border-[#D6DEE8]">
              <td className="px-3 py-1.5 text-slate-800">{r.label}</td>
              <td className="px-3 py-1.5 text-right tabular-nums text-slate-800">{fmt(r.amount)}</td>
            </tr>
          ))}
          <tr className="border-t-2 border-[#0B2A4A] bg-[#EEF4FA] font-bold text-slate-900">
            <td className="px-3 py-2">{totalLabel}</td>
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
  const companyName = company?.name?.trim() || org?.name || "Company name not set";
  const companyAddress = company?.address?.trim() || "Address not set — add it in Compliance › Company Details";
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

  const guardian = guardianRow(payslip.complianceFields);
  const details = [
    ["Name", payslip.employee], ["Employee ID", payslip.employeeCode || payslip.employeeId],
    ["Designation", payslip.designation], ["Department", payslip.department],
    ["Date of joining", fmtDate(payslip.dateOfJoining)], ["Work location", state],
    ...(guardian ? [guardian] : []),
    ["UAN", payslip.uan || "Not provided"], ["PAN", payslip.pan],
    ["Bank", payslip.bankName], ["Bank account", maskAccount(payslip.bankAccount)],
    ["Payment method", payslipPaymentModeText("IN")],
  ];
  const attendance = [
    joiner ? ["Working days", days(payslip.totalWorkingDays)] : ["Calendar days", days(calendarDays ?? payslip.totalWorkingDays)],
    ["Paid days", days(payslip.payableDays)], ["LOP days", days(payslip.unpaidLeaveDays || 0)],
    ["Overtime", `${overtimeHours(payslip.overtimeCalculation)} h`],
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
            {/* A. masthead */}
            <header className="flex flex-col gap-3 border-b-2 border-[#E8731A] pb-3 sm:flex-row sm:items-center sm:justify-between">
              {logo
                ? <img src={logo} alt={`${companyName} logo`} className="h-14 max-w-[220px] object-contain object-left" />
                : <p className="text-xl font-bold text-[#0B2A4A]">{companyName}</p>}
              <div className="sm:text-right">
                <p className="text-2xl font-extrabold tracking-tight text-[#0B2A4A] sm:text-3xl">MONTHLY PAYSLIP</p>
                <p className="text-[12px] font-bold tracking-wide text-[#5B6B7F]">INDIA · {monthLabel}</p>
              </div>
            </header>

            {/* B. employer + pay context */}
            <section className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center">
              <div className="sm:w-2/5">
                {logo && <p className="text-[15px] font-bold text-[#0B2A4A]">{companyName}</p>}
                <p className="text-[12px] text-[#5B6B7F]">{companyAddress}</p>
              </div>
              <div className="grid flex-1 grid-cols-3 divide-x divide-[#D6DEE8] bg-[#EEF4FA]">
                {[["Pay period", periodStart && periodEnd ? `${fmtDate(periodStart).slice(0, 2)}–${fmtDate(periodEnd)}` : payslip.period],
                  ["Issued", fmtDate(payslip.issuedOn || periodEnd)], ["Paid", paid ? fmtDate(payslip.payDate) : "Pending"]].map(([label, value]) => (
                  <div key={label} className="px-3 py-2">
                    <p className="text-[10px] font-bold uppercase tracking-wide text-[#5B6B7F]">{label}</p>
                    <p className="text-[13px] font-bold text-[#0B2A4A]">{value}</p>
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
              <SectionBar>Employee details</SectionBar>
              <dl className="grid grid-cols-1 border-l border-t border-[#D6DEE8] sm:grid-cols-2">
                {details.map(([label, value]) => (
                  <div key={label} className="grid grid-cols-[42%_58%] border-b border-r border-[#D6DEE8] text-[13px]">
                    <dt className="bg-[#EEF4FA] px-3 py-1.5 font-semibold text-[#0B2A4A]">{label}</dt>
                    <dd className="px-3 py-1.5 text-slate-800">{value || "-"}</dd>
                  </div>
                ))}
              </dl>
            </section>

            {/* D. attendance */}
            <section className="mt-4 grid grid-cols-2 divide-[#D6DEE8] bg-[#EEF4FA] sm:grid-cols-5 sm:divide-x">
              <p className="col-span-2 px-3 py-2 text-[12px] font-bold uppercase text-[#0B2A4A] sm:col-span-1 sm:self-center">Attendance summary</p>
              {attendance.map(([label, value]) => (
                <div key={label} className="px-3 py-2 text-center">
                  <p className="text-[10px] font-bold uppercase tracking-wide text-[#5B6B7F]">{label}</p>
                  <p className="text-lg font-bold text-[#0B2A4A]">{value}</p>
                </div>
              ))}
            </section>
            {joiner && <p className="mt-1 text-[11px] text-[#5B6B7F]">Joined {fmtDate(payslip.dateOfJoining)}: pay is for the days worked from the joining date.</p>}

            {/* E + F. earnings | deductions */}
            <section className="mt-4 flex flex-col gap-4 md:flex-row">
              <LinesTable title="Earnings" rows={earnings} totalLabel="Gross earnings" total={gross} fmt={fmt} />
              <LinesTable title="Employee deductions" rows={deductions} totalLabel="Total deductions" total={totalDeductions} fmt={fmt} />
            </section>

            {/* G. net pay */}
            <section className="mt-5 flex flex-col gap-1 bg-[#0B2A4A] px-5 py-4 text-white sm:flex-row sm:items-center sm:justify-between">
              <div>
                <p className="text-2xl font-extrabold">NET PAY</p>
                <p className="text-[12px] opacity-85">Gross earnings − employee deductions</p>
              </div>
              <p className="text-3xl font-extrabold tabular-nums text-[#E8731A]" aria-label={`Net pay ${fmt(net)}`}>{fmt(net)}</p>
            </section>
            <p className="mt-2 border-l-4 border-[#E8731A] bg-[#EEF4FA] px-3 py-2 text-[13px] font-bold text-[#0B2A4A]">
              In words: {amountInWords(net)}
            </p>

            {/* H. employer contributions */}
            {employer.length > 0 && (
              <section className="mt-5 border border-[#D6DEE8]">
                <p className="bg-[#EEF4FA] px-3 py-2 text-[12px] font-bold uppercase text-[#0B2A4A]">Employer contributions — not deducted from net pay</p>
                <table className="w-full text-[13px]">
                  <tbody>
                    {employer.map((r) => (
                      <tr key={r.label} className="border-b border-[#D6DEE8]">
                        <td className="px-3 py-1.5 font-semibold">{r.label}</td>
                        <td className="px-3 py-1.5 text-right font-semibold tabular-nums">{fmt(r.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="px-3 py-1.5 text-[11px] text-[#5B6B7F]">Employer costs are not employee earnings.</p>
              </section>
            )}

            {/* I. issuance */}
            <footer className="mt-6 border-t border-[#E8731A] pt-2 text-center text-[11px] text-[#5B6B7F]">
              <p>Issued by {companyName} · Powered by Zoiko Payroll</p>
              <p>Payslip {payslip.payslipNumber || `PS-${payslip.id}`}</p>
            </footer>
          </div>
        </div>
      </div>
    </>,
    document.body,
  );
}
