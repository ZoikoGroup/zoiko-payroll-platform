// Sample values for the employee import template's statutory columns —
// moved out of EmployeeBulkImportModal.jsx so the frontend validation
// script (scripts/employee-import-headers-validation.mjs) can check every
// country's sample row against that country's own field rules.

// Sample values per statutory field, so each jurisdiction's template shows
// exactly how its own columns are meant to be filled.
export const COMPLIANCE_SAMPLE_VALUES = {
  esi_number: "1234567890",
  tax_regime: "New",
  guardian_name: "Rajesh Mehta",
  guardian_relationship: "Father",
  ssn: "123-45-6789",
  flsa_status: "Exempt",
  w4_filing_status: "Single",
  aba_routing_number: "123456789",
  state_tax_jurisdiction: "CA",
  nino: "NT123456C", // NT is an unissued prefix (synthetic, scripts/scan_test_data.py); still matches the form pattern
  paye_tax_code: "1257L",
  student_loan_plan: "Plan 1",
  auto_enrolment_pension: "true",
  sort_code: "12-34-56",
  tfn: "123456789",
  help_stsl_debt: "false",
  super_fund_usi: "123456789012",
  super_member_number: "12345",
  bsb_code: "123-456",
  sin: "123-456-789",
  td1_claim_amount: "15000",
  province: "ON",
  transit_number: "12345",
  financial_institution_number: "001",
  steuer_id: "12345678901",
  rv_nummer: "12345678A123",
  steuerklasse: "I",
  krankenkasse: "AOK",
  iban: "DE12345678901234567890",
  bic: "AARGDEFF",
  tamis_tin: "123456789",
  nis_number: "A1234567",
  nib_member_number: "A1234567",
  cedula: "001-1234567-8",
  gra_tin: "1234567",
  trn: "123456789",
  nib_number: "A1234567",
  bir_file_number: "123456789",
  nibtt_number: "A1234567",
  // Facts payroll never assumes (FR / NZ / JP / MX): sample shapes only, not statutory values to copy.
  cadre: "NO", short_contract: "NO", apprentice: "NO", working_hours: "151.67",
  nz_pay_frequency: "MONTHLY", nz_kiwisaver_state: "NOT_MEMBER",
  jp_dependants_count: "0", jp_health_eligible: "YES", jp_pension_eligible: "YES",
  mx_daily_salary: "500.00", mx_seniority_date: "2026-01-15", mx_work_state: "CDMX",
  employment_class: "STANDARD",
  // 2026-12-09: a new Swedish organisation imported with these columns blank and every employee blocked
  // ("no withholding profile"). The example is an ordinary main-job employee; table and column come from each
  // employee's own Skatteverket tax decision.
  se_tax_status: "A_TAX", se_income_role: "MAIN_INCOME", se_tax_table: "32", se_tax_column: "1",
  se_social_insurance_status: "SWEDISH",
  // Switzerland: same reason - an ordinary resident not taxed at source.
  ch_work_canton: "CH-ZH", ch_residence_country: "CH", ch_residence_canton: "CH-ZH", ch_qst_subject: "NO",
  ch_weekly_hours: "42",
  // Singapore (2026-12-09): a production organisation imported these blank and every employee blocked. An ordinary
  // Singapore Citizen: no work pass, no SHG fund deducted (record the fund to deduct it).
  cpf_residency_status: "SC", work_pass_type: "NONE", shg_funds: "NONE",
  // Saudi Arabia (2026-12-10): a non-Saudi worker needs no GOSI cohort; a Saudi worker needs cohort + evidence.
  // The wage registered with GOSI (basic + housing): needed when any other allowance is paid.
  sa_worker_class: "NON_SAUDI", sa_contributory_wage: "7000",
};

// Per-country samples, over COMPLIANCE_SAMPLE_VALUES: each IBAN in that
// country's own format with valid check digits (the shared "iban" sample is
// German, and failed every other country's IBAN rule), and every required
// identifier a template used to leave blank. Identifiers that carry check
// digits (NIR key, PPSN letter, AHV, BSN eleven-test, CPF / PIS) are valid
// examples. Kept in step with countryFieldSpecs.js by
// scripts/employee-import-headers-validation.mjs.
export const COUNTRY_COMPLIANCE_SAMPLES = {
  DE: { iban: "DE89370400440532013000" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  SG: { nric_fin: "S1234567D" }, // privacy-scan: allow (published example ID shape for the import template, not personal data)
  FR: { nir: "185057800608491", iban: "FR1420041010050500013M02606" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  IE: { ppsn: "1234567T", employer_reference: "8123456A", contracted_weekly_hours: "39", iban: "IE29AIBK93115212345678" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  CH: { ahv_number: "7569217076985", iban: "CH9300762011623852957" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  // 1012345672 passes the server's National ID mod-10 check digit too.
  SA: { national_id_iqama: "1012345672", iban: "SA0380000000608010167519" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  // The server needs a national ID or a passport number for South Africa.
  ZA: { national_id: "8001015009087" },
  NL: { bsn: "111222333", iban: "NL91ABNA0417164300" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  MX: { rfc: "GODE561231GR8", curp: "GODE561231HDFRRN09", nss: "12345678901", clabe: "002010077777777771" },
  BR: { cpf: "52998224725", pis_nis: "12056518939" },
  PL: { iban: "PL61109010140000071219812874", pl_ppk_state: "ENROLLED", pl_ppk_enrolment_date: "2026-01-01" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  BE: { iban: "BE68539007547034", be_worker_category: "EMPLOYEE", be_joint_committee: "200" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  // An expatriate (the first nationality choice) also needs an end-of-service regime.
  AE: { iban: "AE070331234567890123456", eos_regime: "TRADITIONAL" }, // privacy-scan: allow (published example ID for the import template, not personal data)
  ES: { iban: "ES9121000418450200051332" }, // privacy-scan: allow (published example ID for the import template, not personal data)
};

// The sample for one template column: the country's own value, else the
// shared one, else — for a required dropdown — its first choice.
export function complianceSampleFor(countryCode, spec) {
  const own = COUNTRY_COMPLIANCE_SAMPLES[countryCode]?.[spec.key];
  if (own !== undefined) return own;
  if (COMPLIANCE_SAMPLE_VALUES[spec.key] !== undefined) return COMPLIANCE_SAMPLE_VALUES[spec.key];
  return spec.required && spec.choices?.length ? spec.choices[0] : undefined;
}
