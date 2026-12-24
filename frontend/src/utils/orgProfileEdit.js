/**
 * Edit Organization: which profile fields an Org Admin may change, what changed, and field errors.
 *
 * Country, currency and state are never part of this: the organization's jurisdiction drives tax,
 * statutory deductions and contributions, so they are shown read-only and the server refuses changes
 * (only support / a Super Admin can fill an empty country or change the state).
 */
import { emailError, phoneError } from "./contactValidation.js";

// Form key -> key read from the organization detail record.
export const EDITABLE_ORG_FIELDS = {
  name: "name",
  companyType: "company_type",
  industry: "industry",
  address: "address",
  city: "city",
  email: "email",
  phone: "phone",
};

export const ORG_NAME_MAX = 200;

const clean = (v) => String(v ?? "").trim();

export function orgProfileForm(org) {
  const form = {};
  Object.entries(EDITABLE_ORG_FIELDS).forEach(([key, src]) => { form[key] = org?.[src] || ""; });
  form.taxIds = { ...(org?.tax_identifiers || {}) };
  return form;
}

/** Only the fields that changed (trimmed). A cleared email is sent as null; other cleared fields as "". */
export function orgProfileChanges(org, form, taxFields = []) {
  const changes = {};
  Object.entries(EDITABLE_ORG_FIELDS).forEach(([key, src]) => {
    const now = clean(form?.[key]);
    if (now !== clean(org?.[src])) changes[key] = key === "email" && !now ? null : now;
  });
  const before = org?.tax_identifiers || {};
  const taxIdentifiers = {};
  taxFields.forEach((f) => {
    const now = clean((form?.taxIds || {})[f.key]);
    if (now !== clean(before[f.key])) taxIdentifiers[f.key] = now;
  });
  if (Object.keys(taxIdentifiers).length) changes.taxIdentifiers = taxIdentifiers;
  return changes;
}

/** Field errors for the editable fields: { name?, email?, phone? }. A stored email or phone that is
 *  left as it was is not re-checked, so an older value never blocks saving other fields. */
export function orgProfileErrors(form, org) {
  const errors = {};
  const name = clean(form?.name);
  if (!name) errors.name = "Organization name is required.";
  else if (name.length > ORG_NAME_MAX) errors.name = `Organization name can be at most ${ORG_NAME_MAX} characters.`;
  if (clean(form?.email) !== clean(org?.email)) {
    const email = emailError(form?.email);
    if (email) errors.email = email;
  }
  if (clean(form?.phone) !== clean(org?.phone)) {
    const phone = phoneError(form?.phone);
    if (phone) errors.phone = phone;
  }
  return errors;
}

/** A readable message from a failed save (string detail, or FastAPI's list of field problems). */
export function orgSaveErrorMessage(err) {
  const detail = err?.response?.data?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => d?.msg || String(d)).join(" ");
  }
  return err?.message || "Could not save the organization details. Please try again.";
}
