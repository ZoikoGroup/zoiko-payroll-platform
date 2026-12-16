// Country-aware labels for statutory payroll components. Every jurisdiction's
// income-tax withholding, pension/social contribution, etc. are stored in
// the same fields (tds, pf, esi, employerPf, ...) regardless of country —
// only the DISPLAY LABEL should change. Mirrors the label choices already
// used server-side in generate_payslip_pdf_bytes (backend/app/modules/payroll/service.py)
// so a payslip's PDF and its on-screen views never disagree on wording.

// Each jurisdiction's own plain term — not a generic "Income Tax" gloss —
// so a payslip reads the way that country's own payslips actually do.
const INCOME_TAX_LABELS = {
  IN: "TDS",
  US: "Federal Withholding",
  UK: "PAYE",
  AU: "PAYG",
  DE: "Lohnsteuer",
  // Canada: `tds` is federal + provincial/territorial together (canada.py), so the combined figure is never titled "Federal Tax".
  CA: "Income Tax (federal + provincial)",
  // Caribbean production jurisdictions (ZP-MJR-2026-002, 2026-09-24) —
  // real terms verified from each country's own engine module docstring
  // (backend/app/modules/payroll/engine/countries/*.py), not guessed.
  // Bahamas/Cayman deliberately have no entry: `tds` is always 0 for both
  // (no personal income tax), so this map is never consulted with a
  // nonzero value for them.
  BB: "PAYE", DO: "ISR", GY: "PAYE", JM: "PAYE", TT: "PAYE",
  PR: "Hacienda Withholding",
  // Ireland's PAYE is the `tds` column, same shape as the other PAYE
  // jurisdictions. USC, PRSI and MyFutureFund ride on the payslip's
  // complianceFields snapshot rather than dedicated columns, so they are
  // labelled from the identity/compliance field path below.
  IE: "PAYE",
  // Sweden's preliminary tax (preliminär skatt) — table/column, 30%
  // supplementary, one-time or SINK, per the frozen se_calculation_snapshot.
  SE: "Preliminary Tax",
  // Switzerland — source tax (Quellensteuer), employee-only; the canton
  // tariffs are ingested as QST tariff files (ZP-CH-PAYROLL-001). Matches
  // the backend's own PDF wording "Source tax (Quellensteuer) withheld".
  CH: "Source Tax (QST)",
  // Netherlands — loonheffing: wage tax and national insurance withheld
  // together, from the Belastingdienst tables (ZP-NL-ENG-001).
  NL: "Loonheffing (wage tax)",
  // Brazil — IRRF (Imposto de Renda Retido na Fonte): the monthly withholding
  // on labour income, from the Receita Federal's progressive table (and its
  // reduction), ZP-BR-ENG-001.
  BR: "IRRF (Imposto de Renda)",
  // South Africa — PAYE (Pay As You Earn) monthly withholding
  ZA: "PAYE",
  // Japan — national withholding income tax (gensen chōshū), NTA tables
  JP: "Withholding Income Tax",
  // New Zealand — PAYE, which also collects the ACC earner levy (ZP-NZ-ENG-001)
  NZ: "PAYE (incl. ACC earner levy)",
  // France — prélèvement à la source; the engine puts it in the deduction lines, never under India's "TDS".
  FR: "PAS (income tax at source)",
  // Mexico — ISR withheld after the employment subsidy (countries/mexico.py
  // returns it as `tds`). IMSS / INFONAVIT ride on mx_employee_total and the
  // frozen mxCalculationSnapshot, never on the generic pf/esi columns.
  MX: "ISR (Impuesto sobre la Renta)",
  // Poland — the monthly PIT advance (zaliczka na podatek), ZP-PL-ENG-001 §4.
  PL: "PIT Advance (zaliczka)",
  // Malaysia — monthly tax deduction (PCB / MTD), ZP-MY-ENG-001 §5.
  MY: "PCB / MTD",
  // Belgium — professional withholding (Annex III), ZP-BE-ENG-001 §5. Never a
  // flat rate and never derived from the annual income-tax brackets.
  BE: "Professional withholding (précompte professionnel / bedrijfsvoorheffing)",
  // Spain — IRPF withholding on employment income (AEAT algorithm), ZP-ES-ENG-001 §6.
  ES: "IRPF (retención)",
};

// Jurisdictions with NO payroll income-tax withholding at all — the payslip
// shows no income-tax line (not even a zero one). Hong Kong Salaries Tax is
// employee-assessed by the IRD (ZP-HK-ENG-001 architecture lock). Saudi Arabia
// has no monthly income-tax withholding: its statutory payroll liability is
// GOSI (pension/SANED/occupational hazard), never a `tds` line
// (ZP-SA-ENG-001 — the engine NEVER returns a `tds` key and tds stays 0.00).
// United Arab Emirates (docs/uae): no income tax on employment income; the
// statutory payroll lines are pension contributions and gratuity accrual.
// Cayman Islands and Bahamas: no personal income tax at all (their engines always return tds 0), so they
// must never fall back to India's "TDS" heading on the review screen or the payslip.
// Singapore (Bug 14A, 2026-12-16): income tax is assessed annually by IRAS, never withheld from pay (singapore.py never sets `tds`).
const NO_PAYROLL_INCOME_TAX = new Set(["HK", "SA", "AE", "KY", "BS", "SG"]);
const NO_INCOME_TAX_LABELS = {
  SA: "No income tax withheld (GOSI only)",
  AE: "No personal income tax (UAE)",
  KY: "No income tax (Cayman Islands)",
  BS: "No income tax (Bahamas)",
  HK: "Salaries Tax (not withheld)",
  SG: "Income Tax (not withheld; IRAS assessment)",
};
// Countries whose engine does not use India's PF / ESI / Professional Tax or the UK's Workplace Pension / National Insurance fields as
// such: they show neutral wording instead of another country's statutory names (never a guessed statute). Their real lines are in
// the country's own breakdown.
const NEUTRAL_LABEL_COUNTRIES = new Set(["FR", "AE", "NZ", "JP"]);

// South Africa (ZP-ZA-ENG-001) maps onto the generic fields exactly as
// countries/south_africa.py returns them: PAYE -> tds, employee UIF -> esi,
// employer UIF -> employerEsi, SDL -> employerPayrollTax (employer only),
// retirement fund -> employeePension. ETI is an employer incentive and the
// medical tax credit sits inside PAYE — neither is a payslip line (ZA-010).
// Germany (Bug 21): the same name as the payslip PDF and the run review (backend _DE_PF_ESI_LABELS).
const PF_LABELS = { DE: "Pension insurance (RV)" };
const ESI_LABELS = { DE: "Social Insurance (Health / Unemployment / Care)", CA: "Employment Insurance (EI)", ZA: "UIF (Employee)" };
const EMPLOYER_PF_LABELS = { DE: "Employer Pension Insurance" };
// Poland (ZP-PL-ENG-001) maps onto the generic fields as countries/poland.py
// returns them: PIT -> tds; employer ZUS (pension, disability, accident) ->
// employerEsi; FP/FS + FGSP + FEP -> employerPayrollTax; employer PPK ->
// employerPension. The employee ZUS / health / PPK lines travel in
// pl_employee_total and are shown by PLPayslipBreakdown from the snapshot.
// Malaysia (ZP-MY-ENG-001) as countries/malaysia.py returns it: PCB -> tds;
// EPF employer -> employerPension; SOCSO + EIS employer -> employerEsi; HRD
// levy -> employerPayrollTax. Employee EPF / SOCSO / EIS travel in
// my_employee_total and are shown by MYPayslipBreakdown from the snapshot.
const EMPLOYER_ESI_LABELS = { DE: "Employer Social Insurance", CA: "Employer EI Contribution", ZA: "UIF (Employer)",
  PL: "ZUS (Employer: pension, disability, accident)", MY: "SOCSO + EIS (Employer)",
  // Belgium (ZP-BE-ENG-001 BE-019): employer ONSS/RSZ base + special
  // contributions. Never a single all-in employer rate label.
  BE: "ONSS/RSZ (Employer)" };
// Employer-only payroll levies carried on employer_payroll_tax.
const EMPLOYER_PAYROLL_TAX_LABELS = { AU: "State Payroll Tax (Employer)", ZA: "SDL (Employer)",
  PL: "FP/FS, FGŚP, FEP (Employer)", MY: "HRD Levy (Employer)" };
const SOCIAL_SECURITY_LABELS = {
  CA: "Canada Pension Plan (CPP)",
  BB: "NIS", DO: "SFS (Seguro Familiar de Salud)", GY: "NIS", JM: "NIS", TT: "NIS",
  BS: "NIB", KY: "NIB Pension",
  // Brazil — the employee's INSS (Instituto Nacional do Seguro Social) share.
  BR: "INSS",
  // Saudi Arabia — GOSI SANED / Unemployment (Employee), from sa_result.social_security
  SA: "GOSI SANED / Unemployment (Employee)",
};
const EMPLOYER_SOCIAL_SECURITY_LABELS = { CA: "Employer CPP Contribution", BR: "CPP (Employer INSS)", SA: "GOSI SANED / Unemployment (Employer)" };
const MEDICARE_LABELS = { AU: "Medicare Levy Surcharge (MLS)" };
const EMPLOYER_PENSION_LABELS = { AU: "Superannuation (Employer)", HK: "MPF Mandatory Contribution (Employer)", SA: "GOSI Pension (Employer)",
  PL: "PPK (Employer)", MY: "EPF (Employer)", KY: "Mandatory Pension (Employer)" };
const CHURCH_TAX_LABELS = { DE: "Kirchensteuer" };
const SOLIDARITY_SURCHARGE_LABELS = { DE: "Solidaritätszuschlag" };
// Trinidad reuses the `professionalTax` field for its Health Surcharge (see
// trinidad_and_tobago.py's own comment on that field) — was previously
// shown under the literal, India-specific "Professional Tax" for every
// country.
// Same names as the PDF (service._PROFESSIONAL_TAX_LABELS); Singapore reuses the field for its Self-Help Group fund (Bug 14A).
const PROFESSIONAL_TAX_LABELS = { TT: "Health Surcharge", SG: "SHG Contribution" };
// `employeePension`/`niEmployee` are reused/repurposed fields in these
// Caribbean countries, NOT a literal pension or UK National Insurance —
// see barbados.py/dominican_republic.py/jamaica.py's own field comments.
const EMPLOYEE_PENSION_LABELS = {
  BB: "Reserve & Retraining (R&R) Levy",
  DO: "Pension (SVDS)",
  JM: "National Housing Trust (NHT)",
  HK: "MPF Mandatory Contribution (Employee)",
  // Singapore — the employee CPF contribution travels in employee_pension (same name as the PDF).
  SG: "CPF (Employee)",
  // Brazil — FGTS (Fundo de Garantia do Tempo de Serviço), the employer's 8%
  // length-of-service deposit, shown on the payslip's savings line.
  BR: "FGTS",
  // Saudi Arabia — GOSI Pension (Employee share), from sa_result.employee_pension
  SA: "GOSI Pension (Employee)",
  // South Africa — the employee's retirement fund contribution (employee_pension)
  ZA: "Retirement Fund Contribution (Employee)",
  // Cayman Islands — mandatory pension under the National Pensions Act (employee share), never the UK's
  // "Workplace Pension". Same wording as the backend report-field label.
  KY: "Mandatory Pension (Employee)",
};
const NI_EMPLOYEE_LABELS = { JM: "Education Tax" };
// Australia: the Study and Training Support Loan repayment (same name as the PDF).
const STUDY_LOAN_LABELS = { AU: "Study and Training Support Loan (STSL)" };

// US-specific: federal/state/local income tax are stored as separate
// PayslipItem columns (federal_income_tax/state_income_tax/local_tax) —
// `tds` remains the combined total for backward compatibility. A payslip
// generated before this split existed has all three at their default 0
// even though `tds` is genuinely nonzero, so the split is only used when
// at least one of the three is actually nonzero — otherwise this falls
// back to the single combined line every other jurisdiction already uses,
// exactly matching pre-split behavior for old US payslips. Returns
// [label, amount] tuples so any list-based deduction table (PayslipStub,
// RunDetailPanel, ...) can spread them in place of a single generic line.
export function getIncomeTaxLines(payslip) {
  const c = (payslip?.country || "IN").toUpperCase();
  if (NO_PAYROLL_INCOME_TAX.has(c)) return [];
  if (c === "US") {
    const fed = Number(payslip?.federalIncomeTax) || 0;
    const state = Number(payslip?.stateIncomeTax) || 0;
    const local = Number(payslip?.localTax) || 0;
    if (fed + state + local > 0) {
      return [
        ["Federal Withholding", fed],
        ["State Tax", state],
        ["Local Tax", local],
      ];
    }
  }
  if (c === "CA") {
    // Canada: `tds` is federal + provincial/territorial + territorial payroll
    // tax + TD1X extra, all folded together by the engine (canada.py). Showing
    // that total under "Federal Tax" hid the provincial part (QA Bug 1), so
    // when the split is persisted each part gets its own line and the lines
    // add up to `tds`; an older payslip with no split keeps one honest
    // "Income Tax (federal + provincial)" line.
    const fed = Number(payslip?.federalIncomeTax) || 0;
    const prov = Number(payslip?.stateIncomeTax) || 0;
    const local = Number(payslip?.localTax) || 0;
    const tds = Number(payslip?.tds) || 0;
    if (fed + prov + local > 0) {
      const extra = Math.round((tds - fed - prov - local) * 100) / 100;
      return [
        ["Federal Income Tax", fed],
        ["Provincial Income Tax", prov],
        ["Territorial Payroll Tax", local],
        ["Additional Tax (TD1X)", extra > 0 ? extra : 0],
      ];
    }
    return [["Income Tax (federal + provincial)", tds]];
  }
  return [[getPayrollLabels(c).incomeTax, Number(payslip?.tds) || 0]];
}

export function getPayrollLabels(country) {
  const c = (country || "IN").toUpperCase();
  return {
    incomeTax: NO_PAYROLL_INCOME_TAX.has(c)
      ? NO_INCOME_TAX_LABELS[c]
      : (INCOME_TAX_LABELS[c] || "TDS"),
    noPayrollIncomeTax: NO_PAYROLL_INCOME_TAX.has(c),
    pf: PF_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employee statutory contributions" : "Provident Fund (PF)"),
    esi: ESI_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employee social insurance" : "Employee State Insurance (ESI)"),
    employerPf: EMPLOYER_PF_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employer statutory contributions" : "Employer PF"),
    employerEsi: EMPLOYER_ESI_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employer social insurance" : "Employer ESI"),
    socialSecurity: SOCIAL_SECURITY_LABELS[c] || "Social Security",
    employerSocialSecurity: EMPLOYER_SOCIAL_SECURITY_LABELS[c] || "Employer Social Security",
    medicare: MEDICARE_LABELS[c] || "Medicare",
    employerPension: EMPLOYER_PENSION_LABELS[c] || "Employer Pension",
    employerPayrollTax: EMPLOYER_PAYROLL_TAX_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employer levies" : "Employer Payroll Tax"),
    // Saudi GOSI Occupational Hazards — employer-only (ZP-SA-ENG-001 §4).
    employerOccupationalHazard: c === "SA" ? "GOSI Occupational Hazards (Employer)" : "Occupational Hazards (Employer)",
    churchTax: CHURCH_TAX_LABELS[c] || null,
    solidaritySurcharge: SOLIDARITY_SURCHARGE_LABELS[c] || null,
    professionalTax: PROFESSIONAL_TAX_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Other statutory deduction" : "Professional Tax"),
    employeePension: EMPLOYEE_PENSION_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employee pension / fund contribution" : "Workplace Pension"),
    niEmployee: NI_EMPLOYEE_LABELS[c] || (NEUTRAL_LABEL_COUNTRIES.has(c) ? "Employee insurance contribution" : "National Insurance"),
    studyLoan: STUDY_LOAN_LABELS[c] || "Student Loan Deduction",
  };
}

// Compliance-form copy that otherwise hardcoded India-only terms (PAN/GST,
// "Professional Tax") regardless of the company's selected jurisdiction.
const TAX_ID_LABELS = {
  IN: "Tax Registration No. (PAN/GST)",
  US: "Tax ID (EIN)",
  UK: "Tax Reference (UTR / VAT No.)",
  AU: "Tax File Number (TFN/ABN)",
  DE: "Tax Registration No. (Steuernummer / USt-IdNr.)",
  CA: "Business Number (BN)",
  NL: "KVK / RSIN / Loonheffingennummer",
  HK: "Business Registration No. / IRD Employer's File No.",
  CH: "UID (Business Identification No.)",
  BR: "CNPJ / CPF",
  ZA: "SARS PAYE / UIF / SDL Registration",
  JP: "Corporate Number / Labour Insurance Number",
  NZ: "IRD number / NZBN",
  // Mexico — mirrors backend core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.MX.label.
  MX: "RFC / Registro Patronal IMSS",
  PL: "NIP / REGON / KRS",
  MY: "HASiL employer no. / EPF / PERKESO / HRD",
};

// "Professional Tax" is an India-specific, state-levied deduction — only
// mention it for IN; every other jurisdiction gets a neutral note about
// state/province-specific statutory rules instead.
const STATE_RULE_NOTES = {
  IN: "Statutory deductions such as Professional Tax vary by state.",
  US: "Statutory deductions such as state income tax and unemployment insurance vary by state.",
  AU: "Payroll tax thresholds and rates vary by state/territory.",
  CA: "Statutory deductions such as provincial income tax vary by province.",
  DE: "Statutory contribution rates can vary by state (Bundesland).",
  UK: "Statutory rates are generally uniform nationwide, but some allowances vary by region.",
  NL: "One national regime: loonheffing, employee insurance and Zvw do not vary by province.",
  HK: "One territory-wide regime: MPF is deducted through payroll; Salaries Tax is assessed by the IRD on the employee and is never withheld from pay.",
  BR: "Core CLT payroll contributions (INSS, FGTS, IRRF) are federal; state rules mainly affect indirect taxes and regional benefits.",
  ZA: "Sectoral bargaining council agreements and COIDA classifications may vary by industry/province.",
  MX: "ISR, IMSS and INFONAVIT are federal; the state payroll tax (ISN) rate and base vary by state.",
};

// The one statutory ID that best identifies an employee to their tax
// authority, per jurisdiction — India's lives on the payslip's own `pan`
// column; every other country's lives in the payslip's `complianceFields`
// snapshot (see employee_validation.py for the full per-country field
// list). Mirrors _payslip_identity_rows in service.py so the on-screen
// payslip and the generated PDF never disagree on which field they show.
const IDENTITY_FIELD = {
  IN: { label: "PAN", get: (p) => p.pan },
  US: { label: "SSN", get: (p) => p.complianceFields?.ssn },
  UK: { label: "NINO", get: (p) => p.complianceFields?.nino },
  AU: { label: "TFN", get: (p) => p.complianceFields?.tfn },
  CA: { label: "SIN", get: (p) => p.complianceFields?.sin },
  DE: { label: "Steuer-ID", get: (p) => p.complianceFields?.steuer_id },
  // Masked server-side (SENSITIVE_FIELDS) before it ever reaches the browser.
  HK: { label: "HKID", get: (p) => p.complianceFields?.hkid || p.complianceFields?.passport_number },
  // Caribbean production jurisdictions (ZP-MJR-2026-002, 2026-09-24) — the
  // data was already captured end-to-end (complianceFields), only this
  // display mapping was missing, so a Caribbean/PR payslip previously fell
  // back to IDENTITY_FIELD.IN below ("PAN", always blank for these
  // employees).
  BB: { label: "TAMIS TIN", get: (p) => p.complianceFields?.tamis_tin },
  KY: { label: "NIB Member No.", get: (p) => p.complianceFields?.nib_member_number },
  DO: { label: "Cédula", get: (p) => p.complianceFields?.cedula },
  GY: { label: "GRA TIN", get: (p) => p.complianceFields?.gra_tin },
  JM: { label: "TRN", get: (p) => p.complianceFields?.trn },
  BS: { label: "NIB No.", get: (p) => p.complianceFields?.nib_number },
  TT: { label: "BIR File No.", get: (p) => p.complianceFields?.bir_file_number },
  PR: { label: "SSN", get: (p) => p.complianceFields?.ssn },
  IE: { label: "PPSN", get: (p) => p.complianceFields?.ppsn },
  SE: { label: "Personnummer", get: (p) => p.complianceFields?.swedish_id_number },
  IT: { label: "Codice fiscale", get: (p) => p.complianceFields?.codice_fiscale },
  // Masked server-side (SENSITIVE_FIELDS), same as HKID above.
  CH: { label: "AHV No.", get: (p) => p.complianceFields?.ahv_number },
  // Masked server-side (SENSITIVE_FIELDS), same as HKID above.
  NL: { label: "BSN", get: (p) => p.complianceFields?.bsn },
  // Masked server-side (SENSITIVE_FIELDS) where applicable, like BSN/HKID.
  BR: { label: "CPF", get: (p) => p.complianceFields?.cpf },
  // South Africa — SARS income-tax number (ZAEmployeeValidation's tax_number,
  // masked server-side as a SENSITIVE_FIELD).
  ZA: { label: "SARS Tax Number", get: (p) => p.complianceFields?.tax_number },
  // Mexico — the employee's SAT RFC (MXEmployeeValidation; masked server-side
  // as a SENSITIVE_FIELD, like CURP / NSS / CLABE).
  MX: { label: "RFC", get: (p) => p.complianceFields?.rfc },
  // France NIR / UAE Emirates ID are plain employee fields; the NZ IRD number and JP My Number live only in their encrypted vaults,
  // so no value is shown (never India's "PAN").
  FR: { label: "NIR", get: (p) => p.complianceFields?.nir },
  AE: { label: "Emirates ID", get: (p) => p.complianceFields?.emirates_id },
  NZ: { label: "IRD number", get: () => null },
  JP: { label: "My Number", get: () => null },
};

export function getIdentityField(payslip) {
  const c = (payslip?.country || "IN").toUpperCase();
  const spec = IDENTITY_FIELD[c] || IDENTITY_FIELD.IN;
  return { label: spec.label, value: spec.get(payslip || {}) || null };
}

export function getComplianceLabels(country) {
  const c = (country || "IN").toUpperCase();
  return {
    taxIdLabel: TAX_ID_LABELS[c] || "Tax Registration Number",
    stateRuleNote: STATE_RULE_NOTES[c] || "Statutory deductions can vary by state/province.",
  };
}
