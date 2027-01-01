// Shared payslip identity pieces (2027-01-01): every country's payslip screen shows the ORGANISATION's logo (or the initials
// badge and its name) in the masthead, and Zoiko Payroll only as "Powered by" in the footer. Same rule as the PDFs.
import { initials } from "./payslipBranding";

// onDark: on a dark banner the logo sits on a white panel and the badge is white with `color` letters (the PDFs do the same).
// showName={false}: the badge alone, when the layout prints the company name itself.
export function OrgIdentity({ companyName, logo, color = "#0B2545", badgeClass = "h-12 w-12 text-lg", nameClass = "text-xl",
  logoClass = "h-14 max-w-[220px]", onDark = false, showName = true }) {
  if (logo) {
    const img = <img src={logo} alt={`${companyName} logo`} className={`${logoClass} object-contain object-left`} />;
    return onDark ? <span className="inline-flex shrink-0 rounded-[8px] bg-white p-1.5">{img}</span> : img;
  }
  return (
    <>
      <span aria-hidden="true" data-testid="payslip-initials"
        className={`flex shrink-0 items-center justify-center rounded-[9px] font-bold ${badgeClass}`}
        style={onDark ? { backgroundColor: "#ffffff", color } : { backgroundColor: color, color: "#ffffff" }}>{initials(companyName)}</span>
      {showName && <p className={`min-w-0 truncate font-bold ${nameClass}`} style={{ color: onDark ? "#ffffff" : color }} title={companyName}>{companyName}</p>}
    </>
  );
}

export function PoweredBy({ text }) {
  return (
    <p className="flex flex-wrap items-center justify-center gap-1">
      <span>{text ? `${text} · ` : ""}Powered by</span>
      <img src="/zoikopayroll-logo-email.png" alt="Zoiko Payroll" className="inline h-4 w-auto" />
    </p>
  );
}
