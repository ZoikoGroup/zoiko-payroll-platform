// Shared payslip identity pieces (2027-01-01): every country's payslip screen shows the ORGANISATION's logo (or the initials
// badge and its name) in the masthead, and Zoiko Payroll only as "Powered by" in the footer. Same rule as the PDFs.
import { initials } from "./payslipBranding";

export function OrgIdentity({ companyName, logo, color = "#0B2545", badgeClass = "h-12 w-12 text-lg", nameClass = "text-xl",
  logoClass = "h-14 max-w-[220px]" }) {
  if (logo) {
    return <img src={logo} alt={`${companyName} logo`} className={`${logoClass} object-contain object-left`} />;
  }
  return (
    <>
      <span aria-hidden="true" data-testid="payslip-initials"
        className={`flex shrink-0 items-center justify-center rounded-[9px] font-bold text-white ${badgeClass}`}
        style={{ backgroundColor: color }}>{initials(companyName)}</span>
      <p className={`min-w-0 truncate font-bold ${nameClass}`} style={{ color }} title={companyName}>{companyName}</p>
    </>
  );
}

export function PoweredBy({ text }) {
  return (
    <p className="flex flex-wrap items-center justify-center gap-1">
      <span>{text} · Powered by</span>
      <img src="/zoikopayroll-logo-email.png" alt="Zoiko Payroll" className="inline h-4 w-auto" />
    </p>
  );
}
