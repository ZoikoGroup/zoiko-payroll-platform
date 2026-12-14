// Which parts of Payroll > Policy apply to the countries an organization actually runs payroll in.
//
// The page used to show India's CTC convention (employer PF / ESI / EDLI) and the Basic % / HRA % / Special Allowance split to EVERY organization,
// so a South Africa organization read India terms. Rules:
//  - the "CTC includes employer contributions (India)" switch is India-only: shown only when India is one of the organization's countries;
//  - the Basic % / HRA % / Special Allowance structure is a default for countries that have such a structure; Germany, Japan, South Africa,
//    Poland, Malaysia, Belgium and New Zealand do not (the whole monthly salary is Basic / salary; backend service._split_period_salary),
//    so an organization with only those countries does not see it;
//  - while the country list has not loaded (or failed to load, or is empty) NOTHING country-specific is shown: no country is assumed (never India).
export const NO_SALARY_SPLIT_COUNTRIES = ["DE", "JP", "ZA", "PL", "MY", "BE", "NZ"];
// Countries whose payroll engine never reads the Basic / HRA / Special Allowance split (it works from the monthly gross only) —
// audited against each engine's use of ctx.basic / ctx.hra / ctx.special_allowance. Showing the split there would be a control that
// changes nothing. Hiding is display-only: no calculation changes. Engines that DO read it (IN, AU, CA, US, HK, NL, SA, SG, ES, AE, UK,
// CH, NZ ...) keep the section.
export const GROSS_ONLY_COUNTRIES = ["BS", "BB", "BE", "BR", "KY", "DO", "FR", "GY", "IE", "IT", "JM", "MY", "MX", "PL", "PR", "SE", "TT"];
const NO_SPLIT = [...NO_SALARY_SPLIT_COUNTRIES, ...GROSS_ONLY_COUNTRIES];

export function policyScope(entitledCodes, loaded) {
  const codes = (entitledCodes || []).map((c) => String(c || "").trim().toUpperCase()).filter(Boolean);
  const known = Boolean(loaded) && codes.length > 0;
  return {
    known,
    hasIndia: known && codes.includes("IN"),
    hasSouthAfrica: known && codes.includes("ZA"),
    showIndiaCtc: known && codes.includes("IN"),
    showSalaryStructure: known && codes.some((c) => !NO_SPLIT.includes(c)),
  };
}
