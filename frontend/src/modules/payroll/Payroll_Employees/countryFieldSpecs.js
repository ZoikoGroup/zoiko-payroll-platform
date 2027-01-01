// Matches backend/app/modules/payroll/employee_validation.py exactly — these
// are the six jurisdictions get_employee_validation_strategy() dispatches
// on. Each spec's `required`/`pattern`/`error`/`strip`/`upper`/`choices`
// mirror the server's FIELD_SPECS so the bulk-import preview and the
// EmployeeForm can surface the SAME failure causes before anything hits the
// API (the server stays authoritative and re-validates on write). Kept in
// one file so labels/choices/validation never drift out of sync.
import { REGISTRY_FIELD_SPECS } from "./registryFields.generated.js";

export const COUNTRIES = [
  { code: "IN", name: "India" },
  { code: "US", name: "United States" },
  { code: "UK", name: "United Kingdom" },
  { code: "AU", name: "Australia" },
  { code: "CA", name: "Canada" },
  { code: "DE", name: "Germany" },
  // Caribbean production jurisdictions (2026-09-21, employee field specs
  // added 2026-09-22) — matching backend/app/modules/payroll/
  // employee_validation.py's _STRATEGIES/FIELD_SPECS exactly.
  { code: "BB", name: "Barbados" },
  { code: "KY", name: "Cayman Islands" },
  { code: "DO", name: "Dominican Republic" },
  { code: "GY", name: "Guyana" },
  { code: "JM", name: "Jamaica" },
  { code: "BS", name: "Bahamas" },
  { code: "TT", name: "Trinidad and Tobago" },
  // Hong Kong (ZP-HK-ENG-001) — identity fields only; statutory FACTS (MPF
  // exemption, residency, departure …) live on the effective-dated
  // statutory profile (Employee → Hong Kong statutory profile panel).
  { code: "HK", name: "Hong Kong" },
  { code: "PR", name: "Puerto Rico" },
  // France (2026-09-24, ZP-FR-ENG-001) — mirrors employee_validation.py's
  // FREmployeeValidation exactly.
  { code: "FR", name: "France" },
  // Ireland (2026-09-25, ZP-IE-ENG-001) — mirrors employee_validation.py's
  // IEEmployeeValidation exactly.
  { code: "IE", name: "Ireland" },
  // Sweden (2026-09-30, ZP-SE-ENG-001) — mirrors employee_validation.py's
  // SEEmployeeValidation exactly. Tax status, table/column, SINK and CBA
  // facts live on the effective-dated statutory profile, not here.
  { code: "SE", name: "Sweden" },
  // Italy (ZP-IT-ENG-001 §18) — identity only. INPS class, contract, tax
  // domicile and TFR election are effective-dated calculation facts and live
  // on the Italy statutory profile (employee detail → "Manage"), which is
  // what the engine reads.
  { code: "IT", name: "Italy" },
  // Singapore (ZP-SG-ENG-001) — mirrors employee_validation.py's
  // SGEmployeeValidation exactly.
  { code: "SG", name: "Singapore" },
  // Switzerland (ZP-CH-PAYROLL-001) — mirrors employee_validation.py's
  // CHEmployeeValidation exactly. AHV number is SENSITIVE and EAN-13-validated.
  { code: "CH", name: "Switzerland" },
  // Netherlands (ZP-NL-ENG-001) — mirrors employee_validation.py's
  // NLEmployeeValidation (BSN) plus bank_routing.py's NL IBAN/BIC. Tax-credit
  // instruction, contract (AWf) and insurance facts live on the Netherlands
  // statutory profile (employee detail → "Manage"), never here.
  { code: "NL", name: "Netherlands" },
  // Brazil (ZP-BR-ENG-001 Phase 4) — mirrors employee_validation.py's
  // BREmployeeValidation (CPF/PIS Modulo 11 check digits, PIX) plus
  // bank_routing.py's BR PIX/COMPE routing. Contract, eSocial category, CBO
  // and dependants live on the Brazil statutory profile (employee detail →
  // "Manage"), never here.
  { code: "BR", name: "Brazil" },
  // South Africa (ZP-ZA-ENG-001 Phase 7) — mirrors employee_validation.py's
  // ZAEmployeeValidation (13-digit ID with YYMMDD date + Luhn, or a passport)
  // plus bank_routing.py's ZA branch code / account. Residency, employment
  // type, medical scheme, travel, UIF and ETI facts live on the South Africa
  // statutory profile (employee detail → "Manage"), never here.
  { code: "ZA", name: "South Africa" },
  // Poland (ZP-PL-ENG-001 Phase 0) — mirrors employee_validation.py's
  // PLEmployeeValidation (passport; Polish IBAN mod-97) plus bank_routing.py's
  // PL IBAN routing. PESEL and NIP are vault-only (spec §13); contract, ZUS
  // title, PIT statements and PPK live on the Poland statutory profile, never here.
  { code: "PL", name: "Poland" },
  // Malaysia (ZP-MY-ENG-001 Phase 0) — mirrors employee_validation.py's
  // MYEmployeeValidation (passport; account number + SWIFT/BIC, no IBAN).
  // NRIC / TIN / EPF / SOCSO numbers are vault-only; citizenship, residence,
  // work pass and labour territory live on the Malaysia statutory profile.
  { code: "MY", name: "Malaysia" },
  // Belgium (ZP-BE-ENG-001 Phase 1) — mirrors employee_validation.py's
  // BEEmployeeValidation: the Belgian IBAN only. NISS/INSZ is vault-only
  // (Phase 4) and is never an employee field; worker category, Joint Committee
  // and every statutory fact live on the Belgian worker profile, never here.
  { code: "BE", name: "Belgium" },
  // United Arab Emirates (docs/uae Phase 1) — mirrors employee_validation.py's
  // AEEmployeeValidation: the UAE IBAN only. The Emirates ID, nationality
  // category and pension fund arrive with the UAE employee record (Phase 5).
  { code: "AE", name: "United Arab Emirates" },
  // Spain (docs/spain Phase 6) — mirrors employee_validation.py's ESEmployeeValidation.
  { code: "ES", name: "Spain" },
  // Japan and New Zealand (gate removal P4b, 2026-11-25) — mirror
  // JPEmployeeValidation / NZEmployeeValidation: no plain employee field. The
  // My Number / IRD number live only in their encrypted vaults and every
  // statutory fact lives on the country's statutory records (employee detail).
  { code: "JP", name: "Japan" },
  { code: "NZ", name: "New Zealand" },
  // Saudi Arabia and Mexico were never added to this list although both have employee field specs below and an
  // employee-validation strategy on the server. Every consumer (the import's country selector, the employee form, the
  // table) filters through COUNTRIES, so an org whose entitled country is SA or MX saw "no active countries" (QA BUG-9).
  // scripts/employee-import-template-validation.mjs now requires every registration country to be listed.
  { code: "SA", name: "Saudi Arabia" },
  { code: "MX", name: "Mexico" },
];

// Spanish NIF / NIE check letter (mirrors ESEmployeeValidation.nif_nie_check_letter_ok):
// the 8-digit number (NIE: X/Y/Z -> 0/1/2) mod 23 indexes the official letter table.
function nifNieCheckLetterOk(value) {
  const v = String(value || "").toUpperCase();
  if (!/^([0-9]{8}|[XYZ][0-9]{7})[A-Z]$/.test(v)) return false;
  const number = ({ X: "0", Y: "1", Z: "2" }[v[0]] ?? v[0]) + v.slice(1, -1);
  return "TRWAGMYFPDXBNJZSQVHLCKE"[Number(number) % 23] === v[v.length - 1];
}

// ISO 13616 IBAN check digits (mirrors employee_validation.py's
// iban_checksum_ok): move the first 4 characters to the end, letters -> 10..35,
// the number mod 97 must be 1. Done in chunks — the number exceeds 2^53.
function ibanPassesMod97(value) {
  const raw = String(value || "").replace(/\s+/g, "").toUpperCase();
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]{10,30}$/.test(raw)) return false;
  const digits = (raw.slice(4) + raw.slice(0, 4)).split("").map((ch) => parseInt(ch, 36)).join("");
  let remainder = 0;
  for (let i = 0; i < digits.length; i += 7) remainder = Number(String(remainder) + digits.slice(i, i + 7)) % 97;
  return remainder === 1;
}

// Saudi National ID / Iqama (mirrors employee_validation.py's
// sa_national_id_is_valid / sa_iqama_is_valid and SAEmployeeValidation.
// _validate_combination): 10 digits with a Luhn-style mod-10 check digit —
// a National ID starts with 1, an Iqama with 2, matching the identity type.
function saIdPassesCheck(value, complianceFields) {
  if (!/^\d{10}$/.test(value)) return false;
  const type = String(complianceFields?.identity_type || "").trim().toUpperCase();
  if (type === "NATIONAL_ID" && value[0] !== "1") return false;
  if (type === "IQAMA" && value[0] !== "2") return false;
  let total = 0;
  for (let i = 0; i < 9; i += 1) {
    let d = Number(value[i]);
    if ((9 - i) % 2 === 1) {
      d *= 2;
      if (d > 9) d -= 9;
    }
    total += d;
  }
  return (10 - (total % 10)) % 10 === Number(value[9]);
}

// Dutch BSN eleven-test (mirrors employee_validation.py's bsn_is_valid):
// sum(digit × weight) with weights 9..2 and -1 must be divisible by 11.
function bsnPassesElfproef(value) {
  if (!/^\d{9}$/.test(value)) return false;
  const weights = [9, 8, 7, 6, 5, 4, 3, 2, -1];
  const total = value.split("").reduce((sum, d, i) => sum + Number(d) * weights[i], 0);
  return total % 11 === 0;
}

// W-4 form vintage from a year ("2024") or a plain word — mirrors
// employee_validation.py's _w4_vintage_alias.
function w4VintageAlias(raw) {
  const text = String(raw).trim().toLowerCase();
  const year = text.match(/(19|20)\d{2}/);
  if (year) return Number(year[0]) >= 2020 ? "2020 or later (current form)" : "Pre-2020 (legacy form)";
  if (["current", "new", "2020+", "post-2020", "post 2020", "latest"].includes(text)) return "2020 or later (current form)";
  if (["legacy", "old", "pre-2020", "pre 2020", "before 2020"].includes(text)) return "Pre-2020 (legacy form)";
  return null;
}

// Brazilian CPF Modulo 11 check digits (mirrors employee_validation.py's
// cpf_is_valid): 11 digits, all-identical values rejected, both check digits.
function cpfPassesCheckDigits(value) {
  const raw = String(value || "").replace(/[\s.-]/g, "");
  if (!/^\d{11}$/.test(raw)) return false;
  if (new Set(raw).size === 1) return false;
  let s = 0;
  for (let i = 0; i < 9; i += 1) s += Number(raw[i]) * (10 - i);
  const r1 = (s * 10) % 11;
  if (Number(raw[9]) !== (r1 === 10 ? 0 : r1)) return false;
  s = 0;
  for (let i = 0; i < 10; i += 1) s += Number(raw[i]) * (11 - i);
  const r2 = (s * 10) % 11;
  return Number(raw[10]) === (r2 === 10 ? 0 : r2);
}

// Brazilian PIS/PASEP/NIS Modulo 11 check digit (mirrors pis_is_valid).
function pisPassesCheckDigits(value) {
  const raw = String(value || "").replace(/[\s.-]/g, "");
  if (!/^\d{11}$/.test(raw)) return false;
  const weights = [3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
  const total = raw.slice(0, 10).split("").reduce((sum, d, i) => sum + Number(d) * weights[i], 0);
  const rest = total % 11;
  return Number(raw[10]) === (rest < 2 ? 0 : 11 - rest);
}

// Brazilian CNPJ Modulo 11 check digits (mirrors cnpj_is_valid) — numeric or
// the post-2026 alphanumeric form (Rule BR-038, ASCII − 48 per character).
function cnpjPassesCheckDigits(value) {
  const raw = String(value || "").replace(/[\s./-]/g, "").toUpperCase();
  if (!/^[0-9A-Z]{14}$/.test(raw)) return false;
  const charVal = (c) => c.charCodeAt(0) - 48;
  const digit = (weights) => {
    const total = weights.reduce((sum, w, i) => sum + charVal(raw[i]) * w, 0);
    const rest = total % 11;
    return rest < 2 ? 0 : 11 - rest;
  };
  if (charVal(raw[12]) !== digit([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])) return false;
  return charVal(raw[13]) === digit([6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]);
}

// South African ID number (mirrors employee_validation.py's
// za_national_id_is_valid): 13 digits, the first six a real YYMMDD date in
// either century, and the Luhn check digit.
function zaIdPassesCheck(value) {
  const raw = String(value || "").replace(/[\s-]/g, "");
  if (!/^\d{13}$/.test(raw)) return false;
  const yy = Number(raw.slice(0, 2));
  const mm = Number(raw.slice(2, 4));
  const dd = Number(raw.slice(4, 6));
  const isDate = [1900, 2000].some((century) => {
    const d = new Date(Date.UTC(century + yy, mm - 1, dd));
    return d.getUTCFullYear() === century + yy && d.getUTCMonth() === mm - 1 && d.getUTCDate() === dd;
  });
  if (!isDate) return false;
  let total = 0;
  raw.split("").reverse().forEach((ch, index) => {
    let digit = Number(ch);
    if (index % 2 === 1) {
      digit *= 2;
      if (digit > 9) digit -= 9;
    }
    total += digit;
  });
  return total % 10 === 0;
}

// Polish PESEL (mirrors employee_validation.py's pl_pesel_is_valid): 11
// digits, the birth month carrying the century (+80 1800s, +0 1900s,
// +20 2000s, +40 2100s, +60 2200s) and weights 1,3,7,9,1,3,7,9,1,3.
export function plPeselIsValid(value) {
  const raw = String(value || "").replace(/[\s-]/g, "");
  if (!/^\d{11}$/.test(raw)) return false;
  const yy = Number(raw.slice(0, 2));
  const monthCode = Number(raw.slice(2, 4));
  const dd = Number(raw.slice(4, 6));
  const centuries = [[80, 1800], [60, 2200], [40, 2100], [20, 2000], [0, 1900]];
  const match = centuries.find(([offset]) => monthCode > offset && monthCode <= offset + 12);
  if (!match) return false;
  const [offset, century] = match;
  const mm = monthCode - offset;
  const d = new Date(Date.UTC(century + yy, mm - 1, dd));
  if (d.getUTCFullYear() !== century + yy || d.getUTCMonth() !== mm - 1 || d.getUTCDate() !== dd) return false;
  const weights = [1, 3, 7, 9, 1, 3, 7, 9, 1, 3];
  const total = weights.reduce((sum, w, i) => sum + w * Number(raw[i]), 0);
  return (10 - (total % 10)) % 10 === Number(raw[10]);
}

// Polish NIP (mirrors pl_nip_is_valid): weights 6,5,7,2,3,4,5,6,7 mod 11;
// a remainder of 10 is never valid.
export function plNipIsValid(value) {
  const raw = String(value || "").replace(/[\s-]/g, "");
  if (!/^\d{10}$/.test(raw)) return false;
  const weights = [6, 5, 7, 2, 3, 4, 5, 6, 7];
  const check = weights.reduce((sum, w, i) => sum + w * Number(raw[i]), 0) % 11;
  return check !== 10 && check === Number(raw[9]);
}

// Malaysian MyKad / NRIC (mirrors employee_validation.py's my_nric_is_valid):
// 12 digits, the first six a real YYMMDD date in either century and a
// place-of-birth code that is not "00". There is no check digit.
export function myNricIsValid(value) {
  const raw = String(value || "").replace(/[\s-]/g, "");
  if (!/^\d{12}$/.test(raw) || raw.slice(6, 8) === "00") return false;
  const yy = Number(raw.slice(0, 2));
  const mm = Number(raw.slice(2, 4));
  const dd = Number(raw.slice(4, 6));
  return [1900, 2000].some((century) => {
    const d = new Date(Date.UTC(century + yy, mm - 1, dd));
    return d.getUTCFullYear() === century + yy && d.getUTCMonth() === mm - 1 && d.getUTCDate() === dd;
  });
}

// A PIX key only carries check digits when its declared type is CPF or CNPJ;
// EMAIL / PHONE / RANDOM are validated server-side by type (BR-K6).
function pixKeyPassesCheckDigits(value, keyType) {
  const kind = String(keyType || "").toUpperCase();
  if (kind === "CPF") return cpfPassesCheckDigits(value);
  if (kind === "CNPJ") return cnpjPassesCheckDigits(value);
  return true;
}

export const COUNTRY_FIELD_SPECS = {
  IN: [
    { key: "esi_number", label: "ESI number", type: "text", pattern: /^\d{10}(\d{7})?$/, error: "ESI number must be 10 or 17 digits." },
    { key: "tax_regime", label: "Tax regime", type: "select", choices: ["Old", "New"] },
    // Form V "father's / mother's / spouse's name" — the payslip prints "<Relationship>'s Name". Both or neither
    // (validateComplianceCombinations, as employee_validation.py INEmployeeValidation).
    { key: "guardian_name", label: "Guardian name", type: "text", pattern: /^[^\d<>{}]{2,150}$/, error: "Guardian name must be 2-150 characters, without digits." },
    { key: "guardian_relationship", label: "Relationship", type: "select", choices: ["Father", "Mother", "Spouse", "Guardian"],
      aliases: { dad: "Father", mom: "Mother", mum: "Mother", husband: "Spouse", wife: "Spouse" } },
  ],
  US: [
    { key: "ssn", label: "SSN", type: "text", placeholder: "123-45-6789", required: true, strip: " ", pattern: /^\d{3}-\d{2}-\d{4}$/, error: "SSN must be in the format 123-45-6789." },
    { key: "flsa_status", label: "FLSA status", type: "select", required: true, choices: ["Exempt", "Non-Exempt"] },
    { key: "w4_filing_status", label: "W-4 filing status", type: "select", choices: ["Single", "Married Filing Jointly", "Married Filing Separately", "Head of Household"],
      aliases: { s: "Single", mfj: "Married Filing Jointly", "married jointly": "Married Filing Jointly", mfs: "Married Filing Separately", "married separately": "Married Filing Separately", hoh: "Head of Household", married: "Married Filing Jointly" } },
    // Form W-4 Step 2 "Multiple Jobs or Spouse Works" checkbox — a real,
    // higher-withholding bracket table (backend: hardcoded_defaults.py's
    // "_STEP2"-tagged federal TaxSlab rows), not cosmetic. Optional:
    // leaving unset/false uses the standard table exactly as before.
    { key: "w4_step2_checkbox", label: "W-4 Step 2 checked (multiple jobs / spouse works)", type: "select", choices: ["true", "false", "True", "False"] },
    // Which Form W-4 vintage this employee actually filed (backend:
    // models.py's w4_form_vintage) — selects the pre-2020-allowance path
    // and North Dakota's two different bracket tables in us.py. Existed
    // in the engine/DB since gap-closure Phase 2d, but had no Org Admin
    // UI path at all until this fix (2026-09-15 onboarding-guidance
    // audit). Unset defaults to the current post-2020 form, same as
    // before this field had a UI.
    { key: "w4_form_vintage", label: "W-4 form vintage", type: "select", choices: ["2020 or later (current form)", "Pre-2020 (legacy form)"], aliases: w4VintageAlias },
    // Federal W-4 §3.4 controls — all optional, each a no-op until set.
    // w4_allowances_claimed only matters on the legacy (pre-2020) form path.
    { key: "w4_allowances_claimed", label: "W-4 allowances claimed (pre-2020 form only)", type: "number", min: 0 },
    { key: "is_nonresident_alien", label: "Nonresident alien (Form W-4 NRA adjustment)", type: "select", choices: ["true", "false", "True", "False"] },
    { key: "w4_dependents_credit_annual", label: "W-4 Step 3: dependents credit (annual $)", type: "number", min: 0 },
    { key: "w4_other_income_annual", label: "W-4 Step 4(a): other income (annual $)", type: "number", min: 0 },
    { key: "w4_extra_withholding_per_period", label: "W-4 Step 4(c): extra withholding (per pay period $)", type: "number", min: 0 },
    // US reports P1 (2026-12-24): optional, read only by the reports (W-4 record, W-2 box 13).
    { key: "w4_signed_date", label: "W-4 signed on", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "W-4 signed date must be in YYYY-MM-DD format." },
    { key: "retirement_plan_participant", label: "Takes part in an employer retirement plan (W-2 box 13)", type: "select", choices: ["true", "false", "True", "False"] },
    // Connecticut CT-W4 Withholding Code — only meaningful for CT employees.
    // showWhen: previously shown unconditionally for every US employee
    // regardless of work state (found 2026-09-15 onboarding-guidance
    // audit) — now hidden unless the employee's own work state actually
    // matches, same as EmployeeForm's existing country-conditional
    // sections (UK RTI / CA TD1X).
    { key: "ct_withholding_code", label: "CT Withholding Code (CT employees only)", type: "select", choices: ["A", "B", "C", "D", "F"], showWhen: (cf) => (cf?.state_tax_jurisdiction || "").toUpperCase() === "CT" },
    { key: "nj_rate_table", label: "NJ-W4 Rate Table (NJ employees only)", type: "select", choices: ["A", "B", "C", "D", "E"], showWhen: (cf) => (cf?.state_tax_jurisdiction || "").toUpperCase() === "NJ" },
    // Kansas Form K-4 certified dependent count — only meaningful for KS
    // employees; drives the personal-exemption/HOH/dependent-allowance
    // layer in engine/countries/us.py's _ks_personal_exemption_for_status.
    { key: "ks_k4_dependents", label: "K-4 dependent count (KS employees only)", type: "number", min: 0, showWhen: (cf) => (cf?.state_tax_jurisdiction || "").toUpperCase() === "KS" },
    { key: "aba_routing_number", label: "ABA routing number", type: "text", placeholder: "9 digits", pattern: /^\d{9}$/, error: "ABA routing number must be exactly 9 digits." },
    { key: "state_tax_jurisdiction", label: "State tax jurisdiction", type: "text", placeholder: "e.g. CA", required: true, upper: true, pattern: /^[A-Z]{2}$/, error: "State tax jurisdiction must be a 2-letter state code (e.g. CA, NY)." },
    // Reciprocity (backend: service.py's _resolve_us_reciprocity) — only
    // meaningfully different from state_tax_jurisdiction (work state) for a
    // genuine multi-state commuter, e.g. lives in PA, works in NJ. All
    // optional: leaving these blank is the same as today's behavior for
    // every employee whose residence and work state match.
    { key: "residence_state", label: "Residence state (if different from work state)", type: "text", placeholder: "e.g. PA", upper: true, pattern: /^[A-Z]{2}$/, error: "Residence state must be a 2-letter state code (e.g. PA)." },
    // City/local-level residence (backend: models.py's residence_locality) —
    // New York's Yonkers resident surcharge, and (once real PA PSD-code
    // data exists) Pennsylvania's own resident-locality side of the Act
    // 32 "higher of" comparison. Optional free text, same convention as
    // work_locality below.
    { key: "residence_locality", label: "Residence locality (e.g. YONKERS, or a PA PSD code)", type: "text", placeholder: "e.g. YONKERS" },
    { key: "reciprocity_certificate_on_file", label: "Reciprocity certificate on file", type: "select", choices: ["true", "false", "True", "False"] },
    { key: "reciprocity_certificate_expiry", label: "Reciprocity certificate expiry", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Certificate expiry must be in YYYY-MM-DD format." },
    // Pennsylvania Act 32 Residency Certification Form (DCED-CLGS-32-6) —
    // pure recordkeeping, optional; never read by any calculation.
    { key: "residency_certification_on_file", label: "PA Residency Certification on file", type: "select", choices: ["true", "false", "True", "False"] },
    { key: "residency_certification_date", label: "PA Residency Certification date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Residency certification date must be in YYYY-MM-DD format." },
    // Locality (backend: service.py's get_locality_rate) — only meaningful
    // once Tax Ops has entered a matching rate in Super Admin > Compliance >
    // United States > Locality Rates. Optional free text: no format is
    // enforced since real-world locality codes vary (county FIPS, municipal
    // short codes, PSD codes).
    { key: "work_locality", label: "Work locality code (county/municipal/school-district)", type: "text", placeholder: "e.g. PHILADELPHIA" },
    // Arizona Form A-4 employee election (ZP-TAX-US-2026-001 §4 Matrix) —
    // statutory range 0.5%-3.5%. Only meaningful for AZ employees; leaving
    // it blank falls back to the document's own 2.0% no-form default,
    // exactly as before this field existed. The server is authoritative on
    // the 0.5-3.5 bound (employee_validation.py) — no client-side pattern
    // here, same as every other numeric-range field in this list.
    { key: "state_income_tax_election_pct", label: "Arizona A-4 withholding election % (0.5–3.5, AZ only)", type: "text", placeholder: "e.g. 2.0", showWhen: (cf) => (cf?.state_tax_jurisdiction || "").toUpperCase() === "AZ" },
  ],
  UK: [
    // NOTE: the first/second letter exclusions (D,F,I,Q,U,V) are real — a
    // sample like "QQ123456C" is itself invalid and gets rejected.
    { key: "nino", label: "NINO", type: "text", placeholder: "AB123456C", required: true, upper: true, strip: " ", pattern: /^[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\d{6}[A-D]$/, error: "NINO must look like AB123456C." },
    { key: "paye_tax_code", label: "PAYE tax code", type: "text", placeholder: "1257L", required: true, upper: true, pattern: /^(K\d{1,6}|\d{1,4}[LMNPTY]|BR|NT|D0|D1)$/, error: "PAYE tax code format looks incorrect (e.g. 1257L)." },
    { key: "student_loan_plan", label: "Student loan plan", type: "select", choices: ["None", "Plan 1", "Plan 2", "Plan 4", "Postgraduate"] },
    { key: "auto_enrolment_pension", label: "Auto-enrolment pension", type: "select", choices: ["true", "false", "True", "False"] },
    { key: "sort_code", label: "Bank sort code", type: "text", placeholder: "123456 or 12-34-56", required: true, strip: "- ", pattern: /^\d{6}$/, error: "Sort code must be 6 digits (e.g. 123456 or 12-34-56)." },
  ],
  AU: [
    { key: "tfn", label: "TFN", type: "text", placeholder: "8-9 digits", required: true, strip: " ", pattern: /^\d{8,9}$/, error: "TFN must be 8 or 9 digits." },
    { key: "tfn_status", label: "TFN status", type: "select", choices: ["PROVIDED", "NOT_PROVIDED", "EXEMPTION"] },
    { key: "residency_status", label: "Residency status", type: "select", choices: ["RESIDENT", "FOREIGN_RESIDENT", "WORKING_HOLIDAY_MAKER"] },
    { key: "tax_free_threshold_claimed", label: "Tax-free threshold claimed", type: "select", choices: ["true", "false"] },
    { key: "medicare_levy_exemption", label: "Medicare levy exemption", type: "select", choices: ["FULL", "HALF"] },
    { key: "withholding_variation_pct", label: "Withholding variation (%)", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "Withholding variation must be a number." },
    { key: "extra_pay_calendar", label: "Extra-pay calendar (53/27-pay year)", type: "select", choices: ["53_WEEK", "27_FORTNIGHT"] },
    { key: "work_state", label: "State/territory of work", type: "select", upper: true, choices: ["NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT"] },
    { key: "help_stsl_debt", label: "HELP/STSL debt", type: "select", choices: ["true", "false"] },
    { key: "super_fund_usi", label: "Super fund USI", type: "text", upper: true, pattern: /^[A-Z0-9]{8,14}$/, error: "Super fund USI looks incorrect." },
    { key: "super_member_number", label: "Super member number", type: "text", pattern: /^[A-Za-z0-9]{1,20}$/, error: "Member number looks incorrect." },
    { key: "super_fund_name", label: "Super fund name", type: "text", pattern: /^[^<>{}\r\n]{2,100}$/, error: "Super fund name must be 2 to 100 characters." },
    { key: "tfn_declaration_signed", label: "TFN declaration signed on", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "TFN declaration date must be in YYYY-MM-DD format." },
    { key: "bsb_code", label: "BSB code", type: "text", placeholder: "6 digits", required: true, strip: "- ", pattern: /^\d{6}$/, error: "BSB code must be 6 digits (e.g. 123456 or 123-456)." },
  ],
  CA: [
    { key: "sin", label: "SIN", type: "text", placeholder: "9 digits", required: true, strip: "- ", pattern: /^\d{9}$/, error: "SIN must be 9 digits (e.g. 123-456-789)." },
    { key: "td1_claim_amount", label: "TD1 claim amount", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "TD1 claim amount must be a number." },
    { key: "provincial_td1_claim_amount", label: "Provincial/territorial TD1 claim amount", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "Provincial TD1 claim amount must be a number." },
    { key: "qc_tp1015_claim_amount", label: "TP-1015.3-V claim amount (Quebec)", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "TP-1015.3-V claim amount must be a number." },
    { key: "td1_additional_tax", label: "TD1X additional tax per pay period", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "TD1X additional tax must be a number." },
    { key: "province", label: "Province of employment", type: "select", required: true, upper: true, choices: ["ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE", "YT", "NT", "NU"] },
    { key: "transit_number", label: "Bank transit number", type: "text", placeholder: "5 digits", pattern: /^\d{5}$/, error: "Transit number must be 5 digits." },
    { key: "financial_institution_number", label: "Financial institution number", type: "text", placeholder: "3 digits", pattern: /^\d{3}$/, error: "Financial institution number must be 3 digits." },
    { key: "cpp_qpp_election_status", label: "CPT30 CPP/QPP election", type: "select", upper: true, choices: ["ACTIVE", "STOPPED"] },
    { key: "cpp_election_effective_date", label: "CPP/QPP election effective date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Election effective date must be in YYYY-MM-DD format." },
    { key: "remote_work_agreement", label: "Full-time remote work agreement", type: "select", choices: ["true", "false", "True", "False"] },
    { key: "remote_attachment_province", label: "Remote attachment province", type: "select", upper: true, choices: ["ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE", "YT", "NT", "NU"] },
    { key: "remote_agreement_effective_from", label: "Remote agreement effective from", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Remote agreement effective date must be in YYYY-MM-DD format." },
  ],
  DE: [
    { key: "steuer_id", label: "Steuer-ID", type: "text", placeholder: "11 digits", required: true, strip: " ", pattern: /^\d{11}$/, error: "Steuer-ID must be exactly 11 digits." },
    { key: "rv_nummer", label: "RV-Nummer", type: "text", placeholder: "12 characters", upper: true, strip: " ", pattern: /^\d{8}[A-Z]\d{3}$/, error: "RV-Nummer must be 12 characters (8 digits, 1 letter, 3 digits)." },
    { key: "steuerklasse", label: "Steuerklasse", type: "select", required: true, upper: true, choices: ["I", "II", "III", "IV", "V", "VI"] },
    { key: "krankenkasse", label: "Krankenkasse", type: "text", required: true },
    // Payroll blocks without these two (statutory vs private health insurance; children for the long-term-care rate).
    { key: "health_insurance_status", label: "Health insurance (PUBLIC or PRIVATE)", type: "select", upper: true, choices: ["PUBLIC", "PRIVATE"] },
    { key: "health_fund_code", label: "Health fund code (as registered in Compliance)", type: "text", upper: true, pattern: /^[A-Za-z0-9_.-]{2,40}$/, error: "Health fund code is the code registered under Compliance > Germany > Health funds." },
    { key: "children_count", label: "Children (0 if none)", type: "text", placeholder: "0", pattern: /^\d{1,2}$/, error: "Children must be a whole number (0 if none)." },
    { key: "iban", label: "IBAN", type: "text", placeholder: "DE + 20 digits", required: true, upper: true, strip: " ", pattern: /^DE\d{20}$/, error: "Germany IBAN must be DE followed by 20 digits." },
    { key: "bic", label: "BIC", type: "text", upper: true, strip: " ", pattern: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, error: "BIC must be 8 or 11 characters." },
  ],
  FR: [
    { key: "nir", label: "NIR", type: "text", placeholder: "15 digits", required: true, strip: " ", pattern: /^\d{15}$/, error: "NIR must be exactly 15 digits." },
    { key: "siret", label: "SIRET", type: "text", placeholder: "14 digits", strip: " ", pattern: /^\d{14}$/, error: "SIRET must be exactly 14 digits." },
    { key: "nif", label: "NIF (transfert)", type: "text", upper: true, strip: " ", pattern: /^[0-9A-Z]{12}$/, error: "FV/IFU-style foreign tax identifier is not valid (12 alphanumeric)." },
    { key: "iban", label: "IBAN", type: "text", placeholder: "FR + 25 characters", upper: true, strip: " ", pattern: /^FR\d{12}[0-9A-Z]{11}\d{2}$/, error: "France IBAN must be FR followed by 25 characters (12 digits, 11 alphanumeric, 2 digits)." },
    { key: "bic", label: "BIC", type: "text", upper: true, strip: " ", pattern: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, error: "BIC must be 8 or 11 characters." },
    // Facts payroll used to assume; now collected, and payroll blocks when one is missing (mirrors FREmployeeValidation).
    { key: "cadre", label: "Cadre", type: "select", upper: true, choices: ["YES", "NO"], aliases: { yes: "YES", no: "NO", cadre: "YES", "non-cadre": "NO" }, error: "Cadre must be YES or NO." },
    { key: "short_contract", label: "Short contract", type: "select", upper: true, choices: ["YES", "NO"], aliases: { yes: "YES", no: "NO" }, error: "Short contract must be YES or NO." },
    { key: "apprentice", label: "Apprentice", type: "select", upper: true, choices: ["YES", "NO"], aliases: { yes: "YES", no: "NO" }, error: "Apprentice must be YES or NO." },
    { key: "idcc_minimum", label: "IDCC conventional minimum (EUR / month)", type: "text", placeholder: "leave empty if none", strip: ", ", pattern: /^\d{1,7}(\.\d{1,2})?$/, error: "IDCC conventional minimum must be a monthly amount in EUR (up to 2 decimals)." },
    { key: "working_hours", label: "Monthly working hours (part-time)", type: "text", placeholder: "151.67", strip: " ", pattern: /^\d{1,3}(\.\d{1,2})?$/, error: "Monthly working hours must be a number such as 151.67; required for part-time employees." },
  ],
  IE: [
    { key: "ppsn", label: "PPSN", type: "text", required: true, upper: true, strip: " ", pattern: /^\d{7}[A-Z]?$/, error: "PPSN must be 7 digits (an optional trailing letter is accepted for non-individual registrations)." },
    { key: "employer_reference", label: "Employer Reference", type: "text", required: true, strip: " ", pattern: /^[A-Za-z0-9-]{3,32}$/, error: "Employer Reference must be 3-32 letters, digits or hyphens." },
    { key: "revenue_employment_id", label: "Revenue Employment Identifier", type: "text", upper: true, strip: " ", pattern: /^[A-Z0-9-]{3,64}$/, error: "Revenue Employment Identifier must be 3-64 letters, digits or hyphens." },
    { key: "prsi_class", label: "PRSI Class", type: "select", required: true, choices: ["A0", "AX", "AL", "A1"], error: "PRSI class must be one of A0, AX, AL, A1 (the certified launch cohort)." },
    { key: "prsi_exemption_reference", label: "PRSI Exemption Reference", type: "text", strip: " ", pattern: /^[A-Za-z0-9/._-]{3,64}$/, error: "PRSI exemption evidence reference looks incorrect." },
    { key: "usc_status", label: "USC Status", type: "select", choices: ["Standard", "Reduced", "Exempt"] },
    { key: "pension_scheme_reference", label: "Pension Scheme Reference", type: "text", upper: true, strip: " ", pattern: /^[A-Z0-9-]{3,64}$/, error: "Pension scheme reference must be 3-64 letters, digits or hyphens." },
    { key: "pension_qualifying_exemption_reference", label: "Qualifying Pension Exemption Reference", type: "text", upper: true, strip: " ", pattern: /^[A-Z0-9-]{3,64}$/, error: "Qualifying pension exemption must cite a scheme reference (IE-021 - a bare checkbox is not an exemption)." },
    { key: "pension_qualifying_exemption_effective_from", label: "Qualifying Pension Exemption Effective From", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Qualifying pension exemption effective date must be YYYY-MM-DD." },
    { key: "contracted_weekly_hours", label: "Contracted Weekly Hours", type: "text", required: true, strip: " ", pattern: /^\d{1,2}(\.\d{1,2})?$/, error: "Contracted weekly hours must be a number (IE-035 requires working-hours evidence for the minimum-wage check)." },
    { key: "sector_wage_order", label: "Sector Wage Order", type: "select", choices: ["NONE", "ERO", "SEO"] },
    { key: "emergency_week", label: "Emergency Tax Week (no RPN yet)", type: "text", placeholder: "1", strip: " ", pattern: /^([1-9]|[1-4]\d|5[0-3])$/, error: "Emergency week must be a whole number from 1 to 53 (1 for the first pay period without an RPN)." },
    { key: "myfuturefund_status", label: "MyFutureFund Status (as notified by NAERSA)", type: "select", upper: true, choices: ["NOT_ENROLLED", "ENROLLED", "SELF_EMPLOYED", "RETIRED", "SUSPENDED", "EXEMPT"] },
    { key: "iban", label: "IBAN", type: "text", placeholder: "IE + 20 characters", upper: true, strip: " ", pattern: /^IE\d{2}[A-Z]{4}\d{6}\d{8}$/, check: ibanPassesMod97, error: "Ireland IBAN must be 22 characters: IE, 2 check digits, a 4-letter bank code, the 6-digit sort code and the 8-digit account number (e.g. IE29 AIBK 9311 5212 3456 78), with valid check digits." }, // privacy-scan: allow (published IBAN-registry example)
    { key: "bic", label: "BIC", type: "text", upper: true, strip: " ", pattern: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, error: "BIC must be 8 or 11 characters." },
  ],
  // Caribbean production jurisdictions (2026-09-21, fields added
  // 2026-09-22) — matches backend/employee_validation.py's FIELD_SPECS
  // exactly. Every field is optional (not required) and uses the same
  // lenient pattern core/jurisdiction.py already uses for these 7
  // countries' EMPLOYER-level identifiers — none of the 7 engineering
  // specs confirm the exact current issuing form for the EMPLOYEE-level
  // identifier, so a strict pattern/requirement would risk rejecting a
  // real ID or blocking onboarding before a number is issued.
  // Bank-routing fields (ZP-MJR-2026-002, 2026-09-24) — mirrors
  // employee_validation.py exactly. Barbados/Cayman/Dominican Republic/
  // Guyana/Jamaica/Trinidad have no confirmed national bank-clearing code
  // format, so `bank_branch_code` is a lenient free-text field (same
  // discipline as the tax-ID fields above). Bahamas and Puerto Rico both
  // ride a NACHA-style 9-digit ACH routing rail, so they get
  // `ach_routing_number` instead, shaped like US's aba_routing_number.
  BB: [
    { key: "tamis_tin", label: "TAMIS TIN", type: "text", placeholder: "9-13 digits", pattern: /^\d{9,13}$/, error: "TAMIS TIN must be 9 to 13 digits." },
    { key: "nis_number", label: "Barbados NIS number", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NIS number looks incorrect." },
    { key: "bank_branch_code", label: "Bank/branch code", type: "text", pattern: /^[A-Za-z0-9-]{3,20}$/, error: "Bank/branch code looks incorrect." },
    // A47:001 Employee Declaration: shown on the form only, never used to work out PAYE.
    { key: "a47_personal_allowance", label: "A47: personal allowance claimed", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "A47 personal allowance must be an amount." },
    { key: "a47_other_claims", label: "A47: other claims", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "A47 other claims must be an amount." },
    { key: "a47_previous_employment", label: "A47: pay from previous employment this year", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "A47 pay from previous employment must be an amount." },
    { key: "a47_signed_date", label: "A47 declaration signed on", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "A47 signed date must be in YYYY-MM-DD format." },
  ],
  KY: [
    { key: "nib_member_number", label: "NIB member number", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NIB member number looks incorrect." },
    { key: "bank_branch_code", label: "Bank/branch code", type: "text", pattern: /^[A-Za-z0-9-]{3,20}$/, error: "Bank/branch code looks incorrect." },
    // Pension and health reports only: payroll never reads these, and the health premium is not deducted from pay.
    { key: "ky_status", label: "Caymanian or work-permit holder", type: "select", upper: true, choices: ["CAYMANIAN", "WORK_PERMIT"] },
    { key: "pension_member_number", label: "Pension member number", type: "text", pattern: /^[A-Za-z0-9-]{2,20}$/, error: "Pension member number looks incorrect." },
    { key: "health_insurer", label: "Health insurer", type: "text", pattern: /^[^<>{}\r\n]{2,100}$/, error: "Health insurer must be 2 to 100 characters." },
    { key: "health_policy_number", label: "Health policy number", type: "text", pattern: /^[A-Za-z0-9/-]{2,30}$/, error: "Health policy number looks incorrect." },
    { key: "health_effective_date", label: "Health cover start date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Health cover start date must be in YYYY-MM-DD format." },
    { key: "health_notice_date", label: "Health notice given to employee on", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Health notice date must be in YYYY-MM-DD format." },
    { key: "health_monthly_premium", label: "Monthly health premium", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "Monthly health premium must be an amount." },
    { key: "health_recovery_pct", label: "Share of premium recovered from employee (%, blank = 50)", type: "text", pattern: /^(100(\.0{1,2})?|\d{1,2}(\.\d{1,2})?)$/, error: "Share recovered from the employee must be a percentage from 0 to 100." },
  ],
  DO: [
    { key: "cedula", label: "Cédula", type: "text", placeholder: "000-0000000-0", pattern: /^\d{3}-\d{7}-\d{1}$/, error: "Cédula must be in the format 000-0000000-0." },
    { key: "nss", label: "TSS social security number (NSS, blank = cédula)", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NSS looks incorrect." },
    { key: "bank_branch_code", label: "Bank/branch code", type: "text", pattern: /^[A-Za-z0-9-]{3,20}$/, error: "Bank/branch code looks incorrect." },
  ],
  GY: [
    { key: "gra_tin", label: "GRA TIN", type: "text", placeholder: "7-10 digits", pattern: /^\d{7,10}$/, error: "GRA TIN must be 7 to 10 digits." },
    { key: "nis_number", label: "Guyana NIS number", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NIS number looks incorrect." },
    { key: "bank_branch_code", label: "Bank/branch code", type: "text", pattern: /^[A-Za-z0-9-]{3,20}$/, error: "Bank/branch code looks incorrect." },
  ],
  JM: [
    { key: "trn", label: "TRN", type: "text", placeholder: "123456789", strip: "-", pattern: /^\d{9}$/, error: "TRN must be 9 digits (e.g. 123456789 or 123-456-789)." },
    // Shown on the SO1 / NIS / NHT reports only (blank = the TRN is used).
    { key: "nis_number", label: "NIS number (blank = TRN)", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NIS number looks incorrect." },
    { key: "nht_number", label: "NHT number (blank = TRN)", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NHT number looks incorrect." },
    { key: "bank_branch_code", label: "Bank/branch code", type: "text", pattern: /^[A-Za-z0-9-]{3,20}$/, error: "Bank/branch code looks incorrect." },
  ],
  BS: [
    { key: "nib_number", label: "NIB number", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NIB number looks incorrect." },
    { key: "ach_routing_number", label: "ACH routing number", type: "text", placeholder: "9 digits", pattern: /^\d{9}$/, error: "ACH routing number must be exactly 9 digits." },
  ],
  TT: [
    { key: "bir_file_number", label: "BIR file number", type: "text", placeholder: "9-10 digits", pattern: /^\d{9,10}$/, error: "BIR file number must be 9 to 10 digits." },
    { key: "nibtt_number", label: "NIBTT number", type: "text", pattern: /^[A-Za-z0-9-]{4,20}$/, error: "NIBTT number looks incorrect." },
    { key: "bank_branch_code", label: "Bank/branch code", type: "text", pattern: /^[A-Za-z0-9-]{3,20}$/, error: "Bank/branch code looks incorrect." },
  ],
  PR: [
    { key: "ssn", label: "Social Security Number", type: "text", placeholder: "000-00-0000", pattern: /^\d{3}-?\d{2}-?\d{4}$/, error: "Social Security Number must be in the format 000-00-0000." },
    { key: "ach_routing_number", label: "ACH routing number", type: "text", placeholder: "9 digits", pattern: /^\d{9}$/, error: "ACH routing number must be exactly 9 digits." },
  ],
  // Singapore (ZP-SG-ENG-001 §10) — the CPF cohort facts the engine derives
  // the contribution table from; there is deliberately no rate field
  // (SG-029). Mirrors backend SGEmployeeValidation; SHG takes authority/HR
  // fund codes, never race/religion attributes (SG-015).
  SE: [
    { key: "swedish_id_number", label: "Personnummer / coordination number", type: "text", placeholder: "YYYYMMDD-XXXX", upper: true, strip: " ", pattern: /^(\d{6}|\d{8})[-+]?\d{4}$/, error: "Sweden identity number must be YYMMDD or YYYYMMDD followed by 4 digits (personnummer or coordination number), optionally separated by - (or + for a person aged 100 or over)." },
    { key: "employer_reference", label: "Employer Reference", type: "text", upper: true, pattern: /^[A-Za-z0-9-]{3,32}$/, error: "Employer Reference must be 3-32 letters, digits or hyphens." },
    { key: "residence_municipality_code", label: "Residence municipality code", type: "text", placeholder: "0180", pattern: /^\d{4}$/, error: "Residence municipality must be the 4-digit Skatteverket municipality code (SE-002 — never derived from workplace location)." },
    // Payroll facts (generated from the backend): the first declaration creates the SE statutory profile.
    ...REGISTRY_FIELD_SPECS.SE,
  ],
  IT: [
    { key: "codice_fiscale", label: "Codice fiscale", type: "text", placeholder: "RSSMRA85M01H501Q", upper: true, strip: " ", pattern: /^[A-Za-z0-9]{16}$/, error: "Codice fiscale must be 16 letters and digits (the check character is verified on save, IT-052)." },
    // Payroll facts (generated from the backend): the first declaration creates the IT statutory profile.
    ...REGISTRY_FIELD_SPECS.IT,
  ],
  SG: [
    { key: "nric_fin", label: "NRIC / FIN", type: "text", placeholder: "S1234567D", pattern: /^[STFGMstfgm]\d{7}[A-Za-z]$/, error: "NRIC/FIN must be a letter (S/T/F/G/M), 7 digits and a letter." },
    { key: "cpf_residency_status", label: "CPF residency status", type: "select", choices: ["SC", "SPR", "FOREIGN"] },
    { key: "spr_effective_date", label: "SPR effective date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "SPR effective date must be in YYYY-MM-DD format.", showWhen: (cf) => (cf?.cpf_residency_status || "").toUpperCase() === "SPR" },
    { key: "cpf_contribution_arrangement", label: "CPF contribution arrangement (SPR years 1-2)", type: "select", choices: ["GG", "FG", "FF"], showWhen: (cf) => (cf?.cpf_residency_status || "").toUpperCase() === "SPR" },
    { key: "work_pass_type", label: "Work pass", type: "select", choices: ["NONE", "EP", "S_PASS", "WORK_PERMIT"] },
    // MOM: S Pass levy liability runs from the day the pass is issued until it is cancelled or expires.
    { key: "work_pass_issue_date", label: "Work pass issue date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Work pass issue date must be in YYYY-MM-DD format.", showWhen: (cf) => !["", "NONE"].includes((cf?.work_pass_type || "").toUpperCase()) },
    { key: "work_pass_end_date", label: "Work pass cancellation / expiry date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Work pass end date must be in YYYY-MM-DD format.", showWhen: (cf) => !["", "NONE"].includes((cf?.work_pass_type || "").toUpperCase()) },
    // MOM: the levy stops 1 day before a CANCELLATION; the expiry-day rule is not published (levy then BLOCKS).
    { key: "work_pass_end_reason", label: "Work pass end reason", type: "select", choices: ["CANCELLED", "EXPIRED"], pattern: /^(CANCELLED|EXPIRED)$/, error: "Choose CANCELLED or EXPIRED.", showWhen: (cf) => Boolean(cf?.work_pass_end_date) },
    { key: "shg_funds", label: "SHG fund(s)", type: "text", placeholder: "NONE or e.g. MBMF,SINDA", pattern: /^\s*(NONE|(CDAC|ECF|MBMF|SINDA)(=\d{1,4}(\.\d{1,2})?)?(\s*,\s*(CDAC|ECF|MBMF|SINDA)(=\d{1,4}(\.\d{1,2})?)?)*)\s*$/i, error: "SHG funds must be NONE or a comma-separated list of CDAC, ECF, MBMF, SINDA — optionally with the SHG-instructed monthly amount, e.g. MBMF=10.00." },
    { key: "shg_evidence_ref", label: "SHG opt-out / alternate amount evidence ref.", type: "text", placeholder: "e.g. CDAC-OPTOUT-2026-014" },
    // MOM Work Permit levy classification (sector / skill / MOM-allocated tier) — the levy is never guessed without them.
    { key: "wp_sector", label: "MOM Work Permit sector", type: "select", choices: ["SERVICES", "MANUFACTURING", "CONSTRUCTION", "PROCESS", "MARINE_SHIPYARD"], showWhen: (cf) => (cf?.work_pass_type || "").toUpperCase() === "WORK_PERMIT" },
    { key: "wp_skill_level", label: "Work Permit skill level (R1 higher / R2 basic)", type: "select", choices: ["R1", "R2"], showWhen: (cf) => (cf?.work_pass_type || "").toUpperCase() === "WORK_PERMIT" },
    { key: "wp_levy_tier", label: "MOM levy tier (from the levy bill)", type: "select", choices: ["TIER_1", "TIER_2", "TIER_3", "NTS", "MYS_NAS_PRC", "OFFSITE", "NO_CERT", "ALL"], showWhen: (cf) => (cf?.work_pass_type || "").toUpperCase() === "WORK_PERMIT" },
    // Employment Act facts — Part 4 coverage is computed server-side from these and the basic salary.
    { key: "ea_workman", label: "Workman (mainly manual work)", type: "select", choices: ["YES", "NO"] },
    { key: "ea_manager_executive", label: "Manager / executive", type: "select", choices: ["YES", "NO"] },
    { key: "ea_contractual_weekly_hours", label: "Contractual weekly hours", type: "text", placeholder: "44", pattern: /^\d{1,2}(\.\d{1,2})?$/, error: "Contractual weekly hours must be a number, e.g. 44" },
    { key: "ea_rest_day", label: "Rest day", type: "select", choices: ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"] },
    { key: "ea_work_pattern", label: "Work pattern (MOM incomplete-month working days)", type: "select",
      choices: ["5_DAY", "5_5_DAY", "6_DAY"] },
    // Progressive Wage Model classification — the floor comes from the Active pack (Compliance Centre / preflight).
    { key: "pwm_sector", label: "PWM sector / Occupational PW", type: "select", choices: ["NONE", "CLEANING", "SECURITY", "LANDSCAPE", "LIFT_ESCALATOR", "RETAIL", "FOOD_SERVICES", "WASTE_MANAGEMENT", "OPW_ADMIN", "OPW_DRIVER"] },
    { key: "employment_class", label: "Employment class (SG-002 release scope)", type: "select", required: true,
      choices: ["STANDARD", "PLATFORM_WORKER", "SEAFARER", "OVERSEAS_ONLY", "EOR"] },
    { key: "statutory_change_effective_date", label: "Effective date of this statutory change (residency / work pass / EA status / SHG / class)", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Effective date must be in YYYY-MM-DD format." },
    { key: "pwm_group", label: "PWM group", type: "text", placeholder: "e.g. G1, OUTSOURCED, ALL", upper: true, showWhen: (cf) => !["", "NONE"].includes((cf?.pwm_sector || "").toUpperCase()) },
    { key: "pwm_job_level", label: "PWM job level", type: "text", placeholder: "e.g. GENERAL_INDOOR, OFFICER", upper: true, showWhen: (cf) => !["", "NONE"].includes((cf?.pwm_sector || "").toUpperCase()) },
  ],
  // Switzerland (ZP-CH-PAYROLL-001) — mirrors backend CHEmployeeValidation (AHV number EAN-13).
  CH: [
    {
      key: "ahv_number",
      label: "AHV/AVS number",
      type: "text",
      required: true,
      placeholder: "756.XXXX.XXXX.XX",
      strip: ". ",
      pattern: /^756\d{10}$/,
      error: "AHV number must be the 13-digit AHV/AVS number 756.XXXX.XXXX.XX from the AHV insurance card.",
    },
    // Salary account (backend bank_routing.py ROUTING_FIELDS.CH).
    { key: "iban", label: "IBAN", type: "text", placeholder: "CH + 19 characters", upper: true, strip: " ", pattern: /^CH\d{2}\d{5}[A-Z0-9]{12}$/, check: ibanPassesMod97, error: "Switzerland IBAN must be CH, 2 check digits, a 5-digit bank clearing number and 12 characters, with valid check digits." },
    { key: "bic", label: "BIC", type: "text", upper: true, strip: " ", pattern: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, error: "BIC must be 8 or 11 characters." },
    // Payroll facts (generated from the backend): the first declaration creates the CH statutory profile.
    ...REGISTRY_FIELD_SPECS.CH,
  ],
  // Saudi Arabia — mirrors backend SAEmployeeValidation: National ID (starts
  // with 1) or Iqama (starts with 2), both 10 digits; IBAN SA + 22.
  SA: [
    { key: "identity_type", label: "Identity type", type: "select", required: true, choices: ["NATIONAL_ID", "IQAMA"] },
    { key: "national_id_iqama", label: "National ID / Iqama", type: "text", placeholder: "10 digits", required: true, strip: " -", pattern: /^[12]\d{9}$/, check: saIdPassesCheck, error: "National ID (starts with 1) or Iqama (starts with 2) must be 10 digits, match the identity type and pass the check digit." },
    { key: "iban", label: "IBAN", type: "text", placeholder: "SA + 22 characters", upper: true, strip: " ", pattern: /^SA\d{4}[A-Z0-9]{18}$/, check: ibanPassesMod97, error: "Saudi Arabia IBAN must be SA, 2 check digits, a 2-digit bank code and 18 characters, with valid check digits." },
    // Payroll facts (generated from the backend): the first declaration creates the SA statutory profile (2026-12-10).
    ...REGISTRY_FIELD_SPECS.SA,
  ],
  // Netherlands — the server also runs the BSN eleven-test (elfproef); the
  // same check runs here so a typo is caught at entry.
  NL: [
    { key: "bsn", label: "BSN (Burgerservicenummer)", type: "text", placeholder: "9 digits", required: true, strip: ". -", pattern: /^\d{9}$/, check: bsnPassesElfproef, error: "BSN must be the 9-digit Burgerservicenummer and pass the eleven-test — check it against the identity document." },
    { key: "iban", label: "IBAN", type: "text", placeholder: "NL + 16 characters", upper: true, strip: " ", pattern: /^NL\d{2}[A-Z]{4}\d{10}$/, check: ibanPassesMod97, error: "Netherlands IBAN must be NL, 2 check digits, a 4-letter bank code and 10 digits, with valid check digits." },
    { key: "bic", label: "BIC", type: "text", upper: true, strip: " ", pattern: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, error: "BIC must be 8 or 11 characters." },
    // Payroll facts (generated from the backend): the first declaration creates the NL statutory profile.
    ...REGISTRY_FIELD_SPECS.NL,
  ],
  // Mexico — mirrors backend MXEmployeeValidation (ZP-MX-ENG-001 §12). Format only:
  // the CURP / NSS / CLABE check digits await their saved sources (S31–S33),
  // so nothing beyond length / character class is checked here either.
  MX: [
    { key: "rfc", label: "RFC (persona física)", type: "text", placeholder: "13 characters", upper: true, strip: " -", pattern: /^[A-ZÑ&]{4}[0-9]{6}[A-Z0-9]{3}$/, required: true, error: "RFC must be 13 characters: 4 letters, YYMMDD and a 3-character homoclave." },
    { key: "curp", label: "CURP", type: "text", placeholder: "18 characters", upper: true, strip: " -", pattern: /^[A-Z0-9]{18}$/, required: true, error: "CURP must be 18 letters or digits." },
    { key: "nss", label: "NSS (IMSS)", type: "text", placeholder: "11 digits", strip: " -", pattern: /^\d{11}$/, required: true, error: "NSS must be 11 digits." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.MX): CLABE on SPEI.
    { key: "clabe", label: "CLABE", type: "text", placeholder: "18 digits", strip: " -", pattern: /^\d{18}$/, error: "CLABE must be 18 digits." },
    // Payroll facts (generated from the backend): become a DRAFT Mexico statutory profile for a second user to approve.
    ...REGISTRY_FIELD_SPECS.MX,
  ],
  // Brazil — mirrors backend BREmployeeValidation (ZP-BR-ENG-001 Phase 4). CPF
  // and PIS/NIS are checked client-side with the same Modulo 11 check digits
  // the server enforces; the PIX key is validated server-side by type (its
  // value may be a CPF, CNPJ, e-mail, +55 phone or an EPV UUID), so only the
  // non-empty structure is checked here. Salary bank routing (bank_routing.py
  // ROUTING_FIELDS.BR) rides PIX / COMPE / agency / account.
  BR: [
    { key: "cpf", label: "CPF", type: "text", placeholder: "11 digits", required: true, strip: ". -", pattern: /^\d{11}$/, check: cpfPassesCheckDigits, error: "CPF must be 11 digits and satisfy the Modulo 11 check digits." },
    { key: "pis_nis", label: "PIS / NIS", type: "text", placeholder: "11 digits", required: true, strip: ". -", pattern: /^\d{11}$/, check: pisPassesCheckDigits, error: "PIS/NIS must be 11 digits and satisfy the Modulo 11 check digit." },
    { key: "rg_number", label: "RG (identity)", type: "text", placeholder: "4–20 characters", strip: ". -", pattern: /^[A-Za-z0-9]{4,20}$/, error: "RG must be 4 to 20 alphanumeric characters." },
    { key: "ctps_number", label: "CTPS number", type: "text", placeholder: "up to 15 digits", strip: " ", pattern: /^\d{1,15}$/, error: "CTPS number must be up to 15 digits." },
    { key: "ctps_series", label: "CTPS series", type: "text", placeholder: "up to 10 digits", strip: " ", pattern: /^\d{1,10}$/, error: "CTPS series must be up to 10 digits." },
    { key: "pix_key_type", label: "PIX key type", type: "select", choices: ["CPF", "CNPJ", "EMAIL", "PHONE", "RANDOM"] },
    { key: "pix_key", label: "PIX key", type: "text", placeholder: "CPF / CNPJ / e-mail / +55 phone / EPV UUID", pattern: /^\S+$/, check: (value, cf) => pixKeyPassesCheckDigits(value, cf?.pix_key_type), error: "PIX key looks incorrect." },
    { key: "bank_compe", label: "Bank COMPE", type: "text", placeholder: "3 digits", strip: " ", pattern: /^\d{3}$/, error: "COMPE bank code must be exactly 3 digits." },
    { key: "bank_agency", label: "Bank agency", type: "text", placeholder: "up to 5 digits", strip: " -", pattern: /^\d{1,5}$/, error: "Bank agency must be up to 5 digits." },
    { key: "bank_account", label: "Bank account", type: "text", placeholder: "up to 12 digits", strip: " -", pattern: /^\d{1,12}$/, error: "Bank account must be up to 12 digits." },
    { key: "bank_account_type", label: "Bank account type", type: "select", choices: ["CORRENTE", "POUPANCA"] },
    { key: "bank_ispb", label: "Bank ISPB", type: "text", placeholder: "8 digits", strip: " ", pattern: /^\d{8}$/, error: "ISPB must be exactly 8 digits." },
    { key: "bank_agency_digit", label: "Agency check digit", type: "text", upper: true, strip: " ", pattern: /^[0-9X]$/, error: "Agency check digit must be one digit or X." },
    { key: "bank_account_digit", label: "Account check digit", type: "text", upper: true, strip: " ", pattern: /^[0-9X]$/, error: "Account check digit must be one digit or X." },
  ],
  // South Africa — mirrors backend ZAEmployeeValidation. Exactly one of the ID
  // number or the passport is required (the server enforces the pair). The
  // SARS income-tax number is format-only: its check-digit rule is PENDING_G1.
  ZA: [
    { key: "national_id", label: "South African ID number", type: "text", placeholder: "13 digits", strip: " -", pattern: /^\d{13}$/, check: zaIdPassesCheck, error: "South African ID number must be 13 digits with a real YYMMDD date and a valid Luhn check digit." },
    { key: "passport_number", label: "Passport number (if no SA ID)", type: "text", placeholder: "6–20 letters/digits", upper: true, strip: " -", pattern: /^[A-Z0-9]{6,20}$/, check: (_value, cf) => !cf?.national_id, error: "Passport number must be 6–20 letters/digits, and only when no South African ID number is given." },
    { key: "tax_number", label: "SARS income-tax number", type: "text", placeholder: "10 digits", strip: " -", pattern: /^\d{10}$/, error: "SARS income-tax number must be 10 digits." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.ZA).
    { key: "branch_code", label: "Branch code", type: "text", placeholder: "6 digits", strip: " -", pattern: /^\d{6}$/, error: "Branch code must be 6 digits." },
    { key: "account_number", label: "Account number", type: "text", placeholder: "7–11 digits", strip: " -", pattern: /^\d{7,11}$/, error: "Account number must be 7-11 digits." },
    // Why the employee left, for the UI-19 (report only; payroll never reads it).
    { key: "za_ui19_reason", label: "UI-19 leaving reason (leavers only)", type: "select", choices: ["Resigned", "Dismissed", "Contract expired", "Retrenched", "Retired", "Deceased", "Constructive dismissal", "Insolvency / liquidation", "Maternity / adoption", "Illness / medically boarded", "Transfer to another branch", "Absconded", "Business closed", "Voluntary severance package", "Reduced working time", "Parental leave", "Commissioning parental"] },
    ...REGISTRY_FIELD_SPECS.ZA,
  ],
  // Poland — mirrors backend PLEmployeeValidation. PESEL and NIP are held ONLY
  // in the encrypted identifier vault (Poland statutory profile, spec §13) and
  // are refused as employee fields; ZUS filings need a vault PESEL or a
  // passport (payroll runs without one). plPeselIsValid / plNipIsValid serve the vault form.
  PL: [
    ...REGISTRY_FIELD_SPECS.PL,
    { key: "passport_number", label: "Passport number (if no PESEL)", type: "text", placeholder: "6–20 letters/digits", upper: true, strip: " -", pattern: /^[A-Z0-9]{6,20}$/, error: "Passport number must be 6–20 letters/digits." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.PL).
    { key: "iban", label: "IBAN", type: "text", placeholder: "PL + 26 digits", upper: true, strip: " ", pattern: /^PL\d{26}$/, check: ibanPassesMod97, error: "Poland IBAN must be PL followed by 26 digits with a valid check digit." },
  ],
  // Malaysia — mirrors backend MYEmployeeValidation. NRIC / TIN / EPF / SOCSO
  // numbers are held ONLY in the encrypted identifier vault and refused here.
  MY: [
    // Optional PCB / EPF facts (owner decision 2026-12-10): blank = Malaysian citizen, resident, category 1.
    ...REGISTRY_FIELD_SPECS.MY,
    { key: "passport_number", label: "Passport number (non-Malaysians)", type: "text", placeholder: "6–20 letters/digits", upper: true, strip: " -", pattern: /^[A-Z0-9]{6,20}$/, error: "Passport number must be 6–20 letters/digits." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.MY).
    { key: "swift_bic", label: "SWIFT / BIC", type: "text", placeholder: "8 or 11 characters", upper: true, strip: " ", pattern: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, error: "SWIFT/BIC must be 8 or 11 characters." },
    { key: "bank_account", label: "Account number", type: "text", placeholder: "6–20 digits", strip: " -", pattern: /^\d{6,20}$/, error: "Bank account number must be 6-20 digits." },
  ],
  // Belgium — mirrors backend BEEmployeeValidation: optional be_* facts + IBAN. NISS/INSZ is
  // held ONLY in the encrypted identifier vault (Phase 4) and is refused as
  // an employee field.
  BE: [
    // Optional Belgian facts (2026-12-11): blank = white-collar 495, joint committee 200, indefinite, 38 h.
    ...REGISTRY_FIELD_SPECS.BE,
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.BE).
    { key: "iban", label: "IBAN", type: "text", placeholder: "BE + 14 digits", upper: true, strip: " ", pattern: /^BE\d{14}$/, check: ibanPassesMod97, error: "Belgium IBAN must be BE followed by 14 digits with a valid check digit." },
  ],
  // United Arab Emirates — mirrors backend AEEmployeeValidation exactly.
  // Statutory values live in the AE pack; these are the routing facts only.
  AE: [
    { key: "nationality_category", label: "Nationality category", type: "select", required: true, upper: true,
      choices: ["EXPATRIATE", "UAE_NATIONAL", "GCC_NATIONAL"],
      aliases: { expat: "EXPATRIATE", emirati: "UAE_NATIONAL", national: "UAE_NATIONAL", gcc: "GCC_NATIONAL" },
      error: "Nationality category must be EXPATRIATE, UAE_NATIONAL or GCC_NATIONAL." },
    { key: "gcc_country", label: "GCC home country", type: "select", upper: true, choices: ["SA", "KW", "OM", "BH", "QA"],
      showWhen: (cf) => cf?.nationality_category === "GCC_NATIONAL",
      error: "GCC home country must be SA, KW, OM, BH or QA." },
    { key: "pension_scheme", label: "Pension scheme", type: "select", upper: true,
      choices: ["GPSSA_LAW_7_1999", "GPSSA_LAW_57_2023", "ADPF_IN_SERVICE", "ADPF_NEW_MEMBER", "GCC_EXTENSION", "NONE"],
      showWhen: (cf) => cf?.nationality_category === "UAE_NATIONAL" || cf?.nationality_category === "GCC_NATIONAL",
      // No bare "gpssa" / "adpf" shorthand: the cohort is authority-driven and
      // must be chosen explicitly (AE-017, AE-022), never guessed.
      aliases: { "law 7": "GPSSA_LAW_7_1999", "law 57": "GPSSA_LAW_57_2023", none: "NONE", "n-a": "NONE" },
      error: "Pension scheme must be a GPSSA, ADPF, GCC_EXTENSION or NONE value." },
    { key: "pension_contribution_salary", label: "Pension contribution salary (AED)", type: "text",
      placeholder: "15000.00", strip: ", ", pattern: /^\d{1,9}(\.\d{1,2})?$/,
      showWhen: (cf) => Boolean(cf?.pension_scheme) && cf.pension_scheme !== "NONE",
      error: "Pension contribution salary must be an amount in AED (up to 2 decimals)." },
    { key: "government_support_eligible", label: "Government support eligible", type: "select", upper: true,
      choices: ["YES", "NO"],
      showWhen: (cf) => ["GPSSA_LAW_7_1999", "GPSSA_LAW_57_2023"].includes(cf?.pension_scheme),
      error: "Government support eligible must be YES or NO." },
    { key: "eos_regime", label: "End-of-service regime", type: "select", upper: true,
      choices: ["TRADITIONAL", "SAVINGS_SCHEME"],
      showWhen: (cf) => cf?.nationality_category === "EXPATRIATE",
      aliases: { traditional: "TRADITIONAL", savings: "SAVINGS_SCHEME" },
      error: "End-of-service regime must be TRADITIONAL or SAVINGS_SCHEME." },
    { key: "savings_enrollment_date", label: "Savings scheme enrollment date", type: "date",
      showWhen: (cf) => cf?.eos_regime === "SAVINGS_SCHEME",
      error: "Savings enrollment date must be YYYY-MM-DD." },
    { key: "savings_enrollment_basic_wage", label: "Basic Wage at enrollment (AED)", type: "text",
      placeholder: "10000.00", strip: ", ", pattern: /^\d{1,9}(\.\d{1,2})?$/,
      showWhen: (cf) => cf?.eos_regime === "SAVINGS_SCHEME",
      error: "Basic Wage at enrollment must be an amount in AED (up to 2 decimals)." },
    { key: "work_pattern", label: "Work pattern", type: "select", upper: true, choices: ["FULL_TIME", "PART_TIME"],
      aliases: { full: "FULL_TIME", part: "PART_TIME" },
      error: "Work pattern must be FULL_TIME or PART_TIME." },
    { key: "emirates_id", label: "Emirates ID", type: "text", placeholder: "784199012345671", strip: "- ",
      pattern: /^784\d{12}$/, error: "Emirates ID must be 15 digits starting with 784." },
    // Report only (NZ / IE / HK / AE forms P1, 2027-01-01): the GPSSA pension report and the health insurance
    // register read these; payroll does not.
    { key: "gpssa_member_number", label: "GPSSA / pension member number", type: "text", pattern: /^[A-Za-z0-9/-]{3,30}$/,
      showWhen: (cf) => Boolean(cf?.pension_scheme) && cf.pension_scheme !== "NONE",
      error: "GPSSA member number looks incorrect." },
    { key: "work_emirate", label: "Emirate of work", type: "select", upper: true,
      choices: ["ABU_DHABI", "DUBAI", "SHARJAH", "AJMAN", "UMM_AL_QUWAIN", "RAS_AL_KHAIMAH", "FUJAIRAH"],
      error: "Choose the emirate the employee works in." },
    { key: "health_insurer", label: "Health insurer", type: "text", pattern: /^[^<>{}\r\n]{2,100}$/, error: "Health insurer must be 2 to 100 characters." },
    { key: "health_policy_number", label: "Health policy number", type: "text", pattern: /^[A-Za-z0-9/-]{2,30}$/, error: "Health policy number looks incorrect." },
    { key: "health_member_number", label: "Health insurance member / card number", type: "text", pattern: /^[A-Za-z0-9/-]{2,30}$/, error: "Health member number looks incorrect." },
    { key: "health_effective_date", label: "Health cover start date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Health cover start date must be in YYYY-MM-DD format." },
    { key: "health_expiry_date", label: "Health cover end date", type: "date", pattern: /^\d{4}-\d{2}-\d{2}$/, error: "Health cover end date must be in YYYY-MM-DD format." },
    { key: "health_annual_premium", label: "Annual health premium (AED, paid by the employer)", type: "text", pattern: /^\d+(\.\d{1,2})?$/, error: "Annual health premium must be an amount." },
    { key: "health_dependants", label: "Dependants covered", type: "text", pattern: /^\d{1,2}$/, error: "Dependants covered must be a number." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.AE).
    { key: "iban", label: "IBAN", type: "text", placeholder: "AE + 21 digits", upper: true, strip: " ", pattern: /^AE\d{21}$/, check: ibanPassesMod97, error: "UAE IBAN must be AE followed by 21 digits with a valid check digit." },
  ],
  // Spain — mirrors backend ESEmployeeValidation exactly (the server also
  // checks the NIF/NIE mod-23 check letter). Statutory values live in the ES
  // pack; these are the routing facts and Modelo 145 facts only.
  ES: [
    { key: "nif_nie", label: "NIF / NIE", type: "text", placeholder: "12345678Z or X1234567L", upper: true, strip: "- ",
      pattern: /^([0-9]{8}|[XYZ][0-9]{7})[A-Z]$/i, check: nifNieCheckLetterOk,
      error: "NIF/NIE must be 8 digits + letter (DNI) or X/Y/Z + 7 digits + letter (NIE) with a valid check letter." },
    { key: "naf_nuss", label: "Social Security number (NAF / NUSS)", type: "text", placeholder: "12 digits", strip: "/- ",
      pattern: /^\d{12}$/, error: "The Social Security number (NAF/NUSS) must be 12 digits." },
    { key: "contract_type", label: "Contract type", type: "select", required: true, upper: true,
      choices: ["INDEFINITE", "TEMPORARY"], aliases: { indefinido: "INDEFINITE", temporal: "TEMPORARY" },
      error: "Contract type must be INDEFINITE or TEMPORARY." },
    { key: "contract_end_date", label: "Contract end date", type: "date",
      showWhen: (cf) => cf?.contract_type === "TEMPORARY", error: "Contract end date must be YYYY-MM-DD." },
    { key: "short_contract_exception", label: "Short-contract surcharge exception", type: "select", upper: true,
      choices: ["YES", "NO"], showWhen: (cf) => cf?.contract_type === "TEMPORARY",
      error: "Short-contract exception must be YES or NO." },
    { key: "contribution_group", label: "Contribution group (1–11)", type: "select", required: true,
      choices: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"],
      error: "Contribution group must be 1 to 11." },
    { key: "work_pattern", label: "Work pattern", type: "select", upper: true, choices: ["FULL_TIME", "PART_TIME"],
      aliases: { full: "FULL_TIME", part: "PART_TIME" }, error: "Work pattern must be FULL_TIME or PART_TIME." },
    { key: "extra_pay_policy", label: "Extra payments (pagas extra)", type: "select", required: true, upper: true,
      choices: ["PRORATED_12", "SEPARATE_14"], error: "Extra payments must be PRORATED_12 or SEPARATE_14." },
    { key: "extra_pay_annual_amount", label: "Extra payments per year (EUR)", type: "text", placeholder: "4000.00",
      strip: ", ", pattern: /^\d{1,9}(\.\d{1,2})?$/, showWhen: (cf) => cf?.extra_pay_policy === "SEPARATE_14",
      error: "Extra payments per year must be an amount in EUR (up to 2 decimals)." },
    { key: "extra_pay_months", label: "Extra payment months", type: "text", placeholder: "6,12", strip: " ",
      pattern: /^\d{1,2}(,\d{1,2})*$/, showWhen: (cf) => cf?.extra_pay_policy === "SEPARATE_14",
      error: "Extra payment months must be month numbers such as 6,12." },
    { key: "overtime_kind", label: "Overtime kind", type: "select", upper: true, choices: ["OTHER", "FORCE_MAJEURE"],
      error: "Overtime kind must be OTHER or FORCE_MAJEURE." },
    { key: "at_ep_rate", label: "AT/EP premium rate (fraction, e.g. 0.015)", type: "text", placeholder: "0.015",
      pattern: /^0(\.\d{1,6})?$/, error: "AT/EP rate must be a fraction such as 0.015 (1.5%)." },
    { key: "family_situation", label: "Family situation (Modelo 145)", type: "select", choices: ["1", "2", "3"],
      error: "Family situation must be 1, 2 or 3." },
    { key: "children_count", label: "Children (Modelo 145)", type: "text", placeholder: "0", pattern: /^\d{1,2}$/,
      error: "Children must be a whole number." },
    { key: "children_under_3", label: "Children under 3", type: "text", placeholder: "0", pattern: /^\d{1,2}$/,
      error: "Children under 3 must be a whole number." },
    { key: "ascendants_count", label: "Ascendants (Modelo 145)", type: "text", placeholder: "0", pattern: /^\d{1,2}$/,
      error: "Ascendants must be a whole number." },
    { key: "disability_degree", label: "Disability degree", type: "select", upper: true,
      choices: ["NONE", "33_TO_64", "65_PLUS"], error: "Disability degree must be NONE, 33_TO_64 or 65_PLUS." },
    { key: "irpf_voluntary_rate", label: "Voluntary higher IRPF rate (%)", type: "text", placeholder: "15",
      pattern: /^\d{1,2}(\.\d{1,2})?$/, error: "Voluntary IRPF rate must be a percentage such as 15 or 15.5." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.ES).
    { key: "iban", label: "IBAN", type: "text", placeholder: "ES + 22 digits", upper: true, strip: " ", pattern: /^ES\d{22}$/, check: ibanPassesMod97, error: "Spain IBAN must be ES followed by 22 digits with a valid check digit." },
  ],
  // Hong Kong — mirrors backend HKEmployeeValidation (the server also checks
  // the HKID check digit). Collected only for IR56 forms / eMPF (HK-022).
  HK: [
    { key: "hkid", label: "HKID", type: "text", placeholder: "A123456(3)", upper: true, strip: " ", pattern: /^[A-Z]{1,2}[0-9]{6}\(?[0-9A]\)?$/i, error: "HKID must look like A123456(3) — one or two letters, six digits and a check digit." },
    { key: "passport_number", label: "Passport number (if no HKID)", type: "text", upper: true, strip: " ", pattern: /^[A-Z0-9]{5,20}$/i, error: "Passport number must be 5–20 letters/digits." },
    { key: "passport_country", label: "Passport issuing country", type: "text", upper: true, pattern: /^[A-Z]{2,3}$/i, error: "Passport issuing country must be a 2- or 3-letter code.", showWhen: (cf) => Boolean(cf?.passport_number) },
    { key: "mpf_member_account", label: "eMPF / MPF member account", type: "text", pattern: /^[A-Za-z0-9-]{4,30}$/, error: "eMPF / MPF member account number looks incorrect." },
    // Salary bank routing (backend bank_routing.py ROUTING_FIELDS.HK): HKICL clearing + branch codes.
    { key: "bank_code", label: "Bank (clearing) code", type: "text", placeholder: "004", pattern: /^\d{3}$/, error: "Hong Kong bank code must be 3 digits." },
    { key: "branch_code", label: "Branch code", type: "text", placeholder: "123", pattern: /^\d{3}$/, error: "Hong Kong branch code must be 3 digits." },
    ...REGISTRY_FIELD_SPECS.HK,
  ],
  // Japan / New Zealand — vault-only identifiers (My Number / IRD number). Their declared payroll facts are GENERATED from the
  // backend (registryFields.generated.js) and become DRAFT statutory profiles that a different user approves.
  JP: [...REGISTRY_FIELD_SPECS.JP],
  NZ: [...REGISTRY_FIELD_SPECS.NZ],
};

// The one identifier per country that must be unique across employees —
// mirrors each strategy's duplicate_field in employee_validation.py (India's
// PAN is its own column, checked the same way server-side).
export const DUPLICATE_ID_FIELDS = {
  US: "ssn", UK: "nino", AU: "tfn", CA: "sin", DE: "steuer_id", IE: "ppsn", SG: "nric_fin",
  HK: "hkid", SE: "swedish_id_number", IT: "codice_fiscale", CH: "ahv_number", SA: "national_id_iqama",
  NL: "bsn", MX: "curp", BR: "cpf", PL: "passport_number", MY: "passport_number", ES: "nif_nie",
};

// Every jurisdiction's compliance field, flattened into one list — used to
// build the wide bulk-import template/export sheet (one column per field,
// across every country) so the two never drift out of sync.
export const COMPLIANCE_SPECS = Object.entries(COUNTRY_FIELD_SPECS).flatMap(([country, specs]) =>
  specs.map((spec) => ({ ...spec, country }))
);

// The statutory columns an Employees export needs: only those of the countries its employees are in (an India-only
// export carries India's columns, not 30+ empty ones of other countries).
export function exportComplianceSpecs(countryCodes) {
  const codes = new Set([...(countryCodes || [])].map((c) => String(c || "").trim().toUpperCase()).filter(Boolean));
  return COMPLIANCE_SPECS.filter((spec) => codes.has(spec.country));
}

// Column headers carry a "(CC)" suffix purely so a human scanning 30+
// columns can tell them apart at a glance — the bulk-import parser's
// import reads the suffix (employeeImportHeaders.resolveHeadingTarget): a
// column of ANOTHER country stays that country's, never one of the imported
// country's own fields; the label itself is matched without it.
export function complianceColumnHeader(spec) {
  return `${spec.label} (${spec.country})`;
}

// Mirrors the server's Strategy.validate() (employee_validation.py) so the
// bulk-import preview and EmployeeForm show the same failure causes the
// API would return. Order of checks matches the server exactly: clean →
// strip_chars → uppercase → choices → pattern. Returns a list of messages;
// empty means valid. The server remains authoritative and re-validates.
// Spreadsheet values people actually type, mapped onto each field's allowed
// values — mirrors employee_validation.py's _normalize_spec_value exactly
// (the server applies the same rules, so the preview and the import agree).
// Returns "" for a "no value" placeholder (N/A, -, nil …).
const BLANK_WORDS = new Set(["n/a", "na", "n.a.", "-", "--", "nil", "not applicable", "not applicable.", "null"]);
const TRUE_WORDS = new Set(["true", "yes", "y", "1", "checked", "x", "on"]);
const FALSE_WORDS = new Set(["false", "no", "n", "0", "unchecked", "off"]);
const choiceKey = (v) => String(v).trim().toLowerCase().replace(/[\s_-]+/g, " ");

export function normalizeComplianceValue(spec, value) {
  if (value === undefined || value === null) return "";
  if (value instanceof Date && !isNaN(value)) return value.toISOString().slice(0, 10);
  let raw = String(value).trim();
  if (!raw) return "";
  const choices = spec.choices || null;
  const lowered = raw.toLowerCase();
  if (BLANK_WORDS.has(lowered) || (lowered === "none" && !(choices || []).some((c) => c.toLowerCase() === "none"))) return "";
  const isExactChoice = Boolean(choices && choices.includes(raw));
  if (!isExactChoice && typeof spec.aliases === "function") {
    const mapped = spec.aliases(raw);
    if (mapped != null) raw = mapped;
  } else if (!isExactChoice && spec.aliases) {
    raw = spec.aliases[choiceKey(raw)] || raw;
  }
  if (choices && choices.every((c) => ["true", "false"].includes(c.toLowerCase()))) {
    if (TRUE_WORDS.has(lowered)) return "true";
    if (FALSE_WORDS.has(lowered)) return "false";
  }
  if (choices && !choices.includes(raw)) {
    const match = choices.find((c) => choiceKey(c) === choiceKey(raw));
    if (match) return match;
  }
  if (spec.type === "date") {
    const m = raw.match(/^(\d{4})[/.](\d{1,2})[/.](\d{1,2})$/) || raw.match(/^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?$/);
    if (m) return `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
  }
  return raw;
}

// A country's compliance fields with every value normalized; placeholders dropped.
export function normalizeComplianceFields(countryCode, complianceFields) {
  const out = { ...(complianceFields || {}) };
  for (const spec of COUNTRY_FIELD_SPECS[countryCode] || []) {
    if (!(spec.key in out)) continue;
    const value = normalizeComplianceValue(spec, out[spec.key]);
    if (value === "") delete out[spec.key];
    else out[spec.key] = value;
  }
  return out;
}

// Spain — mirrors ESEmployeeValidation._validate_combination (the identifier
// shapes and check letter are in the field specs above).
function validateSpainCombinations(complianceFields) {
  const v = normalizeComplianceFields("ES", complianceFields);
  const errors = [];
  if (v.contract_type === "TEMPORARY" && !v.contract_end_date) {
    errors.push("contract_end_date is required for a TEMPORARY contract.");
  }
  if (v.short_contract_exception && v.contract_type !== "TEMPORARY") {
    errors.push("short_contract_exception applies only to TEMPORARY contracts.");
  }
  if (v.extra_pay_policy === "SEPARATE_14") {
    if (!v.extra_pay_annual_amount) errors.push("extra_pay_annual_amount is required when extra payments are paid separately.");
    if (!v.extra_pay_months) errors.push("extra_pay_months (for example 6,12) is required when extra payments are paid separately.");
  }
  const months = String(v.extra_pay_months || "").replace(/\s/g, "");
  if (months && /^\d{1,2}(,\d{1,2})*$/.test(months) && months.split(",").some((m) => Number(m) < 1 || Number(m) > 12)) {
    errors.push("extra_pay_months must be between 1 and 12.");
  }
  if (v.children_under_3 && Number(v.children_under_3) > Number(v.children_count || 0)) {
    errors.push("children_under_3 cannot exceed children_count.");
  }
  return errors;
}

export function validateComplianceCombinations(countryCode, complianceFields) {
  if (countryCode === "ES") return validateSpainCombinations(complianceFields);
  if (countryCode === "IN") {
    const v = normalizeComplianceFields("IN", complianceFields);
    return Boolean(v.guardian_name) !== Boolean(v.guardian_relationship)
      ? ["Guardian name and relationship go together: fill in both, or leave both blank."] : [];
  }
  if (countryCode !== "AE") return [];
  const v = normalizeComplianceFields("AE", complianceFields);
  const errors = [];
  const nationality = v.nationality_category;
  const scheme = v.pension_scheme;
  const uaeSchemes = ["GPSSA_LAW_7_1999", "GPSSA_LAW_57_2023", "ADPF_IN_SERVICE", "ADPF_NEW_MEMBER"];
  const gpssaSchemes = ["GPSSA_LAW_7_1999", "GPSSA_LAW_57_2023"];
  if (nationality === "GCC_NATIONAL") {
    if (!v.gcc_country) errors.push("gcc_country is required for a GCC national.");
    if (scheme && scheme !== "GCC_EXTENSION") errors.push("A GCC national's pension_scheme is GCC_EXTENSION.");
    if (!scheme) errors.push("A GCC national needs pension_scheme GCC_EXTENSION (blank is not accepted).");
    if (!v.pension_contribution_salary) errors.push("pension_contribution_salary is required for a GCC national.");
  } else if (v.gcc_country) {
    errors.push("gcc_country applies only to GCC nationals.");
  }
  if (nationality === "UAE_NATIONAL" && !uaeSchemes.includes(scheme)) {
    errors.push("A UAE national needs a GPSSA or ADPF pension_scheme.");
  }
  if (nationality === "EXPATRIATE" && scheme && scheme !== "NONE") {
    errors.push("An expatriate has no pension_scheme (end-of-service benefit applies instead).");
  }
  if (scheme && scheme !== "NONE" && !v.pension_contribution_salary) {
    errors.push("pension_contribution_salary is required when a pension scheme applies.");
  }
  if (["YES", "Y", "TRUE", "1"].includes(String(v.government_support_eligible || "").trim().toUpperCase()) && !gpssaSchemes.includes(scheme)) {
    errors.push("government_support_eligible applies only to GPSSA schemes.");
  }
  if (nationality === "EXPATRIATE" && !v.eos_regime) {
    errors.push("eos_regime (TRADITIONAL or SAVINGS_SCHEME) is required for an expatriate.");
  }
  if (["UAE_NATIONAL", "GCC_NATIONAL"].includes(nationality) && v.eos_regime) {
    errors.push("eos_regime applies only to expatriates (nationals are covered by their pension scheme).");
  }
  if (v.eos_regime === "SAVINGS_SCHEME" && !(v.savings_enrollment_date && v.savings_enrollment_basic_wage)) {
    errors.push("savings_enrollment_date and savings_enrollment_basic_wage are required on the savings scheme.");
  }
  return errors;
}

export function validateComplianceFields(countryCode, complianceFields) {
  const countryName = COUNTRIES.find((c) => c.code === countryCode)?.name || countryCode;
  const errors = [];
  for (const spec of COUNTRY_FIELD_SPECS[countryCode] || []) {
    let raw = normalizeComplianceValue(spec, complianceFields?.[spec.key]);
    if (!raw) {
      if (spec.required) errors.push(`${spec.label} is required for ${countryName} employees.`);
      continue;
    }
    if (spec.strip) {
      for (const ch of spec.strip) raw = raw.split(ch).join("");
    }
    if (spec.upper) raw = raw.toUpperCase();
    if (spec.choices && !spec.choices.includes(raw)) {
      errors.push(`${spec.label} must be one of: ${spec.choices.join(", ")} (got "${raw}").`);
      continue;
    }
    // Sensitive identifiers come back from the API masked (e.g. S****567D);
    // a round-tripped mask is resolved server-side against the stored value.
    if (spec.pattern && !raw.includes("*") && (!spec.pattern.test(raw) || (spec.check && !spec.check(raw, complianceFields)))) {
      errors.push(`${spec.error} (got "${raw}")`);
    }
  }
  errors.push(...validateComplianceCombinations(countryCode, complianceFields));
  return errors;
}
