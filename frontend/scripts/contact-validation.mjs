#!/usr/bin/env node
/**
 * Employee email / phone rules in the UI (src/utils/contactValidation.js),
 * evaluated against the same examples as the server tests
 * (backend/tests/test_employee_contact_validation.py), plus source checks
 * that every employee entry point uses them.
 */
import { readFileSync } from "node:fs";
import { resolve, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const SRC = resolve(__dirname, "..", "src");
const read = (p) => readFileSync(resolve(SRC, p), "utf-8");
const cv = await import(pathToFileURL(resolve(SRC, "utils/contactValidation.js")).href);

let passed = 0;
const failures = [];
function check(name, ok) {
  if (ok) passed += 1;
  else failures.push(name);
}

for (const v of ["98765 43210", "07700 900123", "(415) 555-0123", "0044 7700 900123", "+44 7700 900123", "+592 222 1234", ""]) {
  check(`phone accepted: "${v}"`, cv.phoneError(v) === null);
}
for (const v of ["98765abc10", "+44 7700 9OO123", "call me", "#123", "98765/43210"]) {
  check(`phone letters/symbols rejected: "${v}"`, cv.phoneError(v) === cv.PHONE_BAD_CHARACTERS);
}
for (const v of ["+1 555", "+1234567890123456", "12"]) {
  check(`phone bad length rejected: "${v}"`, cv.phoneError(v) === cv.PHONE_INVALID);
}
check("email normalised", cv.normalizeEmail("  John.Doe@Example.COM ") === "john.doe@example.com");
for (const v of ["john.doe@example.com", "n@test.example", "priya@acme.example.com", ""]) {
  check(`email accepted: "${v}"`, cv.emailError(v) === null);
}
for (const v of ["a@b", "a@@b.com", "a b@c.com", "a@b..com", "x@y.c0m", "@b.com", "a@.com", `${"a".repeat(65)}@b.com`]) {
  check(`email rejected: "${v}"`, cv.emailError(v) === cv.EMAIL_INVALID);
}
check("unchanged legacy value detected", cv.isUnchangedContact("Old Value", " old value ") && !cv.isUnchangedContact("a", "b"));

const form = read("modules/payroll/Payroll_Employees/EmployeeForm.jsx");
const bulk = read("modules/payroll/Payroll_Employees/EmployeeBulkImportModal.jsx");
const pub = read("pages/PublicFormPage.jsx");
check("EmployeeForm validates email and phone with the shared rules", form.includes("emailError(form.email)") && form.includes("phoneError(form.phone)"));
check("EmployeeForm phone input is type=tel", /type="tel"/.test(form));
check("EmployeeForm leaves unchanged legacy values alone", form.includes("isUnchangedContact(original?.phone, form.phone)"));
check("bulk import validates email and phone per row", bulk.includes("emailError(row.email)") && bulk.includes("phoneError(row.phone)"));
check("bulk import reads phone cells as text", bulk.includes('row.phone = String(row.phone ?? "").trim()'));
check("bulk template samples carry the country code", !/phone: "\d/.test(bulk));
check("public form checks email / phone answers", pub.includes("isContactField") && pub.includes("phoneError(v)"));

// ── Edit Organization (2026-12-24): jurisdiction locked, only changed profile fields sent ──
const ope = await import(pathToFileURL(resolve(SRC, "utils/orgProfileEdit.js")).href);
const orgRec = {
  name: "Acme Ltd", company_type: "Private", industry: "IT", address: "1 Road", city: "Pune",
  email: "old-style@legacy", phone: "call office", country: "India", currency: "INR", state: "Maharashtra",
  tax_identifiers: { PAN: "ABCDE1234F" },
};
const orgForm = ope.orgProfileForm(orgRec);
check("org edit form has no country / currency / state", !("country" in orgForm) && !("currency" in orgForm) && !("state" in orgForm));
check("org edit: nothing changed -> no changes", Object.keys(ope.orgProfileChanges(orgRec, orgForm, [{ key: "PAN" }])).length === 0);
const orgChanged = ope.orgProfileChanges(orgRec, { ...orgForm, name: " Acme Pvt Ltd ", city: "Pune ", email: "",
  country: "France", currency: "EUR", state: "Goa", taxIds: { PAN: "ABCDE1234G" } }, [{ key: "PAN" }]);
check("org edit: only changed fields, trimmed", orgChanged.name === "Acme Pvt Ltd" && !("city" in orgChanged));
check("org edit: cleared email is sent as null", orgChanged.email === null);
check("org edit: changes never carry country / currency / state",
  !("country" in orgChanged) && !("currency" in orgChanged) && !("state" in orgChanged));
check("org edit: changed tax ID only", orgChanged.taxIdentifiers && orgChanged.taxIdentifiers.PAN === "ABCDE1234G");
check("org edit: name required", ope.orgProfileErrors({ ...orgForm, name: "  " }, orgRec).name);
check("org edit: name max length", ope.orgProfileErrors({ ...orgForm, name: "x".repeat(201) }, orgRec).name);
check("org edit: unchanged legacy email / phone not re-checked", Object.keys(ope.orgProfileErrors(orgForm, orgRec)).length === 0);
check("org edit: new bad email / phone flagged", (() => {
  const e = ope.orgProfileErrors({ ...orgForm, email: "a@b", phone: "call me now" }, orgRec);
  return e.email === cv.EMAIL_INVALID && e.phone === cv.PHONE_BAD_CHARACTERS;
})());
check("org edit: server list errors read", ope.orgSaveErrorMessage({ response: { data: { detail: [{ msg: "bad email" }] } } }) === "bad email");
const orgPage = read("modules/organization-admin/OrganizationPage.jsx");
const orgSvc = read("service/orgAdminService.js");
check("org page shows the locked jurisdiction section", orgPage.includes("locked-section") && orgPage.includes("Organization jurisdiction is permanently fixed"));
check("org page has no currency dropdown or editable country", !orgPage.includes("getCurrencySelectOptions") && !orgPage.includes("editForm.country"));
check("org page disables Save with no changes", orgPage.includes("disabled={saving || !editDirty"));
check("org page asks before discarding typed changes", orgPage.includes('window.confirm("Discard your changes?")'));
check("org page keeps a failed save in the modal", orgPage.includes("setSaveError(orgSaveErrorMessage(err))"));
check("org service never sends country / currency / state",
  !/country:|currency:|state:/.test(orgSvc.slice(orgSvc.indexOf("ORG_PROFILE_API_KEYS"), orgSvc.indexOf("export const uploadOrganizationLogo"))));

// Tax & registration on Edit organization (2026-12-31): the numbers the reports ask for have a field in every country.
const jt = await import("../src/utils/jurisdictionTax.js");
const taxKeys = (country) => jt.getJurisdictionTaxFields(jt.getJurisdictionCode(country)).map((f) => f.key);
for (const [country, key] of [["Barbados", "nis_number"], ["Guyana", "nis_number"], ["Cayman Islands", "nib_employer_number"],
  ["Bahamas", "nib_employer_number"], ["Dominican Republic", "tss_employer_number"], ["Jamaica", "nht_employer_number"],
  ["Trinidad and Tobago", "nibtt_employer_number"], ["Puerto Rico", "hacienda_ein"], ["Canada", "payroll_account"], ["Singapore", "cpf_submission_number"]]) {
  check(`edit organization: ${country} has ${key}`, taxKeys(country).includes(key));
}
check("sign-up asks Singapore for its registration IDs only", jt.getRegistrationTaxFields("Singapore").map((f) => f.key).join() === "uen,cpf_submission_number");
check("no new mandatory number at sign-up in the added countries", ["BB", "KY", "DO", "GY", "JM", "BS", "TT", "PR", "SE", "IT", "SG", "CH", "BR", "JP", "NZ"]
  .every((c) => jt.getJurisdictionTaxFields(c).every((f) => !f.required)));

if (failures.length) {
  console.error(`contact-validation: ${failures.length} failed, ${passed} passed`);
  for (const f of failures) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log(`contact-validation: ${passed} checks passed`);
