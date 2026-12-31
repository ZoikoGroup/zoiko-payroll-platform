// Jurisdiction-aware business tax/registration fields for the Register Page
// and the Company Compliance Details tab.
//
// Mirrors backend/app/core/jurisdiction.py — the backend is the canonical
// reference (exposed via GET /api/jurisdictions/tax-schemas); this local copy
// lets the Register Page render the dynamic fields instantly and validate on
// the client without a round-trip. Keep the two in sync when adding countries.

export const JURISDICTION_TAX_SCHEMAS = {
  IN: {
    label: "GSTIN / PAN / CIN",
    fields: [
      { key: "gstin", label: "GSTIN", pattern: "^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$", example: "36AAACI1234F1Z9", primary: true },
      { key: "pan", label: "PAN", pattern: "^[A-Z]{5}[0-9]{4}[A-Z]{1}$", example: "AAACI1234F", primary: false },
      { key: "cin", label: "CIN", pattern: "^[L|U][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$", example: "U72200TG2020PTC123456", primary: false },
      { key: "tan", label: "TAN", pattern: "^[A-Z]{4}[0-9]{5}[A-Z]$", example: "BLRA12345B", primary: false },
      // Salary TDS form settings (Forms 130 / 123 / 138): optional, blank until
      // entered, never required. complianceOnly: Company Compliance only — not
      // on sign-up and never the organisation's main tax number.
      { key: "signatory_name", label: "Authorised signatory (person responsible for TDS)", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "A. Kumar", primary: false, complianceOnly: true },
      { key: "signatory_designation", label: "Signatory designation", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Manager - Payroll", primary: false, complianceOnly: true },
      { key: "signatory_place", label: "Place of signing", pattern: "^[^<>{}\\r\\n]{2,60}$", example: "Hyderabad", primary: false, complianceOnly: true },
      { key: "cit_tds_address", label: "CIT (TDS) address", pattern: "^[^<>{}\\r\\n]{5,300}$", example: "Commissioner of Income-tax (TDS), Aayakar Bhavan, Hyderabad - 500004", primary: false, complianceOnly: true },
      { key: "deductor_category", label: "Category of deductor", pattern: "^(COMPANY_NON_GOVERNMENT|GOVERNMENT|FIRM|INDIVIDUAL_HUF|OTHERS)$", example: "COMPANY_NON_GOVERNMENT", primary: false, complianceOnly: true, options: ["COMPANY_NON_GOVERNMENT", "GOVERNMENT", "FIRM", "INDIVIDUAL_HUF", "OTHERS"] },
    ],
  },
  US: {
    label: "EIN / State Tax ID",
    fields: [
      { key: "ein", label: "EIN", pattern: "^\\d{2}-\\d{7}$", example: "84-1234567", primary: true },
      { key: "state_tax_id", label: "State Tax ID", pattern: "^\\d{2,15}$", example: "123456789", primary: false },
      // US reports P1 (2026-12-24): optional, used only by the US statutory reports.
      { key: "signatory_name", label: "Authorised signatory (941 / 940 / W-3)", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "K. Doyle", primary: false, complianceOnly: true },
      { key: "signatory_title", label: "Signatory title", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Payroll Manager", primary: false, complianceOnly: true },
      { key: "deposit_schedule", label: "Federal deposit schedule (941 taxes)", pattern: "^(MONTHLY|SEMIWEEKLY)$", example: "SEMIWEEKLY", primary: false, complianceOnly: true, options: ["MONTHLY", "SEMIWEEKLY"] },
      { key: "form_944_notice_date", label: "IRS notice to file Form 944 (date, blank = files 941)", pattern: "^\\d{4}-\\d{2}-\\d{2}$", example: "2026-01-15", primary: false, complianceOnly: true },
      { key: "agricultural_employer", label: "Agricultural employer (Form 943)", pattern: "^(YES|NO)$", example: "NO", primary: false, complianceOnly: true, options: ["YES", "NO"] },
      { key: "state_wh_deposit_frequency", label: "State withholding deposit frequency", pattern: "^(MONTHLY|QUARTERLY|SEMIMONTHLY|SEMIWEEKLY)$", example: "MONTHLY", primary: false, complianceOnly: true, options: ["MONTHLY", "QUARTERLY", "SEMIMONTHLY", "SEMIWEEKLY"] },
      { key: "other_state_wh_accounts", label: "Other states' withholding accounts (e.g. NY=12345678; NJ=987654321)", pattern: "^\\s*[A-Z]{2}\\s*=\\s*[A-Za-z0-9-]{2,20}(\\s*;\\s*[A-Z]{2}\\s*=\\s*[A-Za-z0-9-]{2,20})*\\s*;?\\s*$", example: "NY=12345678; NJ=987654321", primary: false, complianceOnly: true },
      { key: "pa_uc_account", label: "Pennsylvania UC account number", pattern: "^[0-9]{2,3}-?[0-9]{3}-?[0-9]{1,2}$|^[0-9]{7,8}$", example: "123-456-7", primary: false, complianceOnly: true },
      { key: "local_psd_code", label: "Work-location PSD code (Pennsylvania Act 32)", pattern: "^\\d{6}$", example: "461301", primary: false, complianceOnly: true },
      { key: "local_tax_collector", label: "Local tax collector (Act 32)", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Keystone Collections Group", primary: false, complianceOnly: true },
    ],
  },
  UK: {
    label: "Company Registration Number (CRN) / VAT / PAYE / Accounts Office",
    fields: [
      { key: "crn", label: "Company Registration Number (CRN)", pattern: "^[0-9]{8}$|^[A-Z]{2}[0-9]{6}$", example: "12345678", primary: true },
      { key: "vat_number", label: "VAT Number", pattern: "^\\s*(GB\\s*)?[0-9]{3}\\s?[0-9]{4}\\s?[0-9]{2}\\s*$", example: "GB 123 4567 89", primary: false },
      { key: "paye_reference", label: "Employer PAYE Reference", pattern: "^\\d{3}/[A-Za-z0-9]{1,10}$", example: "123/AB45678", primary: false },
      { key: "accounts_office_reference", label: "Accounts Office Reference", pattern: "^\\d{3}[Pp][A-Za-z]\\d{7}[A-Za-z0-9]$", example: "123PX00012345", primary: false },
      { key: "signatory_name", label: "Authorised signatory (P45 declaration)", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "M. Hargreaves", primary: false, complianceOnly: true },
      { key: "signatory_title", label: "Signatory title", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Payroll Manager", primary: false, complianceOnly: true },
    ],
  },
  // Canada: all optional; RP account feeds T4 / PD7A / ROE, RQ ID feeds RL-1.
  CA: {
    label: "Business Number (BN) / Payroll account (RP) / Revenu Québec ID",
    fields: [
      { key: "bn", label: "Business Number (BN)", pattern: "^\\d{9}$", example: "123456789", primary: true },
      { key: "payroll_account", label: "CRA payroll program account (RP)", pattern: "^(\\d{9})?RP\\d{4}$", example: "123456789RP0001", primary: false },
      { key: "rq_id", label: "Revenu Québec identification number", pattern: "^\\d{10}RS\\d{4}$", example: "1234567890RS0001", primary: false },
      { key: "neq", label: "Québec enterprise number (NEQ)", pattern: "^\\d{10}$", example: "1234567890", primary: false },
      { key: "signatory_name", label: "Authorised signatory (certifies the slips)", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "A. Tremblay", primary: false, complianceOnly: true },
      { key: "signatory_title", label: "Signatory title", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Payroll Manager", primary: false, complianceOnly: true },
    ],
  },
  // Steuernummer is the only required German ID (payroll files wage tax
  // under it); USt-IdNr. and HRB are optional. It takes every state's layout
  // (digit groups split by "/" or a space) and the 13-digit ELSTER form:
  // 10-13 digits in all. `required` (not `primary`) drives the asterisk.
  DE: {
    label: "Steuernummer / USt-IdNr. / HRB",
    fields: [
      { key: "steuernummer", label: "Steuernummer", pattern: "^(?=(?:\\D*\\d){10,13}\\D*$)\\d+(?:[/ ]\\d+)*$", example: "143/123/45678", primary: true, required: true },
      { key: "ust_idnr", label: "USt-IdNr.", pattern: "^DE[0-9]{9}$", example: "DE312345678", primary: false },
      { key: "hrb", label: "HRB", pattern: "^HRB\\s?[0-9]{1,6}$", example: "HRB 123456", primary: false },
    ],
  },
  FR: {
    label: "SIREN / SIRET / TVA intracommunautaire",
    fields: [
      { key: "siren", label: "SIREN", pattern: "^\\d{9}$", example: "552100554", primary: true },
      { key: "siret", label: "SIRET", pattern: "^\\d{14}$", example: "55210055400021", primary: false },
      { key: "vat_intracom", label: "TVA intracommunautaire", pattern: "^FR[0-9]{11}$", example: "FR23392106162", primary: false },
    ],
  },
  IE: {
    label: "Revenue PAYE / PRSI Registration / ROS Sub-User",
    fields: [
      { key: "paye_registration_number", label: "Revenue PAYE Registration Number", pattern: "^[0-9A-Z]{6,12}$", example: "1234567", primary: true },
      { key: "prsi_registration_number", label: "PRSI Registration Number", pattern: "^[0-9A-Z]{6,12}$", example: "7654321", primary: false },
      { key: "ros_sub_user_reference", label: "ROS Sub-User Reference", pattern: "^[A-Za-z0-9._-]{3,64}$", example: "ZOIKO-IE-ROS-01", primary: false },
      { key: "eircode", label: "Eircode", pattern: "^[A-Z][0-9]{2}\\s?[A-Z0-9]{4}$", example: "D02 AF30", primary: false },
    ],
  },
  AU: {
    label: "ABN / ACN",
    fields: [
      { key: "abn", label: "ABN", pattern: "^\\d{2}\\s?\\d{3}\\s?\\d{3}\\s?\\d{3}$", example: "51 824 753 556", primary: true },
      { key: "acn", label: "ACN", pattern: "^\\d{3}\\s?\\d{3}\\s?\\d{3}$", example: "008 672 000", primary: false },
      { key: "bms_id", label: "STP software / BMS ID", pattern: "^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$", example: "SCT-PAY-2026", primary: false, complianceOnly: true },
      { key: "signatory_name", label: "Authorised signatory (STP finalisation)", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "K. Doyle", primary: false, complianceOnly: true },
      { key: "signatory_title", label: "Signatory title", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Payroll Manager", primary: false, complianceOnly: true },
      { key: "bas_cycle", label: "BAS reporting cycle (PAYG withholding)", pattern: "^(MONTHLY|QUARTERLY)$", example: "QUARTERLY", primary: false, complianceOnly: true, options: ["MONTHLY", "QUARTERLY"] },
      { key: "sg_charge_interest_rate_pct", label: "SG charge interest rate (% a year, for estimates)", pattern: "^\\d{1,2}(\\.\\d{1,4})?$", example: "10", primary: false, complianceOnly: true },
      ...["NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT"].map((state) => ({
        key: `payroll_tax_reg_${state.toLowerCase()}`, label: `${state} payroll tax registration number`,
        pattern: "^[A-Za-z0-9][A-Za-z0-9 /-]{2,29}$", example: "PT-1234567", primary: false, complianceOnly: true,
      })),
    ],
  },
  // Hong Kong — mirrors backend core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.HK
  // (the backend re-validates every write and stays authoritative).
  HK: {
    label: "BR Number / IRD Employer's File Number",
    fields: [
      { key: "br_number", label: "Business Registration Number", pattern: "^\\d{8}$", example: "12345678", primary: true },
      { key: "ird_employer_file_number", label: "IRD Employer's File Number", pattern: "^\\d[A-Z0-9]{2}-?\\d{6,8}$", example: "6A1-12345678", primary: false },
      { key: "empf_employer_account", label: "eMPF employer account number", pattern: "^[A-Za-z0-9-]{4,30}$", example: "ER-12345678", primary: false },
      { key: "mpf_scheme_name", label: "MPF scheme (trustee) the employer participates in", pattern: "^[A-Za-z0-9 .,'&()/-]{2,100}$", example: "Example MPF Master Trust", primary: false },
      { key: "empf_submission_channel", label: "eMPF submission channel", pattern: "^(EMPF_PLATFORM_MANUAL|NOT_CONFIGURED)$", example: "EMPF_PLATFORM_MANUAL", primary: false, options: ["EMPF_PLATFORM_MANUAL", "NOT_CONFIGURED"] },
      { key: "ird_filing_channel", label: "IRD employer's return filing channel", pattern: "^(IRD_ETAX_MANUAL|PAPER|NOT_CONFIGURED)$", example: "IRD_ETAX_MANUAL", primary: false, options: ["IRD_ETAX_MANUAL", "PAPER", "NOT_CONFIGURED"] },
      { key: "ec_insurance_policy_number", label: "Employees' Compensation insurance policy number", pattern: "^[A-Za-z0-9/-]{3,40}$", example: "EC-2026-000123", primary: false },
      { key: "ec_insurance_expiry", label: "Employees' Compensation insurance expiry (YYYY-MM-DD)", pattern: "^\\d{4}-\\d{2}-\\d{2}$", example: "2027-06-30", primary: false },
      { key: "pics_published", label: "Employment Personal Information Collection Statement issued", pattern: "^(YES|NO)$", example: "NO", primary: false, options: ["YES", "NO"] },
      { key: "bank_workflow_validated", label: "Salary bank-payment workflow validated", pattern: "^(YES|NO)$", example: "NO", primary: false, options: ["YES", "NO"] },
    ],
  },
  // Saudi Arabia — mirrors backend core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.SA
  // (schema only; live Saudi payroll stays gated until the release gates are
  // evidenced). CR = Commercial Registration; GOSI employer number; MHRSD
  // establishment number; Mudad ID for wage protection.
  SA: {
    label: "CR / GOSI Employer No. / MHRSD Establishment / Mudad ID",
    fields: [
      { key: "cr_number", label: "Commercial Registration (CR)", pattern: "^\\d{10}$", example: "1010123456", primary: true },
      { key: "gosi_employer_number", label: "GOSI Employer Number", pattern: "^\\d{6,10}$", example: "1234567", primary: false },
      { key: "mhrsd_establishment_number", label: "MHRSD Establishment Number", pattern: "^\\d{6,12}$", example: "12345678", primary: false },
      { key: "mudad_id", label: "Mudad ID", pattern: "^[A-Za-z0-9-]{8,30}$", example: "MUDAD-001234", primary: false },
    ],
  },
  // Netherlands — mirrors backend core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.NL
  // (schema only; live Dutch payroll stays gated until gates G1–G8 are evidenced).
  NL: {
    label: "KVK / RSIN / Loonheffingennummer",
    fields: [
      { key: "kvk_number", label: "KVK (Chamber of Commerce) number", pattern: "^\\d{8}$", example: "12345678", primary: true },
      { key: "rsin", label: "RSIN (legal-entity identification number)", pattern: "^\\d{9}$", example: "123456789", primary: false },
      { key: "loonheffingennummer", label: "Loonheffingennummer (payroll-tax number)", pattern: "^\\d{9}L\\d{2}$", example: "123456789L01", primary: false },
    ],
  },
  // South Africa ("ZA"; "SA" is Saudi Arabia) — mirrors backend
  // core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.ZA exactly. Schema only: ZA
  // stays out of registration until its release gates G1–G7 are signed.
  ZA: {
    label: "PAYE / UIF / SDL / COIDA / CIPC",
    fields: [
      { key: "paye_reference", label: "PAYE reference (SARS)", pattern: "^7\\d{9}$", example: "7123456789", primary: true },
      { key: "uif_reference", label: "UIF reference (Department of Employment and Labour)", pattern: "^U\\d{9}$", example: "U123456789", primary: false },
      { key: "sdl_reference", label: "SDL reference (SARS)", pattern: "^L\\d{9}$", example: "L123456789", primary: false },
      { key: "coida_reference", label: "COIDA registration number", pattern: "^[A-Za-z0-9 /.-]{6,30}$", example: "1234567/ABC", primary: false },
      { key: "cipc_number", label: "CIPC company registration number", pattern: "^\\d{4}/\\d{6}/\\d{2}$", example: "2026/123456/07", primary: false },
    ],
  },
  // Mexico — mirrors backend core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.MX
  // exactly. Offered at registration (owner decision 2026-11-11); onboarding
  // still needs MX_TENANT_ONBOARDING_ENABLED (mexico_dormancy).
  MX: {
    label: "RFC / Registro Patronal IMSS",
    fields: [
      { key: "rfc", label: "RFC (SAT taxpayer registry, legal entity)", pattern: "^[A-ZÑ&]{3}[0-9]{6}[A-Z0-9]{3}$", example: "ABC010101AB1", primary: true },
      { key: "registro_patronal", label: "Registro Patronal (IMSS employer registration)", pattern: "^[A-Z0-9]{11}$", example: "Y1234567101", primary: false },
    ],
  },
  // Poland (ZP-PL-ENG-001 Phase 0) — mirrors backend core/jurisdiction.py
  // JURISDICTION_TAX_SCHEMAS.PL exactly. Schema only: PL stays out of
  // registration until its release gates G1–G7 are signed.
  PL: {
    label: "NIP / REGON / KRS",
    fields: [
      { key: "nip", label: "NIP (tax identification number, 10 digits)", pattern: "^\\d{10}$", example: "1234563218", primary: true },
      { key: "regon", label: "REGON (statistical number, 9 or 14 digits)", pattern: "^(\\d{9}|\\d{14})$", example: "123456785", primary: false },
      { key: "krs", label: "KRS (National Court Register number, 10 digits)", pattern: "^\\d{10}$", example: "0000123456", primary: false },
    ],
  },
  // Malaysia (ZP-MY-ENG-001 Phase 0) — mirrors backend core/jurisdiction.py
  // JURISDICTION_TAX_SCHEMAS.MY exactly: EMPLOYER references only (employee
  // NRIC / TIN / EPF / SOCSO numbers are vault-only). Formats pending G1.
  MY: {
    label: "HASiL employer no. / EPF / PERKESO / HRD",
    fields: [
      { key: "hasil_employer_no", label: "HASiL employer number (E number)", pattern: "^[A-Za-z0-9 -]{6,20}$", example: "E 1234567890", primary: true },
      { key: "epf_employer_no", label: "EPF employer number", pattern: "^[A-Za-z0-9 -]{6,20}$", example: "012345678", primary: false },
      { key: "perkeso_employer_code", label: "PERKESO employer code", pattern: "^[A-Za-z0-9 -]{6,20}$", example: "A12345678B", primary: false },
      { key: "hrd_registration_no", label: "HRD Corp registration number", pattern: "^[A-Za-z0-9 -]{4,20}$", example: "123456789", primary: false },
    ],
  },
  // Belgium (ZP-BE-ENG-001 Phase 1) — mirrors backend core/jurisdiction.py
  // JURISDICTION_TAX_SCHEMAS.BE exactly. Schema only: BE stays out of
  // registration until its release gates G1–G7 are signed. Patterns are
  // permissive: format and check digits pending verification, gap G-16.
  BE: {
    label: "Enterprise number / ONSS number",
    fields: [
      { key: "enterprise_number", label: "Enterprise number (KBO/BCE)", pattern: "^[0-9][0-9. ]{8,13}$", example: "0123.456.789", primary: true },
      { key: "onss_employer_number", label: "ONSS/RSZ employer number", pattern: "^[0-9][0-9 /-]{4,15}$", example: "1234567-89", primary: false },
    ],
  },
  // United Arab Emirates (ZP-AE-ENG-001) — mirrors backend
  // core/jurisdiction.py JURISDICTION_TAX_SCHEMAS.AE exactly. Registration is
  // ordinary: it opens once an Active AE canonical pack with rates exists.
  AE: {
    label: "MOHRE establishment ID",
    fields: [
      { key: "mohre_establishment_id", label: "MOHRE establishment ID", pattern: "^[A-Za-z0-9][A-Za-z0-9 /-]{2,19}$", example: "1234567", primary: true },
      { key: "gpssa_employer_number", label: "GPSSA employer registration number", pattern: "^[A-Za-z0-9][A-Za-z0-9 /-]{2,19}$", example: "123456", primary: false },
    ],
  },
  // Spain (ZP-ES-ENG-001) — mirrors backend core/jurisdiction.py
  // JURISDICTION_TAX_SCHEMAS.ES exactly.
  ES: {
    label: "NIF",
    fields: [
      { key: "nif", label: "NIF (employer tax ID)", pattern: "^[A-Za-z0-9]{9}$", example: "B12345678", primary: true },
      { key: "ccc", label: "CCC (Social Security contribution account)", pattern: "^[0-9][0-9 /-]{8,19}$", example: "28123456789", primary: false },
    ],
  },
  // Added 2026-12-31: these 15 countries were missing, so Edit organization and Company Compliance had no place for
  // the numbers their reports ask for. test_frontend_tax_fields_mirror_the_backend fails when the two lists differ.
  BB: {
    label: "TAMIS TIN / NIS Number",
    fields: [
      { key: "tamis_tin", label: "TAMIS TIN", pattern: "^\\d{9,13}$", example: "1234567890123", primary: true },
      { key: "nis_number", label: "NIS Number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "NIS-1234567", primary: false },
    ],
  },
  KY: {
    label: "Pension employer number",
    fields: [
      { key: "nib_employer_number", label: "Pension employer number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "NIB-000123", primary: true },
      { key: "pension_plan_name", label: "Pension plan name", pattern: "^[^<>{}\\r\\n]{2,100}$", example: "Cayman Islands Retirement Plan", primary: false, complianceOnly: true },
      { key: "ky_pension_waiting_months", label: "Months before a work-permit holder joins the pension plan", pattern: "^\\d{1,2}$", example: "9", primary: false, complianceOnly: true },
    ],
  },
  DO: {
    label: "RNC (Registro Nacional del Contribuyente)",
    fields: [
      { key: "rnc", label: "RNC", pattern: "^\\d{1,3}-?\\d{2}-?\\d{5}-?\\d{1,2}$|^\\d{9,11}$", example: "1-01-12345-6", primary: true },
      { key: "tss_employer_number", label: "TSS employer registration number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "TSS-000123", primary: false, complianceOnly: true },
    ],
  },
  GY: {
    label: "GRA TIN / NIS Number",
    fields: [
      { key: "gra_tin", label: "GRA TIN", pattern: "^\\d{7,10}$", example: "1234567", primary: true },
      { key: "nis_number", label: "NIS Number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "NIS-1234567", primary: false },
    ],
  },
  JM: {
    label: "TRN (Taxpayer Registration Number)",
    fields: [
      { key: "trn", label: "TRN", pattern: "^\\d{9}$", example: "123456789", primary: true },
      { key: "nht_employer_number", label: "NHT employer number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "NHT-000123", primary: false, complianceOnly: true },
    ],
  },
  BS: {
    label: "NIB Employer Number",
    fields: [
      { key: "nib_employer_number", label: "NIB Employer Number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "NIB-000123", primary: true },
    ],
  },
  TT: {
    label: "BIR File Number / NIBTT Employer Number",
    fields: [
      { key: "bir_file_number", label: "BIR File Number", pattern: "^\\d{9,10}$", example: "1234567890", primary: true },
      { key: "nibtt_employer_number", label: "NIBTT Employer Number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "NIBTT-000123", primary: false },
    ],
  },
  PR: {
    label: "Hacienda Employer Identification Number (EIN) / SUTA Account",
    fields: [
      { key: "hacienda_ein", label: "Hacienda Employer Identification Number", pattern: "^\\d{9}$", example: "660123456", primary: true },
      { key: "dtrh_suta_account", label: "DTRH SUTA Account Number", pattern: "^[A-Za-z0-9-]{4,20}$", example: "SUTA-000123", primary: false },
    ],
  },
  SE: {
    label: "Organisation number / Tax account",
    fields: [
      { key: "employer_org_number", label: "Employer organisation number (organisationsnummer)", pattern: "^\\d{6}-?\\d{4}$", example: "556123-4567", primary: true },
      { key: "tax_account_reference", label: "Skatteverket tax account reference", pattern: "^[0-9A-Z-]{4,30}$", example: "5561234567-0001", primary: false },
    ],
  },
  IT: {
    label: "Codice fiscale / Partita IVA / Matricola INPS / PAT INAIL",
    fields: [
      { key: "codice_fiscale", label: "Codice fiscale (employer)", pattern: "^(\\d{11}|[A-Z0-9]{16})$", example: "01234567890", primary: true },
      { key: "partita_iva", label: "Partita IVA", pattern: "^\\d{11}$", example: "01234567890", primary: false },
      { key: "matricola_inps", label: "Matricola INPS", pattern: "^\\d{10}$", example: "1234567890", primary: false },
      { key: "pat_inail", label: "PAT INAIL", pattern: "^\\d{8}(\\d{2})?$", example: "12345678", primary: false },
    ],
  },
  SG: {
    label: "UEN / CPF Submission Number (CSN)",
    fields: [
      { key: "uen", label: "UEN", pattern: "^(\\d{8}[A-Z]|\\d{9}[A-Z]|[TSR]\\d{2}[A-Z]{2}\\d{4}[A-Z])$", example: "201912345K", primary: true },
      { key: "cpf_submission_number", label: "CPF Submission Number (CSN)", pattern: "^[A-Z0-9]{9,10}-?[A-Z]{3}-?\\d{2}$", example: "201912345KPTE01", primary: false },
      { key: "cpf_ezpay_method", label: "CPF EZPay submission method", pattern: "^(FILE_UPLOAD|ONLINE_FORM)$", example: "FILE_UPLOAD", primary: false, complianceOnly: true, options: ["FILE_UPLOAD", "ONLINE_FORM"] },
      { key: "cpf_payment_method", label: "CPF payment method", pattern: "^(DIRECT_DEBIT|PAYNOW|OTHER)$", example: "DIRECT_DEBIT", primary: false, complianceOnly: true, options: ["DIRECT_DEBIT", "PAYNOW", "OTHER"] },
      { key: "ais_status", label: "IRAS AIS participation", pattern: "^(PARTICIPANT|NOT_PARTICIPATING)$", example: "PARTICIPANT", primary: false, complianceOnly: true, options: ["PARTICIPANT", "NOT_PARTICIPATING"] },
      { key: "ais_submission_mode", label: "IRAS AIS submission mode", pattern: "^(EXPORT_ONLY|DIRECT_API)$", example: "EXPORT_ONLY", primary: false, complianceOnly: true, options: ["EXPORT_ONLY", "DIRECT_API"] },
      { key: "corppass_authorised", label: "Corppass authorisation for AIS in place", pattern: "^(YES|NO)$", example: "YES", primary: false, complianceOnly: true, options: ["YES", "NO"] },
      { key: "annual_reporting_owner", label: "Annual IRAS reporting owner", pattern: "^[A-Za-z0-9 .,'@&()/-]{2,100}$", example: "Finance Manager", primary: false, complianceOnly: true },
      { key: "employs_foreign_workers", label: "Employs EP / S Pass / Work Permit holders", pattern: "^(YES|NO)$", example: "NO", primary: false, complianceOnly: true, options: ["YES", "NO"] },
      { key: "mom_sector", label: "MOM Work Permit sector", pattern: "^(SERVICES|MANUFACTURING|CONSTRUCTION|PROCESS|MARINE_SHIPYARD|NOT_APPLICABLE)$", example: "SERVICES", primary: false, complianceOnly: true, options: ["SERVICES", "MANUFACTURING", "CONSTRUCTION", "PROCESS", "MARINE_SHIPYARD", "NOT_APPLICABLE"] },
      { key: "mom_levy_payment", label: "MOM levy payment method", pattern: "^(GIRO|PAYNOW_QR|NOT_APPLICABLE)$", example: "GIRO", primary: false, complianceOnly: true, options: ["GIRO", "PAYNOW_QR", "NOT_APPLICABLE"] },
      { key: "pwm_applicable", label: "Progressive Wage Model applies to some employees", pattern: "^(YES|NO)$", example: "NO", primary: false, complianceOnly: true, options: ["YES", "NO"] },
      { key: "sdl_payment_route", label: "SDL payment route", pattern: "^(CPF_EZPAY|OTHER)$", example: "CPF_EZPAY", primary: false, complianceOnly: true, options: ["CPF_EZPAY", "OTHER"] },
      { key: "bank_workflow_validated", label: "Salary bank-payment workflow validated", pattern: "^(YES|NO)$", example: "NO", primary: false, complianceOnly: true, options: ["YES", "NO"] },
      { key: "pdpa_controls_approved", label: "PDPA / NRIC handling controls approved", pattern: "^(YES|NO)$", example: "NO", primary: false, complianceOnly: true, options: ["YES", "NO"] },
    ],
  },
  CH: {
    label: "UID / AHV Employer Number",
    fields: [
      { key: "uid", label: "UID (Switzerland business identification number)", pattern: "^CHE-\\d{3}\\.\\d{3}\\.\\d{3}$", example: "CHE-123.456.789", primary: true },
      { key: "ahv_employer_number", label: "AHV employer number (compensation office)", pattern: "^\\d{7,12}$", example: "1234567", primary: false },
      { key: "compensation_office", label: "Compensation office (Ausgleichskasse)", pattern: "^[A-Za-z][A-Za-z0-9 ,.'&()-]{1,98}$", example: "SVA Aargau", primary: false, complianceOnly: true },
    ],
  },
  BR: {
    label: "CNPJ / CNAE",
    fields: [
      { key: "cnpj", label: "CNPJ (legal-entity registry number)", pattern: "^[0-9A-Z]{12}[0-9]{2}$", example: "11222333000181", primary: true },
      { key: "cnae", label: "CNAE (principal economic activity)", pattern: "^\\d{7}$", example: "6201501", primary: false },
    ],
  },
  JP: {
    label: "Corporate Number / Labour Insurance Number",
    fields: [
      { key: "corporate_number", label: "Corporate Number (NTA, 13 digits)", pattern: "^\\d{13}$", example: "1234567890123", primary: true },
      { key: "labour_insurance_number", label: "Labour insurance number (14 digits)", pattern: "^\\d{14}$", example: "13101234567000", primary: false },
    ],
  },
  NZ: {
    label: "NZBN",
    fields: [
      { key: "nzbn", label: "NZBN (New Zealand Business Number, 13 digits)", pattern: "^\\d{13}$", example: "9429041234567", primary: true },
    ],
  },
};

const COUNTRY_NAME_TO_CODE = {
  "canada": "CA",
  "barbados": "BB",
  "cayman islands": "KY",
  "dominican republic": "DO",
  "guyana": "GY",
  "jamaica": "JM",
  "bahamas": "BS",
  "the bahamas": "BS",
  "trinidad and tobago": "TT",
  "trinidad & tobago": "TT",
  "puerto rico": "PR",
  "sweden": "SE",
  "italy": "IT",
  "italia": "IT",
  "singapore": "SG",
  "switzerland": "CH",
  "swiss confederation": "CH",
  "brazil": "BR",
  "brasil": "BR",
  "república federativa do brasil": "BR",
  "republica federativa do brasil": "BR",
  "japan": "JP",
  "nippon": "JP",
  "nihon": "JP",
  "new zealand": "NZ",
  "newzealand": "NZ",
  "aotearoa": "NZ",
  "aotearoa new zealand": "NZ",
  india: "IN",
  "united states": "US",
  usa: "US",
  "united kingdom": "UK",
  uk: "UK",
  germany: "DE",
  australia: "AU",
  "hong kong": "HK",
  france: "FR",
  ireland: "IE",
  "saudi arabia": "SA",
  saudi: "SA",
  ksa: "SA",
  netherlands: "NL",
  "the netherlands": "NL",
  // South Africa — never "sa", which is Saudi Arabia's code here.
  "south africa": "ZA",
  rsa: "ZA",
  mexico: "MX",
  "méxico": "MX",
  "estados unidos mexicanos": "MX",
  // Poland — never the bare "pl" (that is the paid-leave attendance code);
  // the code "PL" itself resolves through JURISDICTION_TAX_SCHEMAS above.
  poland: "PL",
  polska: "PL",
  "rzeczpospolita polska": "PL",
  "republic of poland": "PL",
  pol: "PL",
  // Malaysia — never the bare "my" (an ordinary English word); the code "MY"
  // itself resolves through JURISDICTION_TAX_SCHEMAS above.
  malaysia: "MY",
  mys: "MY",
  "persekutuan malaysia": "MY",
  "federation of malaysia": "MY",
  // Belgium — never the bare "be" (also a Swiss canton); the code "BE" itself
  // resolves through JURISDICTION_TAX_SCHEMAS above.
  belgium: "BE",
  belgique: "BE",
  "belgië": "BE",
  belgie: "BE",
  belgien: "BE",
  "kingdom of belgium": "BE",
  "royaume de belgique": "BE",
  "koninkrijk belgië": "BE",
  bel: "BE",
  // United Arab Emirates — never the bare "ae"; the code "AE" itself resolves
  // through JURISDICTION_TAX_SCHEMAS above.
  "united arab emirates": "AE",
  "the united arab emirates": "AE",
  uae: "AE",
  "u.a.e.": "AE",
  "u.a.e": "AE",
  "the uae": "AE",
  emirates: "AE",
  // Spain — never the bare "es" (also a Brazilian state code).
  spain: "ES",
  "españa": "ES",
  espana: "ES",
  "kingdom of spain": "ES",
  "reino de españa": "ES",
};

const CODE_TO_COUNTRY_NAME = {
  CA: "Canada",
  BB: "Barbados",
  KY: "Cayman Islands",
  DO: "Dominican Republic",
  GY: "Guyana",
  JM: "Jamaica",
  BS: "Bahamas",
  TT: "Trinidad and Tobago",
  PR: "Puerto Rico",
  SE: "Sweden",
  IT: "Italy",
  SG: "Singapore",
  CH: "Switzerland",
  BR: "Brazil",
  JP: "Japan",
  NZ: "New Zealand",
  IN: "India",
  US: "United States",
  UK: "United Kingdom",
  DE: "Germany",
  AU: "Australia",
  HK: "Hong Kong",
  FR: "France",
  IE: "Ireland",
  SA: "Saudi Arabia",
  NL: "Netherlands",
  ZA: "South Africa",
  MX: "Mexico",
  PL: "Poland",
  MY: "Malaysia",
  BE: "Belgium",
  AE: "United Arab Emirates",
  ES: "Spain",
};

export function getJurisdictionCode(country) {
  if (!country) return "";
  const value = String(country).trim();
  const upper = value.toUpperCase();
  if (JURISDICTION_TAX_SCHEMAS[upper]) return upper;
  return COUNTRY_NAME_TO_CODE[value.toLowerCase()] || "";
}

export function getJurisdictionTaxSchema(country) {
  const code = getJurisdictionCode(country);
  return code ? JURISDICTION_TAX_SCHEMAS[code] : null;
}

export function getJurisdictionTaxFields(country) {
  const schema = getJurisdictionTaxSchema(country);
  return schema ? schema.fields : [];
}

// The registration IDs only — without Company-Compliance-only settings (e.g.
// India's TDS signatory). Used by sign-up, new-organisation and org-profile views.
export function getRegistrationTaxFields(country) {
  return getJurisdictionTaxFields(country).filter((f) => !f.complianceOnly);
}

export function getCountryNameFromJurisdictionCode(code) {
  if (!code) return "";
  return CODE_TO_COUNTRY_NAME[String(code).toUpperCase()] || "";
}

export function isJurisdictionTaxValueValid(field, value) {
  if (!value) return true; // optional — blank always passes
  try {
    return new RegExp(field.pattern).test(String(value).trim());
  } catch {
    return true; // never block submission on a malformed pattern
  }
}

// Returns [{ key, field, message }] for every value that fails its pattern.
export function validateJurisdictionTaxIds(country, values) {
  const fields = getJurisdictionTaxFields(country);
  const errors = [];
  if (!fields.length || !values) return errors;
  for (const field of fields) {
    const value = values[field.key];
    if (!value) continue;
    if (!isJurisdictionTaxValueValid(field, value)) {
      errors.push({
        key: field.key,
        field,
        message: `${field.label} is not in a valid format (e.g. ${field.example}).`,
      });
    }
  }
  return errors;
}

// Best-effort extraction of the primary identifier (mirrors the backend's
// primary_tax_value) so the legacy single tax_no payload field stays filled.
export function primaryTaxValue(country, values) {
  const fields = getJurisdictionTaxFields(country);
  if (!fields.length || !values) return "";
  const primary = fields.find((f) => f.primary) || fields[0];
  if (values[primary.key]) return String(values[primary.key]).trim();
  for (const f of fields) {
    if (f.complianceOnly) continue;   // a form setting is never the tax number
    if (values[f.key]) return String(values[f.key]).trim();
  }
  return "";
}
