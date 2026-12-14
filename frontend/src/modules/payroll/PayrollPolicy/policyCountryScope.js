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

export function policyScope(entitledCodes, loaded) {
  const codes = (entitledCodes || []).map((c) => String(c || "").trim().toUpperCase()).filter(Boolean);
  const known = Boolean(loaded) && codes.length > 0;
  return {
    known,
    hasIndia: known && codes.includes("IN"),
    hasSouthAfrica: known && codes.includes("ZA"),
    showIndiaCtc: known && codes.includes("IN"),
    showSalaryStructure: known && codes.some((c) => !NO_SALARY_SPLIT_COUNTRIES.includes(c)),
  };
}
