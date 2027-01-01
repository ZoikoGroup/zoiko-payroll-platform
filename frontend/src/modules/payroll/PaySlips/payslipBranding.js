// The organisation's own identity on every payslip screen (2027-01-01), the same rule as the PDFs (backend payslip_branding.py):
// the organisation's uploaded logo, else an initials badge and the company name; Zoiko Payroll only as "Powered by" in the footer.

/** The badge letters when no logo is uploaded (the same rule as the PDF): first letter of the first two words;
 *  "Tester-India 2" -> "TI", "Zoiko Industries Ltd" -> "ZI". Words starting with a digit only when there is no other. */
export function initials(companyName) {
  const words = String(companyName || "").split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const lettered = words.filter((w) => /^\p{L}/u.test(w));
  return (lettered.length ? lettered : words).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?";
}

/** The logo shown for this organisation: its own uploaded logo (a data URI), or null (the initials badge is drawn). */
export function organisationLogo(org) {
  const logo = org?.logo_data_uri;
  return typeof logo === "string" && logo.startsWith("data:image/") && !logo.startsWith("data:image/svg") ? logo : null;
}

/** Masked bank account for a payslip: "****1234" (never the full number). */
export function maskedAccount(account) {
  const text = String(account || "").replace(/\s+/g, "");
  if (!text) return null;
  return text.length > 4 ? `****${text.slice(-4)}` : text;
}
