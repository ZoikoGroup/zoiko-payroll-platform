// Per-country payslip wording for the on-screen payslip (QA BUG-004). Plain JS so
// scripts/payslip-profile-validation.mjs can run it under Node. Mirrors the backend
// payslip_profile.py: India keeps its own wording; every other country gets the owner-specified labels.
const isIndia = (country) => String(country || "IN").toUpperCase() === "IN";

// India: exactly what the screen has always shown. Everyone else: Basic Salary / Housing Allowance / Other Allowances.
export function earningLabels(country) {
  return isIndia(country)
    ? { basic: "Basic Pay", hra: "HRA", special: "Special Allowance" }
    : { basic: "Basic Salary", hra: "Housing Allowance", special: "Other Allowances" };
}

// The "Net Salary in Words" line. India: lakh/crore words + " Only." as before. Other countries:
// "<currency name> <international words> Only." (the same convention as the PDF).
export function netInWordsLine(country, words, currencyName) {
  if (isIndia(country)) return `${words} Only.`;
  return `${currencyName ? `${currencyName} ` : ""}${words} Only.`;
}
