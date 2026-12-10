import { getTimezonesForCountryName } from "../../../utils/registrationRegions";
import { getJurisdictionTaxFields, validateJurisdictionTaxIds } from "../../../utils/jurisdictionTax";

// Per-step validation for the registration wizard. Returns {field: message}
// for the step's own fields only, so "Continue" never complains about a step
// the admin hasn't reached. The rules match what the old single-page form
// enforced through native `required` attributes, plus the API's password rule.

// Mirrors the API's registration rule (backend auth/schemas.py).
export const PASSWORD_CHECKS = [
  ["At least 12 characters", (p) => p.length >= 12],
  ["A letter", (p) => /[A-Za-z]/.test(p)],
  ["A number", (p) => /[0-9]/.test(p)],
  ["A symbol", (p) => /[^A-Za-z0-9]/.test(p)],
];
export const passwordOk = (p) => PASSWORD_CHECKS.every(([, test]) => test(p));

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isEmail(value) {
  return EMAIL_RE.test(String(value || "").trim());
}

// ── Input sanitizers ───────────────────────────────────────────────────────
// Applied as the admin types (and pastes) so a field never holds characters
// its type forbids. Letters are Unicode-aware so international names work.
const NAME_ALLOWED = /[^\p{L}\p{M}\s'.-]/gu;
const ORG_ALLOWED = /[^\p{L}\p{M}\p{N}\s&.,'()/-]/gu;
const PHONE_ALLOWED = /[^\d\s()-]/g;

export const MAX = {
  name: 60,
  city: 80,
  organization: 200,
  address: 200,
  taxNo: 40,
  password: 128,
};

export function sanitizeName(value) {
  return String(value ?? "").replace(NAME_ALLOWED, "");
}

export function sanitizeOrgName(value) {
  return String(value ?? "").replace(ORG_ALLOWED, "");
}

export function sanitizePhone(value) {
  return String(value ?? "").replace(PHONE_ALLOWED, "");
}

const FIELD_SANITIZERS = {
  firstName: sanitizeName,
  lastName: sanitizeName,
  city: sanitizeName,
  orgName: sanitizeOrgName,
  phoneNumber: sanitizePhone,
};

/** Strip characters a given field does not accept; pass other fields through. */
export function sanitizeField(field, value) {
  const sanitize = FIELD_SANITIZERS[field];
  return sanitize ? sanitize(value) : value;
}

const HAS_LETTER = /\p{L}/u;
const PHONE_HAS_INVALID = /[^\d\s()-]/;

/** Field order per step: the first failing field in this order gets focus. */
export const STEP_FIELDS = {
  1: ["orgName", "companyType", "industry", "country", "state", "city", "address", "taxNo"],
  2: ["firstName", "lastName", "adminEmail", "phone", "password", "timezone", "termsAccepted"],
};

export function validateOrganization(form) {
  const errors = {};
  if (!form.orgName.trim()) errors.orgName = "Enter your organization's name.";
  else if (form.orgName.trim().length > MAX.organization) errors.orgName = `Keep the organization name under ${MAX.organization} characters.`;
  if (!form.companyType) errors.companyType = "Select a company type.";
  if (!form.industry) errors.industry = "Select an industry.";
  if (!form.country) errors.country = "Select the country you run payroll in.";
  if (form.city.trim().length > MAX.city) errors.city = `Keep the city under ${MAX.city} characters.`;
  if (!form.address.trim()) errors.address = "Enter your organization's address.";
  else if (form.address.trim().length > MAX.address) errors.address = `Keep the address under ${MAX.address} characters.`;
  for (const err of validateJurisdictionTaxIds(form.country, form.taxIdentifiers)) {
    errors[`tax:${err.key}`] = err.message;
  }
  // A country's required sign-up ID (Germany: the Steuernummer payroll files
  // wage tax under) — the server refuses the registration without it too.
  for (const field of getJurisdictionTaxFields(form.country)) {
    if (field.required && !String(form.taxIdentifiers?.[field.key] || "").trim()) {
      errors[`tax:${field.key}`] = `Enter your ${field.label} — it is required for payroll in this country (e.g. ${field.example}).`;
    }
  }
  return errors;
}

export function validateAdministrator(form, { passwordless = false, emailEditable = true } = {}) {
  const errors = {};
  if (!form.firstName.trim()) errors.firstName = "Enter your first name.";
  else if (!HAS_LETTER.test(form.firstName)) errors.firstName = "Use letters for your first name.";
  else if (form.firstName.trim().length > MAX.name) errors.firstName = `Keep your first name under ${MAX.name} characters.`;
  if (!form.lastName.trim()) errors.lastName = "Enter your last name.";
  else if (!HAS_LETTER.test(form.lastName)) errors.lastName = "Use letters for your last name.";
  else if (form.lastName.trim().length > MAX.name) errors.lastName = `Keep your last name under ${MAX.name} characters.`;
  if (emailEditable) {
    if (!form.adminEmail.trim()) errors.adminEmail = "Enter your work email.";
    else if (!isEmail(form.adminEmail)) errors.adminEmail = "Enter a valid email address, like name@company.com.";
  }
  // Strip separators to judge length, but reject letters/symbols outright so
  // "abc1234" can't slip through as a 4-digit number.
  const digits = form.phoneNumber.replace(/\D/g, "");
  if (!form.phoneNumber.trim()) errors.phone = "Enter a phone number.";
  else if (PHONE_HAS_INVALID.test(form.phoneNumber)) errors.phone = "Enter a valid phone number — digits only.";
  else if (digits.length < 4 || digits.length > 15) errors.phone = "Enter a valid phone number.";
  if (!passwordless) {
    if (!form.password) errors.password = "Create a password.";
    else if (!passwordOk(form.password)) {
      errors.password = "Use at least 12 characters with a letter, a number and a symbol.";
    }
  }
  if (getTimezonesForCountryName(form.country).length > 0 && !form.timezone) {
    errors.timezone = "Select a timezone.";
  }
  if (!form.termsAccepted) errors.termsAccepted = "Accept the Terms of Service and Privacy Policy to continue.";
  return errors;
}

/** Errors for one step; steps 3 (review) and 4 (plan) have no fields of their own. */
export function validateStep(step, form, options) {
  if (step === 1) return validateOrganization(form);
  if (step === 2) return validateAdministrator(form, options);
  return {};
}

/** The first step (1..2) that still has errors, or null when both are complete. */
export function firstIncompleteStep(form, options) {
  if (Object.keys(validateOrganization(form)).length) return 1;
  if (Object.keys(validateAdministrator(form, options)).length) return 2;
  return null;
}
