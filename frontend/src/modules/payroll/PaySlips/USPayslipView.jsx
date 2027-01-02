// United States payslip on screen (ZP-US-PSL-001 wireframe, 2027-01-01): the same zones, order, labels and figures as the
// US PDF (backend us_payslip_pdf.py) — masthead (the organisation's logo, or an initials badge and the name; DRAFT until the
// run is approved), employer of record and employee cards, pay strip, 01 earnings / 02 employee taxes / 03 deductions on the
// left, 04 net pay / 05 payment and YTD / 06 disclosures on the right, issuance footer with the Powered-by logo.
// Nothing is calculated; the SSN is never shown; when the stored lines do not add up a warning says so (never adjusted).
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, X } from "lucide-react";
import { formatMoneyForCountry } from "../../../utils/currency";
import { getPayslipById } from "../../../service/payrollService";
import { useOptionalOrganization } from "../../../context/OrganizationContext";
import {
  LINES_FIX, deductionRows, disclosures, earningRows, isApproved, reconcile, stateCode, taxRows,
} from "./usPayslip";
import { maskedAccount, organisationLogo } from "./payslipBranding";
import { OrgIdentity, PoweredBy } from "./PayslipIdentity";

const NAVY = "#082E4A";
const BLUE = "#0679B8";
const CYAN = "#0BB5DD";
const DASH = "\u2014";

const printStyles = `
@media print {
  @page { size: letter; }
  body * { visibility: hidden !important; }
  .usps-paper, .usps-paper * { visibility: visible !important; }
  .usps-paper { position: absolute !important; left: 0; top: 0; width: 8.5in !important; max-height: none !important; overflow: visible !important;
    box-shadow: none !important; border-radius: 0 !important; }
  .usps-no-print { display: none !important; }
}`;

const fmtDate = (value) => {
  if (!value) return DASH;
  const d = new Date(`${String(value).slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric" });
};
const periodText = (start, end) => {
  if (!start || !end) return DASH;
  const a = new Date(`${String(start).slice(0, 10)}T00:00:00`);
  const b = new Date(`${String(end).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(a.getTime()) || Number.isNaN(b.getTime())) return DASH;
  return a.getFullYear() === b.getFullYear()
    ? `${a.toLocaleDateString("en-US", { month: "short", day: "2-digit" })} – ${fmtDate(end)}`
    : `${fmtDate(start)} – ${fmtDate(end)}`;
};

function Section({ title, children }) {
  return (
    <div className="border border-[#CFE3EE]">
      <p className="px-3 py-2 text-[12px] font-bold uppercase tracking-wide text-white" style={{ backgroundColor: NAVY }}>{title}</p>
      {children}
    </div>
  );
}

function Rows({ rows, fmt, totalLabel, total }) {
  return (
    <table className="w-full text-[13px]">
      <tbody>
        {rows.map((r, i) => (
          <tr key={`${r.label}-${i}`} className="border-b border-[#CFE3EE]">
            <td className="px-3 py-1.5 text-slate-800">{r.label}</td>
            <td className="px-3 py-1.5 text-right tabular-nums text-slate-800">{r.text ?? fmt(r.amount)}</td>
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
  );
}

export default function USPayslipView({ payslip, onClose, company = null }) {
  const org = useOptionalOrganization()?.organization || null;
  // Work state, pay frequency, employer phone and year to date come from the single-payslip API (usPayslip).
  const [us, setUs] = useState(null);
  useEffect(() => {
    let cancelled = false;
    getPayslipById(payslip.id)
      .then((d) => { if (!cancelled) setUs(d?.usPayslip || null); })
      .catch(() => { if (!cancelled) setUs(null); });
    return () => { cancelled = true; };
  }, [payslip.id]);
  useEffect(() => {
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, []);

  const fmt = (n) => formatMoneyForCountry(Number(n) || 0, "USD", "US");
  const companyName = company?.name?.trim() || org?.name || "Employer";
  const companyAddress = company?.address?.trim() || "Registered address to be confirmed";
  const logo = organisationLogo(org);
  const taxes = taxRows(payslip, us);
  const { earnings, deductions, problems } = reconcile(earningRows(payslip), taxes, deductionRows(payslip), payslip, fmt);
  const gross = Number(payslip.salary ?? payslip.totalEarnings) || 0;
  const totalDeductions = Number(payslip.totalDeductions) || 0;
  const totalTaxes = taxes.reduce((s, r) => s + Math.round(r.amount * 100), 0) / 100;
  const otherDeductions = Math.round((totalDeductions - totalTaxes) * 100) / 100;
  const net = Number(payslip.netPay) || 0;
  const ytd = us?.ytd || {};
  const notes = disclosures(payslip, us);
  const account = maskedAccount(payslip.bankAccount) || "Not provided";
  const facts = [
    ["Pay period", periodText(us?.periodStart || payslip.periodStart, us?.periodEnd || payslip.periodEnd)],
    ["Pay date", fmtDate(us?.payDate || payslip.payDate)],
    ["Pay frequency", us?.payFrequency || DASH],
  ];

  return createPortal(
    <>
      <style>{printStyles}</style>
      <div className="usps-no-print fixed inset-0 z-[9998] bg-background/40 backdrop-blur-sm" onClick={onClose} />
      <div className="fixed inset-0 z-[9999] flex items-center justify-center p-2 sm:p-4">
        <div role="dialog" aria-label="US earnings statement"
          className="usps-paper relative max-h-[92vh] w-full max-w-4xl overflow-auto rounded-[14px] bg-white text-slate-900 shadow-[0_24px_48px_rgba(0,0,0,0.18)]">
          <button onClick={onClose} aria-label="Close"
            className="usps-no-print absolute right-3 top-3 rounded-[10px] bg-slate-100 p-1.5 text-slate-600 hover:bg-slate-200">
            <X size={16} />
          </button>
          <div className="px-5 py-6 sm:px-8">
            {/* A. masthead */}
            <header className="flex flex-col gap-3 border-b-[3px] pb-3 sm:flex-row sm:items-center sm:justify-between" style={{ borderColor: CYAN }}>
              <div className="flex min-w-0 items-center gap-3 sm:w-1/2">
                <OrgIdentity companyName={companyName} logo={logo} color={NAVY} />
              </div>
              <div className="sm:pr-8 sm:text-right">
                <p className="text-2xl font-extrabold tracking-tight sm:text-3xl" style={{ color: NAVY }}>EARNINGS STATEMENT</p>
                <p className="text-[12px] font-bold tracking-wide" style={{ color: BLUE }}>UNITED STATES / STATE-AWARE PAYSLIP</p>
                {!isApproved(payslip.runStatus) && (
                  <span className="mt-1 inline-block rounded-full px-4 py-0.5 text-[11px] font-bold text-white" style={{ backgroundColor: BLUE }}>DRAFT</span>
                )}
              </div>
            </header>

            {/* B. employer of record | employee */}
            <section className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-[8px] border border-[#CFE3EE] px-3 py-2">
                <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>Employer of record</p>
                <p className="text-[15px] font-bold" style={{ color: NAVY }}>{companyName}</p>
                <p className="text-[12px] text-[#5B6B7F]">{companyAddress}</p>
                <p className="text-[12px] font-bold" style={{ color: NAVY }}>Employer support: {us?.employerPhone || DASH}</p>
              </div>
              <div className="rounded-[8px] border border-[#CFE3EE] px-3 py-2">
                <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>Employee</p>
                <p className="text-[15px] font-bold" style={{ color: NAVY }}>{payslip.employee}</p>
                <p className="text-[12px] text-[#5B6B7F]">Employee ID: {payslip.employeeCode || payslip.employeeId || DASH}</p>
                <p className="text-[12px] font-bold" style={{ color: NAVY }}>Work state: {stateCode(us?.workState || payslip.workState) || DASH}</p>
              </div>
            </section>

            {/* C. pay strip */}
            <section className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              {facts.map(([label, value]) => (
                <div key={label} className="rounded-[8px] border border-[#CFE3EE] bg-[#E9F7FD] px-3 py-2">
                  <p className="text-[10px] font-bold uppercase tracking-wide" style={{ color: BLUE }}>{label}</p>
                  <p className="text-[13px] font-bold" style={{ color: NAVY }}>{value}</p>
                </div>
              ))}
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

            <section className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-[58fr_42fr]">
              {/* D. left: 01 / 02 / 03 */}
              <div className="flex min-w-0 flex-col gap-3">
                <Section title="01  Earnings">
                  <table className="w-full text-[13px]">
                    <thead>
                      <tr className="border-b border-[#CFE3EE] text-[10px] font-bold uppercase text-[#5B6B7F]">
                        <th className="px-3 py-1 text-left">Description</th><th className="px-3 py-1 text-right">Hours</th>
                        <th className="px-3 py-1 text-right">Rate</th><th className="px-3 py-1 text-right">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {earnings.map((r, i) => (
                        <tr key={`${r.label}-${i}`} className="border-b border-[#CFE3EE]">
                          <td className="px-3 py-1.5 text-slate-800">{r.label}</td>
                          <td className="px-3 py-1.5 text-right tabular-nums text-[#5B6B7F]">{r.hours != null ? Number(r.hours).toFixed(2) : DASH}</td>
                          <td className="px-3 py-1.5 text-right tabular-nums text-[#5B6B7F]">{r.rate != null ? fmt(r.rate) : DASH}</td>
                          <td className="px-3 py-1.5 text-right tabular-nums text-slate-800">{fmt(r.amount)}</td>
                        </tr>
                      ))}
                      <tr className="font-bold text-white" style={{ backgroundColor: BLUE }}>
                        <td className="px-3 py-2 uppercase" colSpan={3}>Gross pay</td>
                        <td className="px-3 py-2 text-right tabular-nums">{fmt(gross)}</td>
                      </tr>
                    </tbody>
                  </table>
                </Section>
                <Section title="02  Employee taxes">
                  <Rows rows={taxes} fmt={fmt} totalLabel="Total employee taxes" total={totalTaxes} />
                </Section>
                <Section title="03  Deductions">
                  <Rows rows={deductions.length ? deductions : [{ label: "None this period", text: "" }]} fmt={fmt}
                    totalLabel="Total deductions" total={otherDeductions} />
                </Section>
              </div>

              {/* E. right: 04 / 05 / 06 */}
              <div className="flex min-w-0 flex-col gap-3">
                <Section title="04  Net pay">
                  <Rows rows={[{ label: "Gross pay", amount: gross }, { label: "Employee taxes", text: `(${fmt(totalTaxes)})` },
                    { label: "Deductions", text: `(${fmt(otherDeductions)})` }]} fmt={fmt} />
                  <div className="m-3 rounded-[8px] px-3 py-2 text-center text-white" style={{ backgroundColor: BLUE }}>
                    <p className="text-[11px] font-bold text-[#BFE6F5]">NET PAY</p>
                    <p className="text-2xl font-extrabold tabular-nums" aria-label={`Net pay ${fmt(net)} USD`}>{fmt(net)} USD</p>
                  </div>
                </Section>
                <Section title="05  Payment / YTD">
                  <Rows rows={[{ label: `Direct deposit ${account}`, amount: net },
                    { label: `YTD gross (${us?.calendarYear || ""})`, amount: Number(ytd.gross) || 0 },
                    { label: "YTD employee taxes", amount: Number(ytd.taxes) || 0 },
                    { label: "YTD net pay", amount: Number(ytd.net) || 0 }]} fmt={fmt} />
                </Section>
                <Section title="06  Dynamic legal disclosures">
                  <ul className="list-disc px-3 py-2 pl-7 text-[12px]" style={{ color: NAVY }}>
                    {(notes.length ? notes : ["No state-specific disclosures this period."]).map((n) => <li key={n}>{n}</li>)}
                  </ul>
                </Section>
              </div>
            </section>

            {/* F. issuance */}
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
