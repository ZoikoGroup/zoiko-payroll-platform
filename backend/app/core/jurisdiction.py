"""
core/jurisdiction.py
--------------------
Single source of truth for jurisdiction-aware business registration and tax
identification fields. Used by:

  - Auth registration (app/modules/auth/service.py)  → validates + persists
    the tax IDs submitted on the Register Page.
  - Company Compliance sync (app/modules/payroll/service.py) → backfills /
    overrides tax IDs on the Compliance Details row without duplicating them.
  - The API schema endpoint (app/modules/organizations/router.py) → lets the
    frontend render the exact same fields/patterns without hardcoding.

Every supported jurisdiction declares a small set of tax/registration
identifiers. The "primary" identifier (primary=True) is the one mirrored into
the legacy Organization.tax_no / CompanyComplianceDetails.tax_no columns so
existing payroll footers / reports keep working unchanged.
"""

from typing import Optional

# Countries available on the public registration forms. Mirrors the frontend
# dropdown (frontend/src/utils/registrationRegions.js). Both registration
# flows gate on this allow-list: /auth/register (production, additionally
# requires an Active canonical compliance pack) and /auth/register-trial
# (30-day evaluation, no compliance-pack requirement).
REGISTRATION_COUNTRIES = [
    "India",
    "Germany",
    "Canada",
    "United States",
    "United Kingdom",
    "Australia",
    # Caribbean production jurisdictions (Wave A + adjacent T1), added
    # 2026-09-21 — each has its own JURISDICTION_TAX_SCHEMAS entry below
    # and a dedicated engine/countries/*.py calculator wired into
    # engine/standard.py's _COUNTRY_CALC. The ~25 other Caribbean
    # jurisdictions (Coming Soon) are deliberately NOT listed here — see
    # app/core/caribbean_regions.py, which is the master for those and is
    # never consulted by registration/onboarding.
    "Barbados",
    "Cayman Islands",
    "Dominican Republic",
    "Guyana",
    "Jamaica",
    "Bahamas",
    "Trinidad and Tobago",
    # Puerto Rico (2026-09-23) — dual-jurisdiction (local Hacienda + an
    # independently-computed federal-equivalent layer), architecturally a
    # sibling of the 7 Caribbean entries above, not a US-dependent variant.
    # See engine/countries/puerto_rico.py's own module docstring.
    "Puerto Rico",
    # France (2026-09-24, ZP-FR-ENG-001) — Europe expansion, launch slot #10,
    # metropolitan private-sector wedge. SIREN/SIRET establishment-aware
    # collection keys; engine/countries/france.py wired into _COUNTRY_CALC.
    "France",
    "Ireland",
    # Sweden (ZP-SE-ENG-001) — effective-dated country package, priority
    # market #24. Applicability-first resolution (tax status → tax table/
    # column → social insurance → age cohort → payment date → income type →
    # CBA/plan → reporting period) in engine/countries/sweden.py; Draft packs
    # SE-PAYROLL-2026/2027 seeded by scripts/seed_sweden_canonical_packs.py. Production
    # registration still requires an Active canonical compliance pack, which
    # in turn requires the §16/§37 readiness gates (evidence, certification,
    # four-eyes) — adding the name here never activates Sweden by itself.
    "Sweden",
    # Owner decision 2026-10-29: every configured payroll country is offered
    # at registration. Listing a country here still never opens it by
    # itself — onboarding also needs its registry row AVAILABLE and an
    # Active canonical pack (get_jurisdiction_onboarding_block_reason).
    "Brazil",
    "Hong Kong",
    "Italy",
    "Netherlands",
    "Saudi Arabia",
    "Singapore",
    "Switzerland",
    # Mexico — owner decision 2026-11-11, same gate bypass as above: packs
    # Active and the registry AVAILABLE on the configured database. Onboarding
    # still also needs MX_TENANT_ONBOARDING_ENABLED (mexico_dormancy).
    "Mexico",
    # United Arab Emirates (ZP-AE-ENG-001, docs/uae). Registration opens only
    # once an Active AE canonical pack with rates exists (same as Jamaica).
    "United Arab Emirates",
    # Spain (ZP-ES-ENG-001, docs/spain). Registration opens only once an Active
    # ES canonical pack with rates exists (same as Jamaica / United Arab Emirates).
    "Spain",
    # Gate removal (owner decision 2026-11-25): no dormancy, registry readiness,
    # sign-off or evidence gates. Like Spain, registration opens once an Active
    # canonical pack with rates exists (and no PLANNED registry row blocks it).
    "Japan",
    "New Zealand",
    "Poland",
    "Malaysia",
    "South Africa",
    "Belgium",
]

# Keyed by the 2-letter code the rest of the payroll module uses
# ("IN"/"US"/"UK"/"DE"/"AU"). Matches REGISTRATION_COUNTRIES / payroll
# COMPLIANCE_COUNTRIES so a country name and a code always resolve the same.
JURISDICTION_TAX_SCHEMAS = {
    "IN": {
        "label": "GSTIN / PAN / CIN",
        "currency": "INR",
        "fields": [
            {
                "key": "gstin",
                "label": "GSTIN",
                "pattern": r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$",
                "example": "36AAACI1234F1Z9",
                "primary": True,
            },
            {
                "key": "pan",
                "label": "PAN",
                "pattern": r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$",
                "example": "AAACI1234F",
                "primary": False,
            },
            {
                "key": "cin",
                "label": "CIN",
                "pattern": r"^[L|U][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$",
                "example": "U72200TG2020PTC123456",
                "primary": False,
            },
            # TAN — the Tax Deduction Account Number every salary TDS form
            # (Forms 122-138) prints. Optional, like every ID above.
            {
                "key": "tan",
                "label": "TAN",
                "pattern": r"^[A-Z]{4}[0-9]{5}[A-Z]$",
                "example": "BLRA12345B",
                "primary": False,
            },
            # Salary TDS form settings (sample-PDF Phase 2, 2026-12-18): who signs
            # the forms, where, the CIT (TDS) address and the deductor category.
            # All optional and blank until entered — nothing requires them and no
            # form refuses without them. compliance_only: kept off sign-up and
            # never used as the organisation's main tax number. Free-text
            # patterns refuse only markup characters, so normal punctuation in a
            # name or address never stops the Company Compliance form saving.
            {
                "key": "signatory_name",
                "label": "Authorised signatory (person responsible for TDS)",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "A. Kumar",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_designation",
                "label": "Signatory designation",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Manager - Payroll",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_place",
                "label": "Place of signing",
                "pattern": r"^[^<>{}\r\n]{2,60}$",
                "example": "Hyderabad",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "cit_tds_address",
                "label": "CIT (TDS) address",
                "pattern": r"^[^<>{}\r\n]{5,300}$",
                "example": "Commissioner of Income-tax (TDS), Aayakar Bhavan, Hyderabad - 500004",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "deductor_category",
                "label": "Category of deductor",
                "pattern": r"^(COMPANY_NON_GOVERNMENT|GOVERNMENT|FIRM|INDIVIDUAL_HUF|OTHERS)$",
                "example": "COMPANY_NON_GOVERNMENT",
                "primary": False,
                "compliance_only": True,
                "options": ["COMPANY_NON_GOVERNMENT", "GOVERNMENT", "FIRM", "INDIVIDUAL_HUF", "OTHERS"],
            },
        ],
    },
    "US": {
        "label": "EIN / State Tax ID",
        "currency": "USD",
        "fields": [
            {
                "key": "ein",
                "label": "EIN",
                "pattern": r"^\d{2}-\d{7}$",
                "example": "84-1234567",
                "primary": True,
            },
            {
                "key": "state_tax_id",
                "label": "State Tax ID",
                "pattern": r"^\d{2,15}$",
                "example": "123456789",
                "primary": False,
            },
            # US reports P1 (2026-12-24): optional, used only by the US statutory reports (941 / Schedule B / 940 /
            # state and local returns / W-3). A missing value stops only the report that needs it.
            {
                "key": "signatory_name",
                "label": "Authorised signatory (941 / 940 / W-3)",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "K. Doyle",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_title",
                "label": "Signatory title",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Payroll Manager",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "deposit_schedule",
                "label": "Federal deposit schedule (941 taxes)",
                "pattern": r"^(MONTHLY|SEMIWEEKLY)$",
                "example": "SEMIWEEKLY",
                "primary": False,
                "compliance_only": True,
                "options": ["MONTHLY", "SEMIWEEKLY"],
            },
            {
                "key": "form_944_notice_date",
                "label": "IRS notice to file Form 944 (date, blank = files 941)",
                "pattern": r"^\d{4}-\d{2}-\d{2}$",
                "example": "2026-01-15",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "agricultural_employer",
                "label": "Agricultural employer (Form 943)",
                "pattern": r"^(YES|NO)$",
                "example": "NO",
                "primary": False,
                "compliance_only": True,
                "options": ["YES", "NO"],
            },
            {
                "key": "state_wh_deposit_frequency",
                "label": "State withholding deposit frequency",
                "pattern": r"^(MONTHLY|QUARTERLY|SEMIMONTHLY|SEMIWEEKLY)$",
                "example": "MONTHLY",
                "primary": False,
                "compliance_only": True,
                "options": ["MONTHLY", "QUARTERLY", "SEMIMONTHLY", "SEMIWEEKLY"],
            },
            {
                "key": "other_state_wh_accounts",
                "label": "Other states' withholding accounts (e.g. NY=12345678; NJ=987654321)",
                "pattern": r"^\s*[A-Z]{2}\s*=\s*[A-Za-z0-9-]{2,20}(\s*;\s*[A-Z]{2}\s*=\s*[A-Za-z0-9-]{2,20})*\s*;?\s*$",
                "example": "NY=12345678; NJ=987654321",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "pa_uc_account",
                "label": "Pennsylvania UC account number",
                "pattern": r"^[0-9]{2,3}-?[0-9]{3}-?[0-9]{1,2}$|^[0-9]{7,8}$",
                "example": "123-456-7",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "local_psd_code",
                "label": "Work-location PSD code (Pennsylvania Act 32)",
                "pattern": r"^\d{6}$",
                "example": "461301",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "local_tax_collector",
                "label": "Local tax collector (Act 32)",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Keystone Collections Group",
                "primary": False,
                "compliance_only": True,
            },
        ],
    },
    "UK": {
        "label": "Company Registration Number (CRN) / VAT / PAYE / Accounts Office",
        "currency": "GBP",
        "fields": [
            {
                "key": "crn",
                "label": "Company Registration Number (CRN)",
                "pattern": r"^[0-9]{8}$|^[A-Z]{2}[0-9]{6}$",
                "example": "12345678",
                "primary": True,
            },
            {
                "key": "vat_number",
                "label": "VAT Number",
                "pattern": r"^\s*(GB\s*)?[0-9]{3}\s?[0-9]{4}\s?[0-9]{2}\s*$",
                "example": "GB 123 4567 89",
                "primary": False,
            },
            {
                "key": "paye_reference",
                "label": "Employer PAYE Reference",
                "pattern": r"^\d{3}/[A-Za-z0-9]{1,10}$",
                "example": "123/AB45678",
                "primary": False,
            },
            {
                "key": "accounts_office_reference",
                "label": "Accounts Office Reference",
                "pattern": r"^\d{3}[Pp][A-Za-z]\d{7}[A-Za-z0-9]$",
                "example": "123PX00012345",
                "primary": False,
            },
            # P45 employer's declaration (optional; blank prints "—").
            {
                "key": "signatory_name",
                "label": "Authorised signatory (P45 declaration)",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "M. Hargreaves",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_title",
                "label": "Signatory title",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Payroll Manager",
                "primary": False,
                "compliance_only": True,
            },
        ],
    },
    # Canada: every ID optional (a missing one never blocks sign-up or payroll;
    # only the report that prints it refuses, with the fix path). The CRA
    # payroll program account (RP) is what T4 / PD7A / ROE carry; the Revenu
    # Quebec identification number (10 digits + RS + 4) is what RL-1 carries.
    "CA": {
        "label": "Business Number (BN) / Payroll account (RP) / Revenu Québec ID",
        "currency": "CAD",
        "fields": [
            {
                "key": "bn",
                "label": "Business Number (BN)",
                "pattern": r"^\d{9}$",
                "example": "123456789",
                "primary": True,
            },
            {
                "key": "payroll_account",
                "label": "CRA payroll program account (RP)",
                "pattern": r"^(\d{9})?RP\d{4}$",
                "example": "123456789RP0001",
                "primary": False,
            },
            {
                "key": "rq_id",
                "label": "Revenu Québec identification number",
                "pattern": r"^\d{10}RS\d{4}$",
                "example": "1234567890RS0001",
                "primary": False,
            },
            {
                "key": "neq",
                "label": "Québec enterprise number (NEQ)",
                "pattern": r"^\d{10}$",
                "example": "1234567890",
                "primary": False,
            },
            {
                "key": "signatory_name",
                "label": "Authorised signatory (certifies the slips)",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "A. Tremblay",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_title",
                "label": "Signatory title",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Payroll Manager",
                "primary": False,
                "compliance_only": True,
            },
        ],
    },
    # Steuernummer first and the only required ID: it is what German payroll
    # files wage tax under (Lohnsteuer-Anmeldung to the Finanzamt). The
    # USt-IdNr. is a VAT ID many employers do not have (non-profits, small
    # businesses exempt from VAT) and HRB exists only for GmbH / AG, so both
    # are optional. The Steuernummer takes every state's layout (2-5 digit
    # groups separated by "/" or a space, e.g. BW 93815/08152, BY
    # 181/815/08155, HE 013 815 08153, NW 133/8150/8159, RP 22/815/0815/4)
    # and the 13-digit ELSTER form: 10-13 digits in all.
    "DE": {
        "label": "Steuernummer / USt-IdNr. / HRB",
        "currency": "EUR",
        "fields": [
            {
                "key": "steuernummer",
                "label": "Steuernummer",
                "pattern": r"^(?=(?:\D*\d){10,13}\D*$)\d+(?:[/ ]\d+)*$",
                "example": "143/123/45678",
                "primary": True,
                "required": True,
            },
            {
                "key": "ust_idnr",
                "label": "USt-IdNr.",
                "pattern": r"^DE[0-9]{9}$",
                "example": "DE312345678",
                "primary": False,
            },
            {
                "key": "hrb",
                "label": "HRB",
                "pattern": r"^HRB\s?[0-9]{1,6}$",
                "example": "HRB 123456",
                "primary": False,
            },
        ],
    },
    "AU": {
        "label": "ABN / ACN",
        "currency": "AUD",
        "fields": [
            {
                "key": "abn",
                "label": "ABN",
                "pattern": r"^\d{2}\s?\d{3}\s?\d{3}\s?\d{3}$",
                "example": "51 824 753 556",
                "primary": True,
            },
            {
                "key": "acn",
                "label": "ACN",
                "pattern": r"^\d{3}\s?\d{3}\s?\d{3}$",
                "example": "008 672 000",
                "primary": False,
            },
            # Australia reports P1 (2026-12-24): the payroll software's STP identifier, printed on every STP
            # Pay Event, Update Event and Finalisation; the signatory declares the STP Finalisation.
            {
                "key": "bms_id",
                "label": "STP software / BMS ID",
                "pattern": r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$",
                "example": "SCT-PAY-2026",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_name",
                "label": "Authorised signatory (STP finalisation)",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "K. Doyle",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "signatory_title",
                "label": "Signatory title",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Payroll Manager",
                "primary": False,
                "compliance_only": True,
            },
            # Australia reports P2 (2026-12-24): how often the BAS reports PAYG withholding (W1/W2), and the
            # payroll-tax registration number in each state the employer is registered in.
            {
                "key": "bas_cycle",
                "label": "BAS reporting cycle (PAYG withholding)",
                "pattern": r"^(MONTHLY|QUARTERLY)$",
                "example": "QUARTERLY",
                "primary": False,
                "compliance_only": True,
                "options": ["MONTHLY", "QUARTERLY"],
            },
            # Australia reports P3 (2026-12-24): the yearly interest rate used to estimate notional earnings on late
            # super in the SG charge exceptions report (the ATO publishes the rate; it is not assumed here).
            {
                "key": "sg_charge_interest_rate_pct",
                "label": "SG charge interest rate (% a year, for estimates)",
                "pattern": r"^\d{1,2}(\.\d{1,4})?$",
                "example": "10",
                "primary": False,
                "compliance_only": True,
            },
            *[
                {
                    "key": f"payroll_tax_reg_{state.lower()}",
                    "label": f"{state} payroll tax registration number",
                    "pattern": r"^[A-Za-z0-9][A-Za-z0-9 /-]{2,29}$",
                    "example": "PT-1234567",
                    "primary": False,
                    "compliance_only": True,
                }
                for state in ("NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT")
            ],
        ],
    },
    # ── Caribbean production jurisdictions (2026-09-21) ──────────────────
    # Digit-count patterns below follow each country's own engineering
    # spec (ZP-BB/KY/DO/GY/JM/BS/TT-ENG-001) where it states a length;
    # where the spec explicitly says the exact issuing form/identifier is
    # still unresolved (e.g. Barbados's "acquire the currently issued form
    # instead of hard-coding a form number"), the pattern is deliberately
    # lenient rather than guessing a stricter format that could reject a
    # real, valid ID.
    "BB": {
        "label": "TAMIS TIN / NIS Number",
        "currency": "BBD",
        "fields": [
            {
                "key": "tamis_tin",
                "label": "TAMIS TIN",
                "pattern": r"^\d{9,13}$",
                "example": "1234567890123",
                "primary": True,
            },
            {
                "key": "nis_number",
                "label": "NIS Number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "NIS-1234567",
                "primary": False,
            },
        ],
    },
    "KY": {
        # Caribbean reports P1 (2026-12-27): Cayman has no NIB; the key stays so stored values keep working,
        # the label says what it is (the employer's number with its pension plan).
        "label": "Pension employer number",
        "currency": "KYD",
        "fields": [
            {
                "key": "nib_employer_number",
                "label": "Pension employer number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "NIB-000123",
                "primary": True,
            },
            {
                "key": "pension_plan_name",
                "label": "Pension plan name",
                "pattern": r"^[^<>{}\r\n]{2,100}$",
                "example": "Cayman Islands Retirement Plan",
                "primary": False,
                "compliance_only": True,
            },
            {
                "key": "ky_pension_waiting_months",
                "label": "Months before a work-permit holder joins the pension plan",
                "pattern": r"^\d{1,2}$",
                "example": "9",
                "primary": False,
                "compliance_only": True,
            },
        ],
    },
    "DO": {
        "label": "RNC (Registro Nacional del Contribuyente)",
        "currency": "DOP",
        "fields": [
            {
                "key": "rnc",
                "label": "RNC",
                "pattern": r"^\d{1,3}-?\d{2}-?\d{5}-?\d{1,2}$|^\d{9,11}$",
                "example": "1-01-12345-6",
                "primary": True,
            },
            # Caribbean reports P1 (2026-12-27): the employer's TSS registration, shown on the TSS reports.
            {
                "key": "tss_employer_number",
                "label": "TSS employer registration number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "TSS-000123",
                "primary": False,
                "compliance_only": True,
            },
        ],
    },
    "GY": {
        "label": "GRA TIN / NIS Number",
        "currency": "GYD",
        "fields": [
            {
                "key": "gra_tin",
                "label": "GRA TIN",
                "pattern": r"^\d{7,10}$",
                "example": "1234567",
                "primary": True,
            },
            {
                "key": "nis_number",
                "label": "NIS Number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "NIS-1234567",
                "primary": False,
            },
        ],
    },
    "JM": {
        "label": "TRN (Taxpayer Registration Number)",
        "currency": "JMD",
        "fields": [
            {
                "key": "trn",
                "label": "TRN",
                "pattern": r"^\d{9}$",
                "example": "123456789",
                "primary": True,
            },
            # Caribbean reports 2 P1 (2026-12-28): the employer's NHT registration, shown on the NHT report.
            {
                "key": "nht_employer_number",
                "label": "NHT employer number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "NHT-000123",
                "primary": False,
                "compliance_only": True,
            },
        ],
    },
    "BS": {
        "label": "NIB Employer Number",
        "currency": "BSD",
        "fields": [
            {
                "key": "nib_employer_number",
                "label": "NIB Employer Number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "NIB-000123",
                "primary": True,
            },
        ],
    },
    "TT": {
        "label": "BIR File Number / NIBTT Employer Number",
        "currency": "TTD",
        "fields": [
            {
                "key": "bir_file_number",
                "label": "BIR File Number",
                "pattern": r"^\d{9,10}$",
                "example": "1234567890",
                "primary": True,
            },
            {
                "key": "nibtt_employer_number",
                "label": "NIBTT Employer Number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "NIBTT-000123",
                "primary": False,
            },
        ],
    },
    "PR": {
        "label": "Hacienda Employer Identification Number (EIN) / SUTA Account",
        "currency": "USD",
        "fields": [
            {
                "key": "hacienda_ein",
                "label": "Hacienda Employer Identification Number",
                "pattern": r"^\d{9}$",
                "example": "660123456",
                "primary": True,
            },
            {
                "key": "dtrh_suta_account",
                "label": "DTRH SUTA Account Number",
                "pattern": r"^[A-Za-z0-9-]{4,20}$",
                "example": "SUTA-000123",
                "primary": False,
            },
        ],
    },
    # France (2026-09-24, ZP-FR-ENG-001 §11). Primary identifier is the
    # SIREN, mirrored into tax_no; the SIRET is the establishment-level key
    # France breaks its calculation on (FR-002) and is stored on the
    # EmployerFranceProfile / EstablishmentRatePack records, kept here too so
    # registration never loses it. SIRET = SIREN + 5-digit NAC nic.
    "FR": {
        "label": "SIREN / SIRET / TVA intracommunautaire",
        "currency": "EUR",
        "fields": [
            {
                "key": "siren",
                "label": "SIREN",
                "pattern": r"^\d{9}$",
                "example": "552100554",
                "primary": True,
            },
            {
                "key": "siret",
                "label": "SIRET",
                "pattern": r"^\d{14}$",
                "example": "55210055400021",
                "primary": False,
            },
            {
                "key": "vat_intracom",
                "label": "TVA intracommunautaire",
                "pattern": r"^FR[0-9]{11}$",
                "example": "FR23392106162",
                "primary": False,
            },
        ],
    },
    "IE": {
        "label": "Revenue PAYE / PRSI Registration / ROS Sub-User",
        "currency": "EUR",
        "fields": [
            {
                "key": "paye_registration_number",
                "label": "Revenue PAYE Registration Number",
                "pattern": r"^[0-9A-Z]{6,12}$",
                "example": "1234567",
                "primary": True,
            },
            {
                "key": "prsi_registration_number",
                "label": "PRSI Registration Number",
                "pattern": r"^[0-9A-Z]{6,12}$",
                "example": "7654321",
                "primary": False,
            },
            {
                "key": "ros_sub_user_reference",
                "label": "ROS Sub-User Reference",
                "pattern": r"^[A-Za-z0-9._-]{3,64}$",
                "example": "ZOIKO-IE-ROS-01",
                "primary": False,
            },
            {
                "key": "eircode",
                "label": "Eircode",
                "pattern": r"^[A-Z][0-9]{2}\s?[A-Z0-9]{4}$",
                "example": "D02 AF30",
                "primary": False,
            },
        ],
    },
    # Sweden (ZP-SE-ENG-001 §13 "Sweden employer setup" / §11
    # EmployerRegistration). The organisation number is the primary tax ID
    # (mirrored into Organization.tax_no like every other country); the tax
    # account reference is Skatteverket's employer tax-account key used for
    # AGI settlement (spec §10 "Payment"). Personal identity numbers are
    # deliberately NOT collected at employer registration (spec §11
    # EmployerRegistration = org no + tax account; §14 data minimisation):
    # a worker's personnummer lives only on the employee record, masked.
    "SE": {
        "label": "Organisation number / Tax account",
        "currency": "SEK",
        "fields": [
            {
                "key": "employer_org_number",
                "label": "Employer organisation number (organisationsnummer)",
                "pattern": r"^\d{6}-?\d{4}$",
                "example": "556123-4567",
                "primary": True,
            },
            {
                "key": "tax_account_reference",
                "label": "Skatteverket tax account reference",
                "pattern": r"^[0-9A-Z-]{4,30}$",
                "example": "5561234567-0001",
                "primary": False,
            },
        ],
    },
    # Italy (ZP-IT-ENG-001 §17 A–C) — schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES: Italy stays PLANNED until gates G1–G8 are signed.
    # Codice fiscale of a company is 11 digits (usually equal to the partita
    # IVA); the INPS matricola is 10 digits; the INAIL PAT is 8 digits plus
    # an optional 2-digit check. Formats only — never synthesised (IT-052).
    "IT": {
        "label": "Codice fiscale / Partita IVA / Matricola INPS / PAT INAIL",
        "currency": "EUR",
        "fields": [
            {"key": "codice_fiscale", "label": "Codice fiscale (employer)",
             "pattern": r"^(\d{11}|[A-Z0-9]{16})$", "example": "01234567890", "primary": True},
            {"key": "partita_iva", "label": "Partita IVA",
             "pattern": r"^\d{11}$", "example": "01234567890", "primary": False},
            {"key": "matricola_inps", "label": "Matricola INPS",
             "pattern": r"^\d{10}$", "example": "1234567890", "primary": False},
            {"key": "pat_inail", "label": "PAT INAIL",
             "pattern": r"^\d{8}(\d{2})?$", "example": "12345678", "primary": False},
        ],
    },
    # Singapore (ZP-SG-ENG-001 §9 Employer Registration panels A–E) — schema
    # only. Deliberately NOT in REGISTRATION_COUNTRIES above: the spec's
    # production gates G1–G8 must be evidenced before any Singapore
    # organization can be onboarded. UEN pattern covers the three published
    # UEN shapes (business 8 digits + letter, local company 9 digits +
    # letter, other entity T/S/R-prefixed). CSN per CPF Board "CPF EZPay
    # (FTP) File Specifications" (effective 16 Jan 2025): UEN/NRIC/FIN (9 or
    # 10 bytes) + Payment Type (3, e.g. PTE/AMS/VCT) + Sno (2), e.g.
    # "234567891APTE01" (hyphens tolerated for readability). The remaining
    # keys are the employer's registration SETTINGS (enumerated, validated
    # by pattern; "options" lets the form render a choice list) that the
    # Singapore readiness check (SG-027) reads — none is a statutory rate.
    "SG": {
        "label": "UEN / CPF Submission Number (CSN)",
        "currency": "SGD",
        "fields": [
            {
                "key": "uen",
                "label": "UEN",
                "pattern": r"^(\d{8}[A-Z]|\d{9}[A-Z]|[TSR]\d{2}[A-Z]{2}\d{4}[A-Z])$",
                "example": "201912345K",
                "primary": True,
            },
            {
                "key": "cpf_submission_number",
                "label": "CPF Submission Number (CSN)",
                "pattern": r"^[A-Z0-9]{9,10}-?[A-Z]{3}-?\d{2}$",
                "example": "201912345KPTE01",
                "primary": False,
            },
            {"key": "cpf_ezpay_method", "label": "CPF EZPay submission method", "pattern": r"^(FILE_UPLOAD|ONLINE_FORM)$",
             "example": "FILE_UPLOAD", "primary": False, "options": ["FILE_UPLOAD", "ONLINE_FORM"]},
            {"key": "cpf_payment_method", "label": "CPF payment method", "pattern": r"^(DIRECT_DEBIT|PAYNOW|OTHER)$",
             "example": "DIRECT_DEBIT", "primary": False, "options": ["DIRECT_DEBIT", "PAYNOW", "OTHER"]},
            {"key": "ais_status", "label": "IRAS AIS participation", "pattern": r"^(PARTICIPANT|NOT_PARTICIPATING)$",
             "example": "PARTICIPANT", "primary": False, "options": ["PARTICIPANT", "NOT_PARTICIPATING"]},
            {"key": "ais_submission_mode", "label": "IRAS AIS submission mode", "pattern": r"^(EXPORT_ONLY|DIRECT_API)$",
             "example": "EXPORT_ONLY", "primary": False, "options": ["EXPORT_ONLY", "DIRECT_API"]},
            {"key": "corppass_authorised", "label": "Corppass authorisation for AIS in place", "pattern": r"^(YES|NO)$",
             "example": "YES", "primary": False, "options": ["YES", "NO"]},
            {"key": "annual_reporting_owner", "label": "Annual IRAS reporting owner", "pattern": r"^[A-Za-z0-9 .,'@&()/-]{2,100}$",
             "example": "Finance Manager", "primary": False},
            {"key": "employs_foreign_workers", "label": "Employs EP / S Pass / Work Permit holders", "pattern": r"^(YES|NO)$",
             "example": "NO", "primary": False, "options": ["YES", "NO"]},
            {"key": "mom_sector", "label": "MOM Work Permit sector",
             "pattern": r"^(SERVICES|MANUFACTURING|CONSTRUCTION|PROCESS|MARINE_SHIPYARD|NOT_APPLICABLE)$",
             "example": "SERVICES", "primary": False,
             "options": ["SERVICES", "MANUFACTURING", "CONSTRUCTION", "PROCESS", "MARINE_SHIPYARD", "NOT_APPLICABLE"]},
            {"key": "mom_levy_payment", "label": "MOM levy payment method", "pattern": r"^(GIRO|PAYNOW_QR|NOT_APPLICABLE)$",
             "example": "GIRO", "primary": False, "options": ["GIRO", "PAYNOW_QR", "NOT_APPLICABLE"]},
            {"key": "pwm_applicable", "label": "Progressive Wage Model applies to some employees", "pattern": r"^(YES|NO)$",
             "example": "NO", "primary": False, "options": ["YES", "NO"]},
            {"key": "sdl_payment_route", "label": "SDL payment route", "pattern": r"^(CPF_EZPAY|OTHER)$",
             "example": "CPF_EZPAY", "primary": False, "options": ["CPF_EZPAY", "OTHER"]},
            {"key": "bank_workflow_validated", "label": "Salary bank-payment workflow validated", "pattern": r"^(YES|NO)$",
             "example": "NO", "primary": False, "options": ["YES", "NO"]},
            {"key": "pdpa_controls_approved", "label": "PDPA / NRIC handling controls approved", "pattern": r"^(YES|NO)$",
             "example": "NO", "primary": False, "options": ["YES", "NO"]},
        ],
    },
    # Hong Kong (ZP-HK-ENG-001 §13 HKEmployerRegistration) — schema only.
    # Deliberately NOT in REGISTRATION_COUNTRIES: live Hong Kong payroll stays
    # disabled until release gates G1–G7 are evidenced and the signed pack is
    # activated (and the registry row leaves PLANNED). BR number: the 8-digit
    # Business Registration number. IRD employer's file number: the
    # "6xx-xxxxxxxx" reference printed on BIR56A (format kept lenient — the
    # exact issuing format is a G1 confirmation item). The remaining keys
    # are employer SETTINGS read by the Hong Kong readiness check — none is
    # a statutory rate.
    "HK": {
        "label": "BR Number / IRD Employer's File Number",
        "currency": "HKD",
        "fields": [
            {"key": "br_number", "label": "Business Registration Number", "pattern": r"^\d{8}$",
             "example": "12345678", "primary": True},
            {"key": "ird_employer_file_number", "label": "IRD Employer's File Number",
             "pattern": r"^\d[A-Z0-9]{2}-?\d{6,8}$", "example": "6A1-12345678", "primary": False},
            {"key": "empf_employer_account", "label": "eMPF employer account number",
             "pattern": r"^[A-Za-z0-9-]{4,30}$", "example": "ER-12345678", "primary": False},
            {"key": "mpf_scheme_name", "label": "MPF scheme (trustee) the employer participates in",
             "pattern": r"^[A-Za-z0-9 .,'&()/-]{2,100}$", "example": "Example MPF Master Trust", "primary": False},
            {"key": "empf_submission_channel", "label": "eMPF submission channel",
             "pattern": r"^(EMPF_PLATFORM_MANUAL|NOT_CONFIGURED)$", "example": "EMPF_PLATFORM_MANUAL",
             "primary": False, "options": ["EMPF_PLATFORM_MANUAL", "NOT_CONFIGURED"]},
            {"key": "ird_filing_channel", "label": "IRD employer's return filing channel",
             "pattern": r"^(IRD_ETAX_MANUAL|PAPER|NOT_CONFIGURED)$", "example": "IRD_ETAX_MANUAL",
             "primary": False, "options": ["IRD_ETAX_MANUAL", "PAPER", "NOT_CONFIGURED"]},
            {"key": "ec_insurance_policy_number", "label": "Employees' Compensation insurance policy number",
             "pattern": r"^[A-Za-z0-9/-]{3,40}$", "example": "EC-2026-000123", "primary": False},
            {"key": "ec_insurance_expiry", "label": "Employees' Compensation insurance expiry (YYYY-MM-DD)",
             "pattern": r"^\d{4}-\d{2}-\d{2}$", "example": "2027-06-30", "primary": False},
            {"key": "pics_published", "label": "Employment Personal Information Collection Statement issued",
             "pattern": r"^(YES|NO)$", "example": "NO", "primary": False, "options": ["YES", "NO"]},
            {"key": "bank_workflow_validated", "label": "Salary bank-payment workflow validated",
             "pattern": r"^(YES|NO)$", "example": "NO", "primary": False, "options": ["YES", "NO"]},
        ],
    },
    # Switzerland — schema only. Deliberately NOT in REGISTRATION_COUNTRIES:
    # live Swiss payroll stays disabled until gates G1+ are evidenced (the
    # canonical CH packs are Draft and every value is needs-g1) and the
    # registry row leaves PLANNED. UID = the CH-prefixed Swiss business
    # identification number; the AHV employer number is issued by the
    # compensation office (Ausgleichskasse) — formats only, never synthesised
    # (the AHV/AVS number itself is a 13-digit EAN-13 verified at employee
    # level, see employee_validation.CHEmployeeValidation). The compensation
    # office is kept here (not only on a statutory profile) so onboarding can
    # capture it before a profile exists, mirroring Sweden's residence code.
    "CH": {
        "label": "UID / AHV Employer Number",
        "currency": "CHF",
        "fields": [
            {"key": "uid", "label": "UID (Switzerland business identification number)",
             "pattern": r"^CHE-\d{3}\.\d{3}\.\d{3}$", "example": "CHE-123.456.789", "primary": True},
            {"key": "ahv_employer_number", "label": "AHV employer number (compensation office)",
             "pattern": r"^\d{7,12}$", "example": "1234567", "primary": False},
            {"key": "compensation_office", "label": "Compensation office (Ausgleichskasse)",
             "pattern": r"^[A-Za-z][A-Za-z0-9 ,.'&()-]{1,98}$", "example": "SVA Aargau", "primary": False},
        ],
    },
    # Saudi Arabia — schema only. Deliberately NOT in REGISTRATION_COUNTRIES:
    # live Saudi payroll stays disabled until release gates G1–G5 are evidenced
    # and the registry row leaves PLANNED. CR = Commercial Registration; GOSI
    # employer number issued by General Organization for Social Insurance; MHRSD
    # establishment number from Ministry of Human Resources; Mudad ID for
    # wage protection system. Formats only — never synthesised.
    "SA": {
        "label": "CR / GOSI Employer No. / MHRSD Establishment / Mudad ID",
        "currency": "SAR",
        "fields": [
            {"key": "cr_number", "label": "Commercial Registration (CR)", "pattern": r"^\d{10}$",
             "example": "1010123456", "primary": True},
            {"key": "gosi_employer_number", "label": "GOSI Employer Number", "pattern": r"^\d{6,10}$",
             "example": "1234567", "primary": False},
            {"key": "mhrsd_establishment_number", "label": "MHRSD Establishment Number", "pattern": r"^\d{6,12}$",
             "example": "12345678", "primary": False},
            {"key": "mudad_id", "label": "Mudad ID", "pattern": r"^[A-Za-z0-9-]{8,30}$",
             "example": "MUDAD-001234", "primary": False},
        ],
    },
    # Netherlands — schema only. Deliberately NOT in REGISTRATION_COUNTRIES:
    # live Dutch payroll stays disabled until release gates G1–G8 are evidenced
    # and the registry row leaves PLANNED. KVK = Kamer van Koophandel (Chamber
    # of Commerce) number; RSIN = the 9-digit legal-entity identification used
    # by the Belastingdienst; loonheffingennummer = the payroll-tax (loonheffing)
    # withholding number issued by the Belastingdienst. Formats only — never
    # synthesised.
    "NL": {
        "label": "KVK / RSIN / Loonheffingennummer",
        "currency": "EUR",
        "fields": [
            {"key": "kvk_number", "label": "KVK (Chamber of Commerce) number", "pattern": r"^\d{8}$",
             "example": "12345678", "primary": True},
            {"key": "rsin", "label": "RSIN (legal-entity identification number)", "pattern": r"^\d{9}$",
             "example": "123456789", "primary": False},
            {"key": "loonheffingennummer", "label": "Loonheffingennummer (payroll-tax number)",
             "pattern": r"^\d{9}L\d{2}$", "example": "123456789L01", "primary": False},
        ],
    },
    # Mexico (ZP-MX-ENG-001) — schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES (Phase 0 decision 1): live Mexican payroll stays
    # disabled until release gates G1–G8 are evidenced and the registry row
    # leaves PLANNED. RFC = SAT taxpayer registry (a legal entity's RFC is 12
    # characters); Registro Patronal = the 11-character IMSS employer
    # registration — one employer can hold several (MX-002). Formats only —
    # never synthesised.
    "MX": {
        "label": "RFC / Registro Patronal IMSS",
        "currency": "MXN",
        "fields": [
            {"key": "rfc", "label": "RFC (SAT taxpayer registry, legal entity)",
             "pattern": r"^[A-ZÑ&]{3}[0-9]{6}[A-Z0-9]{3}$", "example": "ABC010101AB1", "primary": True},
            {"key": "registro_patronal", "label": "Registro Patronal (IMSS employer registration)",
             "pattern": r"^[A-Z0-9]{11}$", "example": "Y1234567101", "primary": False},
        ],
    },
    # Brazil (ZP-BR-ENG-001) — schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES (same rule as NL / SA / HK / MX): live Brazilian
    # payroll stays disabled until release gates G1–G8 are evidenced and the
    # registry row leaves PLANNED. CNPJ = the 14-character legal-entity
    # registry number (12 alphanumeric characters from July 2026 + 2 numeric
    # check digits — the check digits are verified server-side by
    # employee_validation.cnpj_is_valid, not by this pattern); CNAE = the
    # 7-digit principal economic-activity code. Formats only — never
    # synthesised.
    "BR": {
        "label": "CNPJ / CNAE",
        "currency": "BRL",
        "fields": [
            {"key": "cnpj", "label": "CNPJ (legal-entity registry number)",
             "pattern": r"^[0-9A-Z]{12}[0-9]{2}$", "example": "11222333000181", "primary": True},
            {"key": "cnae", "label": "CNAE (principal economic activity)",
             "pattern": r"^\d{7}$", "example": "6201501", "primary": False},
        ],
    },
    # South Africa (ZP-ZA-ENG-001 Phase 5) - schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES: live South African payroll stays disabled until
    # the release gates are signed and the registry row leaves PLANNED.
    # Formats only; the SARS reference check-digit rules remain PENDING_G1.
    "ZA": {
        "label": "PAYE / UIF / SDL / COIDA / CIPC",
        "currency": "ZAR",
        "fields": [
            {"key": "paye_reference", "label": "PAYE reference (SARS)",
             "pattern": r"^7\d{9}$", "example": "7123456789", "primary": True},
            {"key": "uif_reference", "label": "UIF reference (Department of Employment and Labour)",
             "pattern": r"^U\d{9}$", "example": "U123456789", "primary": False},
            {"key": "sdl_reference", "label": "SDL reference (SARS)",
             "pattern": r"^L\d{9}$", "example": "L123456789", "primary": False},
            {"key": "coida_reference", "label": "COIDA registration number",
             "pattern": r"^[A-Za-z0-9 /.-]{6,30}$", "example": "1234567/ABC", "primary": False},
            {"key": "cipc_number", "label": "CIPC company registration number",
             "pattern": r"^\d{4}/\d{6}/\d{2}$", "example": "2026/123456/07", "primary": False},
        ],
    },
    # Japan (ZP-JP-ENG-001 Phase 1) - schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES: live Japanese payroll stays disabled until G0-G8
    # are signed and the registry row leaves PLANNED. Formats only; the
    # Corporate Number check digit is verified with the employer-registration
    # service (Phase 5), and My Number is NEVER an organisation identifier.
    "JP": {
        "label": "Corporate Number / Labour Insurance Number",
        "currency": "JPY",
        "fields": [
            {"key": "corporate_number", "label": "Corporate Number (NTA, 13 digits)",
             "pattern": r"^\d{13}$", "example": "1234567890123", "primary": True},
            {"key": "labour_insurance_number", "label": "Labour insurance number (14 digits)",
             "pattern": r"^\d{14}$", "example": "13101234567000", "primary": False},
        ],
    },
    # New Zealand (ZP-NZ-ENG-001 Phase 0) - schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES: live New Zealand payroll stays disabled until
    # release gates G1-G7 are signed and the registry row leaves PLANNED.
    # Only the public NZBN lives here, because these identifiers are stored in
    # plaintext on the organisation. The employer IRD number can be a sole
    # trader's personal IRD number, so it is held encrypted in the NZ IRD vault
    # (Phase 2) and checked with nz_ird_number_valid below.
    "NZ": {
        "label": "NZBN",
        "currency": "NZD",
        "fields": [
            {"key": "nzbn", "label": "NZBN (New Zealand Business Number, 13 digits)",
             "pattern": r"^\d{13}$", "example": "9429041234567", "primary": True},
        ],
    },
    # Poland (ZP-PL-ENG-001 Phase 0) - schema only. Deliberately NOT in
    # REGISTRATION_COUNTRIES: live Polish payroll stays disabled until release
    # gates G1-G7 are signed and the registry row leaves PLANNED (PL-001).
    # Formats only; the NIP / REGON check digits are verified by
    # employee_validation.pl_nip_is_valid / pl_regon_is_valid. PESEL is a
    # personal identifier and never an organisation field.
    "PL": {
        "label": "NIP / REGON / KRS",
        "currency": "PLN",
        "fields": [
            {"key": "nip", "label": "NIP (tax identification number, 10 digits)",
             "pattern": r"^\d{10}$", "example": "1234563218", "primary": True},
            {"key": "regon", "label": "REGON (statistical number, 9 or 14 digits)",
             "pattern": r"^(\d{9}|\d{14})$", "example": "123456785", "primary": False},
            {"key": "krs", "label": "KRS (National Court Register number, 10 digits)",
             "pattern": r"^\d{10}$", "example": "0000123456", "primary": False},
        ],
    },
    # Malaysia (ZP-MY-ENG-001 Phase 0) - schema only, EMPLOYER references only.
    # Deliberately NOT in REGISTRATION_COUNTRIES: live Malaysian payroll stays
    # disabled until release gates G1-G7 are signed (MY-002). Employee
    # identifiers (MyKad/NRIC, passport, TIN, EPF / SOCSO member numbers) are
    # personal data and live only in the identifier vault, never here. The
    # authorities' exact number formats are not given by the specification:
    # these patterns only bound length and characters (pending G1).
    "MY": {
        "label": "HASiL employer no. / EPF / PERKESO / HRD",
        "currency": "MYR",
        "fields": [
            {"key": "hasil_employer_no", "label": "HASiL employer number (E number)",
             "pattern": r"^[A-Za-z0-9 -]{6,20}$", "example": "E 1234567890", "primary": True},
            {"key": "epf_employer_no", "label": "EPF employer number",
             "pattern": r"^[A-Za-z0-9 -]{6,20}$", "example": "012345678", "primary": False},
            {"key": "perkeso_employer_code", "label": "PERKESO employer code",
             "pattern": r"^[A-Za-z0-9 -]{6,20}$", "example": "A12345678B", "primary": False},
            {"key": "hrd_registration_no", "label": "HRD Corp registration number",
             "pattern": r"^[A-Za-z0-9 -]{4,20}$", "example": "123456789", "primary": False},
        ],
    },
    # Belgium (ZP-BE-ENG-001 Phase 1, BE-001). In REGISTRATION_COUNTRIES since
    # the gate removal (2026-11-25).
    # Patterns are deliberately permissive: format and check digits pending
    # verification, gap G-16. The examples only illustrate the input shape
    # (validate_tax_identifiers quotes them in its format message); they are
    # not real numbers and are not checked against any check-digit rule.
    "BE": {
        "label": "Enterprise number / ONSS number",
        "currency": "EUR",
        "fields": [
            {"key": "enterprise_number", "label": "Enterprise number (KBO/BCE)",
             "pattern": r"^[0-9][0-9. ]{8,13}$", "example": "0123.456.789", "primary": True},
            {"key": "onss_employer_number", "label": "ONSS/RSZ employer number",
             "pattern": r"^[0-9][0-9 /-]{4,15}$", "example": "1234567-89", "primary": False},
        ],
    },
    # United Arab Emirates (ZP-AE-ENG-001, docs/uae). Patterns are deliberately
    # permissive: the spec gives no MoHRE / GPSSA number format. The examples
    # only illustrate the input shape; they are not real numbers.
    "AE": {
        "label": "MOHRE establishment ID",
        "currency": "AED",
        "fields": [
            {"key": "mohre_establishment_id", "label": "MOHRE establishment ID",
             "pattern": r"^[A-Za-z0-9][A-Za-z0-9 /-]{2,19}$", "example": "1234567", "primary": True},
            {"key": "gpssa_employer_number", "label": "GPSSA employer registration number",
             "pattern": r"^[A-Za-z0-9][A-Za-z0-9 /-]{2,19}$", "example": "123456", "primary": False},
        ],
    },
    # Spain (ZP-ES-ENG-001 §12, docs/spain). The employer NIF is 9 characters;
    # the CCC (Codigo Cuenta de Cotizacion) pattern is deliberately permissive:
    # the spec gives no format. Examples only illustrate the input shape.
    "ES": {
        "label": "NIF",
        "currency": "EUR",
        "fields": [
            {"key": "nif", "label": "NIF (employer tax ID)",
             "pattern": r"^[A-Za-z0-9]{9}$", "example": "B12345678", "primary": True},
            {"key": "ccc", "label": "CCC (Social Security contribution account)",
             "pattern": r"^[0-9][0-9 /-]{8,19}$", "example": "28123456789", "primary": False},
        ],
    },
}

# Country name → payroll code. Full names come from the Register Page's
# REGISTRATION_COUNTRIES dropdown; codes from the Compliance jurisdiction
# dropdown. Both forms must resolve to the same schema.
COUNTRY_NAME_TO_CODE = {
    "india": "IN",
    "united states": "US",
    "usa": "US",
    "united kingdom": "UK",
    "uk": "UK",
    "great britain": "UK",
    "germany": "DE",
    "australia": "AU",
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
    "france": "FR",
    "ireland": "IE",
    "sweden": "SE",
    "singapore": "SG",
    "hong kong": "HK",
    "hong kong sar": "HK",
    "hong kong, china": "HK",
    "italy": "IT",
    "italia": "IT",
    "switzerland": "CH",
    "swiss confederation": "CH",
    "saudi arabia": "SA",
    "saudi": "SA",
    "ksa": "SA",
    "netherlands": "NL",
    "the netherlands": "NL",
    "holland": "NL",
    "mexico": "MX",
    "méxico": "MX",
    "estados unidos mexicanos": "MX",
    "brazil": "BR",
    "brasil": "BR",
    "república federativa do brasil": "BR",
    "republica federativa do brasil": "BR",
    "south africa": "ZA",
    "south africa (za)": "ZA",
    "republic of south africa": "ZA",
    "za": "ZA",
    "rsa": "ZA",
    "japan": "JP",
    "nippon": "JP",
    "nihon": "JP",
    # Without these, "New Zealand" truncates to "NE" (Nebraska / Niger) in
    # payroll.service._normalize_country.
    "new zealand": "NZ",
    "newzealand": "NZ",
    "aotearoa": "NZ",
    "aotearoa new zealand": "NZ",
    "nzl": "NZ",
    # Without these, "Poland" truncates to "PO" in
    # payroll.service._normalize_country. The bare "pl" is deliberately NOT an
    # alias here ("PL" resolves through JURISDICTION_TAX_SCHEMAS; "pl" is also
    # the paid-leave attendance code).
    "poland": "PL",
    "polska": "PL",
    "rzeczpospolita polska": "PL",
    "republic of poland": "PL",
    "pol": "PL",
    # Without these, "Malaysia" truncates to "MA" (Morocco) in
    # payroll.service._normalize_country. The bare word "my" is deliberately NOT
    # an alias (it is an ordinary English word); "MY" resolves through
    # JURISDICTION_TAX_SCHEMAS like every other code.
    "malaysia": "MY",
    "mys": "MY",
    "persekutuan malaysia": "MY",
    "federation of malaysia": "MY",
    # Belgium (ZP-BE-ENG-001 Phase 1). Without these, "Belgium" reaches "BE"
    # only through the blind [:2] truncation in payroll.service.
    # _normalize_country. The bare "be" is deliberately NOT an alias ("BE"
    # resolves through JURISDICTION_TAX_SCHEMAS; "BE" is also a Swiss canton).
    "belgium": "BE",
    "belgique": "BE",
    "belgië": "BE",
    "belgie": "BE",
    "belgien": "BE",
    "kingdom of belgium": "BE",
    "royaume de belgique": "BE",
    "koninkrijk belgië": "BE",
    "bel": "BE",
    # United Arab Emirates (docs/uae, Phase 1). Without these, "United Arab
    # Emirates" truncates to "UN" in payroll.service._normalize_country. The bare
    # "ae" is deliberately NOT an alias; "AE" resolves through
    # JURISDICTION_TAX_SCHEMAS like every other code.
    "united arab emirates": "AE",
    "the united arab emirates": "AE",
    "uae": "AE",
    "u.a.e.": "AE",
    "u.a.e": "AE",
    "the uae": "AE",
    "emirates": "AE",
    # Spain (docs/spain, Phase 1). The bare "es" is deliberately NOT an alias
    # (it is also a Brazilian state code); "ES" resolves through
    # JURISDICTION_TAX_SCHEMAS like every other code.
    "spain": "ES",
    "españa": "ES",
    "espana": "ES",
    "kingdom of spain": "ES",
    "reino de españa": "ES",
}

CODE_TO_COUNTRY_NAME = {
    "IN": "India",
    "US": "United States",
    "UK": "United Kingdom",
    "DE": "Germany",
    "AU": "Australia",
    "BB": "Barbados",
    "KY": "Cayman Islands",
    "DO": "Dominican Republic",
    "GY": "Guyana",
    "JM": "Jamaica",
    "BS": "Bahamas",
    "TT": "Trinidad and Tobago",
    "PR": "Puerto Rico",
    "FR": "France",
    "IE": "Ireland",
    "SE": "Sweden",
    "SG": "Singapore",
    "HK": "Hong Kong",
    "IT": "Italy",
    "CH": "Switzerland",
    "SA": "Saudi Arabia",
    "NL": "Netherlands",
    "MX": "Mexico",
    "BR": "Brazil",
    "ZA": "South Africa",
    "JP": "Japan",
    "NZ": "New Zealand",
    "PL": "Poland",
    "MY": "Malaysia",
    "BE": "Belgium",
    "AE": "United Arab Emirates",
    "ES": "Spain",
}

# Mirror of the mappings already used elsewhere (payroll service) so this
# module stays the single reference for jurisdiction-aware tax IDs without
# disturbing those existing code paths.
EXTRA_COUNTRY_NAME_TO_CODE = {
    "canada": "CA",
}

# Exposed for clients that still pass full country names and want every
# supported registration country resolved (IN/US/UK/DE/AU/CA).
ALL_COUNTRY_NAME_TO_CODE = {**COUNTRY_NAME_TO_CODE, **EXTRA_COUNTRY_NAME_TO_CODE}
ALL_CODE_TO_COUNTRY_NAME = {
    **CODE_TO_COUNTRY_NAME,
    "CA": "Canada",
}


_NZ_IRD_PRIMARY_WEIGHTS = (3, 2, 7, 6, 5, 4, 3, 2)
_NZ_IRD_SECONDARY_WEIGHTS = (7, 4, 3, 2, 5, 2, 7, 6)


def nz_ird_number_valid(value) -> bool:
    """Inland Revenue's IRD-number check (an algorithm, not a statutory rate):
    8 or 9 digits (dashes and spaces ignored) in the range 10,000,000 to
    150,000,000, with a modulus-11 check digit. When the primary weights give
    a check digit of 10, the secondary weights are used instead; 10 again
    means the number is invalid."""
    if value is None:
        return False
    digits = "".join(ch for ch in str(value) if ch not in " -")
    if not digits.isdigit() or len(digits) not in (8, 9):
        return False
    number = int(digits)
    if not 10_000_000 < number < 150_000_000:
        return False
    base, check = digits[:-1].zfill(8), int(digits[-1])
    for weights in (_NZ_IRD_PRIMARY_WEIGHTS, _NZ_IRD_SECONDARY_WEIGHTS):
        remainder = sum(int(d) * w for d, w in zip(base, weights)) % 11
        expected = 0 if remainder == 0 else 11 - remainder
        if expected != 10:
            return expected == check
    return False


def get_jurisdiction_code(country) -> Optional[str]:
    """Resolve a country (full name or 2-letter code) to the payroll
    jurisdiction code used by the tax schemas. Case/whitespace tolerant."""
    if not country:
        return None
    value = str(country).strip()
    upper = value.upper()
    if upper in JURISDICTION_TAX_SCHEMAS:
        return upper
    return ALL_COUNTRY_NAME_TO_CODE.get(value.lower())


def get_jurisdiction_schema(country):
    """Return the tax schema dict for a country name/code, or None when the
    country has no jurisdiction-specific tax schema defined."""
    code = get_jurisdiction_code(country)
    if not code:
        return None
    return JURISDICTION_TAX_SCHEMAS.get(code)


def get_primary_tax_field(country):
    """Return the primary field definition for a jurisdiction, or None."""
    schema = get_jurisdiction_schema(country)
    if not schema:
        return None
    for field in schema["fields"]:
        if field.get("primary"):
            return field
    return schema["fields"][0] if schema["fields"] else None


def primary_tax_value(country, identifiers) -> Optional[str]:
    """Best-effort extraction of the legacy single tax-no string from a set of
    jurisdiction tax IDs. Mirrors the primary identifier so Organization.tax_no
    / CompanyComplianceDetails.tax_no keep feeding payroll footers/reports."""
    if not identifiers or not isinstance(identifiers, dict):
        return None
    primary = get_primary_tax_field(country)
    if primary:
        value = identifiers.get(primary["key"])
        if value:
            return str(value).strip()
    # Fallback: any non-empty identifier in field order — never a form setting
    # (compliance_only: e.g. India's signatory name), which is not a tax number.
    schema = get_jurisdiction_schema(country)
    for field in (schema["fields"] if schema else []):
        if field.get("compliance_only"):
            continue
        value = identifiers.get(field["key"])
        if value:
            return str(value).strip()
    return None


def tax_no_after_edit(country, current_tax_no, old_ids, new_ids) -> Optional[str]:
    """tax_no after the tax IDs were edited: the main ID when there is one. Saving another ID alone (e.g. the NIS number)
    never replaces a main number entered before the country had its own fields; a tax_no taken from one of the old IDs
    follows the edit."""
    primary = get_primary_tax_field(country)
    main = (new_ids or {}).get(primary["key"]) if primary else None
    if main:
        return str(main).strip()
    current = str(current_tax_no or "").strip()
    if current and current not in {str(v).strip() for v in (old_ids or {}).values() if v}:
        return current_tax_no
    return primary_tax_value(country, new_ids) or current_tax_no


def get_jurisdiction_field_keys(country):
    schema = get_jurisdiction_schema(country)
    if not schema:
        return []
    return [field["key"] for field in schema["fields"]]


def _normalize_value(raw) -> Optional[str]:
    if raw is None:
        return None
    value = str(raw).strip()
    return value if value else None


def validate_tax_identifiers(country, identifiers) -> tuple:
    """Validate an incoming tax-identifiers dict against a jurisdiction schema.

    Returns ``(normalized, errors)`` where ``normalized`` is a dict of only the
    fields defined for the jurisdiction (non-empty values, whitespace stripped)
    and ``errors`` is a list of ``{"key": ..., "message": ...}``. Values that
    are empty are accepted (all jurisdiction tax IDs are optional — matching
    the pre-existing optional tax_no behaviour); provided values must match
    the jurisdiction pattern.
    """
    schema = get_jurisdiction_schema(country)
    if not schema or not identifiers or not isinstance(identifiers, dict):
        return {}, []

    normalized: dict = {}
    errors: list = []
    for field in schema["fields"]:
        key = field["key"]
        value = _normalize_value(identifiers.get(key))
        if value is None:
            continue
        pattern = field["pattern"]
        import re

        if not re.fullmatch(pattern, value):
            errors.append({
                "key": key,
                "message": f"{field['label']} for {schema['label']} is not in a valid format (e.g. {field['example']}).",
            })
            continue
        normalized[key] = value
    return normalized, errors


def require_registration_tax_identifiers(country, identifiers) -> None:
    """Sign-up only: refuse a registration without a tax ID its country's
    schema marks ``required`` (today Germany's Steuernummer). Deliberately NOT
    applied to the Company Compliance Details save, so an organisation that
    registered before a field became required can still save its details."""
    from app.core.exceptions import BadRequestException

    schema = get_jurisdiction_schema(country)
    if not schema:
        return
    identifiers = identifiers if isinstance(identifiers, dict) else {}
    for field in schema["fields"]:
        if field.get("required") and not _normalize_value(identifiers.get(field["key"])):
            raise BadRequestException(
                f"{field['label']} is required to register an organisation in "
                f"{get_jurisdiction_code(country) or country} (e.g. {field['example']})."
            )


def validate_tax_identifiers_or_raise(country, identifiers) -> dict:
    """Server-side validation that raises a 400 on the first bad field.
    Returns the normalized dict on success (may be empty)."""
    from app.core.exceptions import BadRequestException

    normalized, errors = validate_tax_identifiers(country, identifiers)
    if errors:
        raise BadRequestException(errors[0]["message"])
    return normalized
