import React, { useEffect, useState } from "react";
import {
  createEmployee, updateEmployee, EMPLOYMENT_TYPES, EMPLOYEE_STATUSES, DEPARTMENTS,
  getGermanyStatutoryConfigurationReadiness, getActivePolicy,
} from "../../../service/payrollService";
import { basicHraErrors, hasBasicHraSplit, specialAllowance, splitFromPolicy } from "./salarySplit";
import { COUNTRIES, COUNTRY_FIELD_SPECS } from "./countryFieldSpecs";
import { currencyInfoForCountry } from "../../../utils/currency";
import { bankFieldsFor, bankComplianceKeys, ifscWarning } from "./bankFieldsFor";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import PlanLimitMessage, { isPlanLimitError } from "../../../components/PlanLimitMessage";
import { emailError, phoneError, isUnchangedContact, normalizeEmail } from "../../../utils/contactValidation";

function emptyCompliance() {
  return {};
}

const EMPTY_FORM = {
  name: "",
  email: "",
  phone: "",
  department: DEPARTMENTS[0],
  designation: "",
  employmentType: EMPLOYMENT_TYPES[0],
  status: "Active",
  dateOfJoining: "",
  // Generic HR fact (not country-specific) — currently feeds Canada's
  // CPP/QPP age 18/70 gating and (once the switch is enabled) the UK
  // Automatic Enrolment assessment. Optional: absent for every existing
  // employee until entered here, exactly as before this field existed.
  dateOfBirth: "",
  ctc: "",
  bankName: "",
  bankAccountNumber: "",
  accountHolderName: "",
  bankBranch: "",
  ifscCode: "",
  panNumber: "",
  uan: "",
  // Filled from the org's primary entitled country (EntitledCountriesContext)
  // when the form opens — no hardcoded jurisdiction default.
  countryCode: "",
  complianceFields: emptyCompliance(),
  // UK RTI (ZP-TAX-UK-2026-27-001 §18 gap-closure Part 9, 2026-09-09) —
  // real top-level PayrollEmployee columns, NOT complianceFields entries
  // (unlike NINO/tax code above), since employee_validation.py's
  // Strategy classes don't govern them. FPS's Employee Details section
  // needs a home address for a new starter with no NINO match, plus the
  // starter declaration itself.
  addressLine1: "",
  addressLine2: "",
  addressTown: "",
  addressCounty: "",
  addressPostcode: "",
  starterDeclaration: "",
  // Canada TD1X (ZP-TAX-CA-2026-001 §18/§19) — real top-level
  // PayrollEmployee columns (like UK's address fields above), not
  // complianceFields entries, since the CRA commission formula needs
  // typed Decimal inputs rather than employee_validation.py's generic
  // string-pattern validation.
  td1xEstimatedAnnualCommission: "",
  td1xEstimatedAnnualExpenses: "",
};

// Why a date of birth matters for an employee of this country (2026-12-24). Countries not listed: age changes no deduction.
const DOB_NEEDED_FOR = {
  IN: "the senior citizen tax slabs (old regime)",
  UK: "the National Insurance category and the age-based minimum wage",
  CA: "the CPP age rules (18 and 70)",
  PL: "the under-26 income tax relief",
  MY: "the age-based EPF and SOCSO classes",
  TT: "the age-based NIS and income tax exemptions",
  BE: "the age-based minimum wage check",
  SG: "the CPF age band",
  HK: "MPF coverage (ages 18 to 64)",
  ZA: "the age tax rebates (65 and 75)",
  SE: "the age-based tax and employer contributions",
  CH: "the BVG pension and AHV age rules",
  NZ: "KiwiSaver employer contributions",
  JP: "long-term care insurance (age 40 to 64)",
  NL: "the AOW-age tax and premium rules",
  IE: "the age-based minimum wage",
};

function Field({ label, children, error }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{label}</span>
      {children}
      {error && <span className="mt-1.5 block text-[11px] font-semibold text-error">{error}</span>}
    </label>
  );
}

const inputClass =
  "w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground placeholder:text-foreground-muted focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200";

const selectClass =
  "w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200";

function validate(form, countryAllowed, original) {
  const errors = {};
  if (!form.countryCode) errors.countryCode = "Country is required";
  else if (!countryAllowed) errors.countryCode = "Your plan does not include this country";
  if (!form.name.trim()) errors.name = "Employee name is required";
  // Same rules as the server (utils/contactValidation.js). On an edit, a value
  // unchanged from the stored one is not re-checked, so a record saved before
  // these rules can still be edited.
  if (!form.email.trim()) errors.email = "Email is required";
  else if (!isUnchangedContact(original?.email, form.email)) {
    const err = emailError(form.email);
    if (err) errors.email = err;
  }
  if (form.phone && !isUnchangedContact(original?.phone, form.phone)) {
    const err = phoneError(form.phone);
    if (err) errors.phone = err;
  }
  if (!form.designation.trim()) errors.designation = "Designation is required";
  if (!form.dateOfJoining) errors.dateOfJoining = "Date of joining is required";
  if (!form.ctc || Number(form.ctc) <= 0) errors.ctc = "Enter a valid annual CTC";
  // India: annual Basic / HRA on the employee (same rules as the server); blank uses the Payroll Policy split.
  if (hasBasicHraSplit(form.countryCode)) Object.assign(errors, basicHraErrors(form.ctc, form.basic, form.hra));
  // The API returns PAN masked (e.g. A*****234F); an unchanged mask is resolved server-side.
  if (form.countryCode === "IN" && form.panNumber && !form.panNumber.includes("*") && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(form.panNumber.toUpperCase())) {
    errors.panNumber = "PAN format looks incorrect (e.g. ABCDE1234F)";
  }
  // Jurisdiction-specific field patterns (SSN, NINO, IBAN, etc.) are
  // validated authoritatively server-side by employee_validation.py's
  // Strategy classes — not re-implemented here, so there's exactly one
  // place that defines "valid" per country.
  return errors;
}

export default function EmployeeForm({ employee, onSaved, onCancel, currencyInfo, orgCountryCode, defaultCountryCode }) {
  const isEdit = Boolean(employee?.id);
  const entitlement = useEntitledCountries();
  // Country choices: only the org's ACTIVE entitled countries once the
  // entitlement list has loaded. Until then (or if it failed to load) the
  // full list is offered, exactly as before entitlements existed — the
  // server enforces the entitlement either way.
  const countryOptions = entitlement.loaded
    ? entitlement.entitledEmployeeCodes.map((code) => ({
        code,
        name:
          COUNTRIES.find((c) => c.code === code)?.name ||
          entitlement.countries.find((c) => toEmployeeCountryCode(c.code) === code)?.name ||
          code,
      }))
    : COUNTRIES;
  const fallbackCountry = entitlement.loaded
    ? (entitlement.isEntitled(entitlement.primaryEmployeeCode) ? entitlement.primaryEmployeeCode : countryOptions[0]?.code) || ""
    : defaultCountryCode || "";
  const [form, setForm] = useState(() => {
    if (employee) {
      return {
        ...EMPTY_FORM,
        ...employee,
        countryCode: employee.countryCode || fallbackCountry,
        complianceFields: employee.complianceFields || {},
      };
    }
    return { ...EMPTY_FORM, countryCode: fallbackCountry };
  });
  // The entitlement list can arrive after the form opened — adopt the
  // primary country then (React's "adjust state during render" pattern).
  if (!form.countryCode && fallbackCountry) {
    setForm((prev) => ({ ...prev, countryCode: fallbackCountry }));
  }
  // An existing employee whose country is no longer ACTIVE-entitled
  // (OVER_LIMIT after a downgrade, or not in the list) keeps it, read-only —
  // the country can't be switched here until the plan allows it.
  const originalCountry = employee?.countryCode || "";
  const countryLocked = isEdit && entitlement.loaded && Boolean(originalCountry) && !entitlement.isEntitled(originalCountry);
  const lockedStatus = countryLocked
    ? entitlement.countries.find((c) => toEmployeeCountryCode(c.code) === toEmployeeCountryCode(originalCountry))?.status
    : null;
  const countryName = (code) =>
    COUNTRIES.find((c) => c.code === code)?.name || countryOptions.find((c) => c.code === code)?.name || code;
  const [errors, setErrors] = useState({});
  const [saving, setSaving] = useState(false);
  // { message, trace } of the last failed save — trace lets a plan-limit
  // block render with an upgrade link instead of a bare string.
  const [submitError, setSubmitError] = useState(null);
  // Phase 8BF — disclosed onboarding gap closure: warn during Germany
  // employee creation if the GLOBAL statutory registries aren't published
  // yet, instead of the only prior signal being a fail-closed error at
  // actual payroll-run time. Never blocks saving the employee itself —
  // this is informational, and creating the employee record is always
  // safe regardless (see service.get_germany_statutory_configuration_readiness).
  const [germanyReadiness, setGermanyReadiness] = useState(null);
  // India salary structure: the organisation's Payroll Policy split pre-fills Basic / HRA for a new employee (and the
  // "Re-split from policy" link); once the admin types Basic or HRA the CTC no longer changes them.
  const [splitPct, setSplitPct] = useState({ basic: 50, hra: 20 });
  const [splitTouched, setSplitTouched] = useState(isEdit);
  const [germanyReadinessError, setGermanyReadinessError] = useState("");

  useEffect(() => {
    if (form.countryCode !== "DE") {
      setGermanyReadiness(null);
      setGermanyReadinessError("");
      return;
    }
    let cancelled = false;
    getGermanyStatutoryConfigurationReadiness()
      .then((res) => !cancelled && setGermanyReadiness(res))
      .catch((err) => !cancelled && setGermanyReadinessError(err.message || "Could not check Germany statutory configuration readiness."));
    return () => { cancelled = true; };
  }, [form.countryCode]);

  useEffect(() => {
    if (!hasBasicHraSplit(form.countryCode)) return;
    let cancelled = false;
    getActivePolicy()
      .then((p) => {
        if (cancelled || !p) return;
        setSplitPct({ basic: p.basicPct ?? 50, hra: p.hraPct ?? 20 });
      })
      .catch(() => {});                      // the platform default 50% / 20% stays
    return () => { cancelled = true; };
  }, [form.countryCode]);

  function update(field, value) {
    setForm((prev) => {
      const next = { ...prev, [field]: value };
      // A new India employee: Basic / HRA follow the CTC (policy split) until the admin types them.
      if (field === "ctc" && !splitTouched && hasBasicHraSplit(prev.countryCode)) {
        const split = splitFromPolicy(value, splitPct.basic, splitPct.hra);
        next.basic = value === "" ? "" : split.basic;
        next.hra = value === "" ? "" : split.hra;
      }
      return next;
    });
  }

  function updateSplit(field, value) {
    setSplitTouched(true);
    setForm((prev) => ({ ...prev, [field]: value }));
  }

  function resplitFromPolicy() {
    const split = splitFromPolicy(form.ctc, splitPct.basic, splitPct.hra);
    setSplitTouched(true);
    setForm((prev) => ({ ...prev, basic: split.basic, hra: split.hra }));
  }

  function updateCompliance(key, value) {
    setForm((prev) => ({ ...prev, complianceFields: { ...prev.complianceFields, [key]: value } }));
  }

  function handleCountryChange(code) {
    // Switching jurisdiction starts compliance fields fresh — a NINO typed
    // in under UK has no meaning once the employee is switched to DE.
    setForm((prev) => ({ ...prev, countryCode: code, complianceFields: {} }));
  }

  async function handleSubmit(e) {
    e.preventDefault();
    const countryAllowed = countryLocked || !entitlement.loaded || entitlement.isEntitled(form.countryCode);
    const validationErrors = validate(form, countryAllowed, employee);
    setErrors(validationErrors);
    if (Object.keys(validationErrors).length > 0) return;

    setSaving(true);
    setSubmitError(null);
    try {
      const isIndia = form.countryCode === "IN";
      const isUk = form.countryCode === "UK";
      const isCanada = form.countryCode === "CA";
      const payload = {
        ...form,
        ctc: Number(form.ctc),
        // India: annual Basic / HRA as set in Salary structure (blank: the server applies the Payroll Policy split).
        // Other countries keep what was loaded (the backend derives them from CTC whenever they're absent).
        ...(isIndia ? {
          basic: form.basic === "" || form.basic == null ? null : Number(form.basic),
          hra: form.hra === "" || form.hra == null ? null : Number(form.hra),
        } : {}),
        email: isUnchangedContact(employee?.email, form.email) ? form.email : normalizeEmail(form.email),
        phone: (form.phone || "").trim() !== "" ? form.phone.trim() : null,
        dateOfBirth: form.dateOfBirth !== "" ? form.dateOfBirth : null,
        bankName: form.bankName !== "" ? form.bankName : null,
        bankAccountNumber: form.bankAccountNumber !== "" ? form.bankAccountNumber : null,
        // Every country: name on the salary account and the bank's branch.
        accountHolderName: (form.accountHolderName || "").trim() || null,
        bankBranch: (form.bankBranch || "").trim() || null,
        // pan/uan/ifsc are India's dedicated columns — keep them null for
        // every other jurisdiction so switching an employee's country away
        // from India doesn't leave stray Indian identifiers on their record.
        ifscCode: isIndia && form.ifscCode !== "" ? form.ifscCode : null,
        uan: isIndia && form.uan !== "" ? form.uan : null,
        panNumber: isIndia && form.panNumber ? form.panNumber.toUpperCase() : null,
        complianceFields: isIndia ? form.complianceFields : form.complianceFields,
        // Address/starter declaration are UK's own dedicated columns —
        // same "null for every other jurisdiction" convention as above.
        addressLine1: isUk && form.addressLine1 !== "" ? form.addressLine1 : null,
        addressLine2: isUk && form.addressLine2 !== "" ? form.addressLine2 : null,
        addressTown: isUk && form.addressTown !== "" ? form.addressTown : null,
        addressCounty: isUk && form.addressCounty !== "" ? form.addressCounty : null,
        addressPostcode: isUk && form.addressPostcode !== "" ? form.addressPostcode : null,
        starterDeclaration: isUk && form.starterDeclaration !== "" ? form.starterDeclaration : null,
        // TD1X commission fields are Canada's own dedicated columns —
        // same "null for every other jurisdiction" convention as above.
        td1xEstimatedAnnualCommission: isCanada && form.td1xEstimatedAnnualCommission !== "" ? Number(form.td1xEstimatedAnnualCommission) : null,
        td1xEstimatedAnnualExpenses: isCanada && form.td1xEstimatedAnnualExpenses !== "" ? Number(form.td1xEstimatedAnnualExpenses) : null,
      };
      const saved = isEdit ? await updateEmployee(employee.id, payload) : await createEmployee(payload);
      onSaved?.(saved);
    } catch (err) {
      setSubmitError({
        message: err.message || "Something went wrong while saving. Please try again.",
        trace: err.trace || null,
      });
    } finally {
      setSaving(false);
    }
  }

  const complianceSpec = COUNTRY_FIELD_SPECS[form.countryCode] || [];
  // Routing/banking codes for the current jurisdiction (India's IFSC, or
  // the per-country compliance codes) render in the Bank details section
  // below — exclude them from the generic statutory list so they never
  // appear twice. See bankFieldsFor.js for the single source of truth.
  const bankingKeys = bankComplianceKeys(form.countryCode);
  const statutorySpec = complianceSpec.filter((spec) => !bankingKeys.includes(spec.key));

  return (
    <form onSubmit={handleSubmit} className="space-y-8">
      <div>
        <h3 className="text-[15px] font-bold text-foreground">Personal details</h3>
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Employee name" error={errors.name}>
            <input className={`${inputClass} ${errors.name ? "border-error focus:border-error focus:ring-error/20" : ""}`} value={form.name} onChange={(e) => update("name", e.target.value)} />
          </Field>
          <Field label="Email" error={errors.email}>
            <input type="email" className={`${inputClass} ${errors.email ? "border-error focus:border-error focus:ring-error/20" : ""}`} value={form.email} onChange={(e) => update("email", e.target.value)} />
          </Field>
          <Field label="Phone (optional)" error={errors.phone}>
            <input
              type="tel"
              inputMode="tel"
              autoComplete="tel"
              maxLength={25}
              placeholder="+44 7700 900123"
              className={`${inputClass} ${errors.phone ? "border-error focus:border-error focus:ring-error/20" : ""}`}
              value={form.phone ?? ""}
              onChange={(e) => update("phone", e.target.value)}
            />
          </Field>
          <Field label={DOB_NEEDED_FOR[form.countryCode] ? "Date of birth (recommended)" : "Date of birth (optional)"}>
            <input type="date" className={inputClass} value={form.dateOfBirth} max={new Date().toISOString().slice(0, 10)}
              onChange={(e) => update("dateOfBirth", e.target.value)} />
            {DOB_NEEDED_FOR[form.countryCode] && (
              <span className="mt-1.5 block text-[11px] text-foreground-muted">Needed for {DOB_NEEDED_FOR[form.countryCode]}.</span>
            )}
          </Field>
        </div>
      </div>

      <div className="border-t border-border pt-6">
        <h3 className="text-[15px] font-bold text-foreground">Employment</h3>
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Department">
            <select className={selectClass} value={form.department} onChange={(e) => update("department", e.target.value)}>
              {DEPARTMENTS.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
          </Field>
          <Field label="Designation" error={errors.designation}>
            <input className={`${inputClass} ${errors.designation ? "border-error focus:border-error focus:ring-error/20" : ""}`} value={form.designation} onChange={(e) => update("designation", e.target.value)} />
          </Field>
          <Field label="Employment type">
            <select className={selectClass} value={form.employmentType} onChange={(e) => update("employmentType", e.target.value)}>
              {EMPLOYMENT_TYPES.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          </Field>
          <Field label="Status">
            <select className={selectClass} value={form.status} onChange={(e) => update("status", e.target.value)}>
              {EMPLOYEE_STATUSES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </Field>
          <Field label="Date of joining" error={errors.dateOfJoining}>
            <input type="date" className={`${inputClass} ${errors.dateOfJoining ? "border-error focus:border-error focus:ring-error/20" : ""}`} value={form.dateOfJoining} onChange={(e) => update("dateOfJoining", e.target.value)} />
          </Field>
          <Field label="Country / jurisdiction" error={errors.countryCode}>
            {countryLocked ? (
              <>
                <div className={`${inputClass} bg-surface-muted`}>{countryName(form.countryCode)}</div>
                <span className="mt-1.5 block text-[11px] font-medium text-warning">
                  {lockedStatus === "OVER_LIMIT"
                    ? "This country is over your plan's country limit. The employee's other details can still be edited, but the country can't be changed here, and new employees and payroll in this country are paused until you upgrade."
                    : "This country isn't one of your organization's entitled countries, so it can't be changed here. Add it under Compliance > Countries (or upgrade your plan) to manage it."}
                </span>
              </>
            ) : entitlement.loaded && countryOptions.length === 1 ? (
              <div className={`${inputClass} bg-surface-muted`}>{countryOptions[0].name}</div>
            ) : entitlement.loaded && countryOptions.length === 0 ? (
              <span className="block text-[12px] text-warning">
                Your organization has no active countries. Add one under Compliance &gt; Countries before adding employees.
              </span>
            ) : (
              <select className={selectClass} value={form.countryCode} onChange={(e) => handleCountryChange(e.target.value)}>
                {!form.countryCode && <option value="">Select&hellip;</option>}
                {countryOptions.map((c) => (
                  <option key={c.code} value={c.code}>{c.name}</option>
                ))}
              </select>
            )}
          </Field>
        </div>
      </div>

      <div className="border-t border-border pt-6">
        <h3 className="text-[15px] font-bold text-foreground">Salary structure (annual)</h3>
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label={`CTC (${currencyInfoForCountry(form.countryCode, currencyInfo, orgCountryCode)?.symbol || ""})`} error={errors.ctc}>
            <input type="number" min="0" className={`${inputClass} ${errors.ctc ? "border-error focus:border-error focus:ring-error/20" : ""}`} value={form.ctc} onChange={(e) => update("ctc", e.target.value)} />
          </Field>
          {hasBasicHraSplit(form.countryCode) && (() => {
            const symbol = currencyInfoForCountry(form.countryCode, currencyInfo, orgCountryCode)?.symbol || "";
            const money = (v) => `${symbol}${(Number(v) || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
            const special = specialAllowance(form.ctc, form.basic, form.hra);
            return (
              <>
                <Field label={`Annual Basic (${symbol})`} error={errors.basic}>
                  <input type="number" min="0" step="0.01" className={`${inputClass} ${errors.basic ? "border-error focus:border-error focus:ring-error/20" : ""}`}
                    value={form.basic ?? ""} onChange={(e) => updateSplit("basic", e.target.value)} />
                </Field>
                <Field label={`Annual HRA (${symbol})`} error={errors.hra}>
                  <input type="number" min="0" step="0.01" className={`${inputClass} ${errors.hra ? "border-error focus:border-error focus:ring-error/20" : ""}`}
                    value={form.hra ?? ""} onChange={(e) => updateSplit("hra", e.target.value)} />
                </Field>
                <Field label={`Special Allowance (${symbol})`}>
                  <div className={`${inputClass} bg-surface-muted`} aria-readonly="true">{money(special)}</div>
                </Field>
                <div className="sm:col-span-2 flex flex-wrap items-center justify-between gap-2 text-[12px] text-foreground-muted">
                  <span>
                    Monthly: Basic {money((Number(form.basic) || 0) / 12)} · HRA {money((Number(form.hra) || 0) / 12)} · Special Allowance {money(special / 12)}.
                    {" "}Special Allowance is the rest of the CTC.
                  </span>
                  <button type="button" onClick={resplitFromPolicy} disabled={!Number(form.ctc)}
                    className="font-semibold text-primary hover:underline disabled:opacity-50 disabled:no-underline">
                    Re-split from policy ({Number(splitPct.basic)}% / {Number(splitPct.hra)}%)
                  </button>
                </div>
              </>
            );
          })()}
        </div>
      </div>

      <div className="border-t border-border pt-6">
        <h3 className="text-[15px] font-bold text-foreground">Bank details</h3>
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="Bank name">
            <input className={inputClass} value={form.bankName} onChange={(e) => update("bankName", e.target.value)} />
          </Field>
          <Field label="Bank account number">
            <input className={inputClass} value={form.bankAccountNumber} onChange={(e) => update("bankAccountNumber", e.target.value)} />
          </Field>
          <Field label="Account holder name">
            <input className={inputClass} maxLength={150} placeholder="Name on the salary account"
              value={form.accountHolderName || ""} onChange={(e) => update("accountHolderName", e.target.value)} />
          </Field>
          <Field label="Bank branch">
            <input className={inputClass} maxLength={150} placeholder={form.countryCode === "IN" ? "e.g. MG Road, Bengaluru" : "Branch name or area"}
              value={form.bankBranch || ""} onChange={(e) => update("bankBranch", e.target.value)} />
          </Field>
          {bankFieldsFor(form.countryCode).map((field) => {
            if (field.storage === "dedicated") {
              const value = form[field.formKey] || "";
              const warning = ifscWarning(value);
              return (
                <Field key={field.key} label={field.label}>
                  <input
                    className={inputClass}
                    placeholder={field.placeholder}
                    value={value}
                    onChange={(e) => update(field.formKey, e.target.value.toUpperCase())}
                  />
                  {warning && (
                    <span className="mt-1.5 block text-[11px] font-medium text-warning">{warning}</span>
                  )}
                </Field>
              );
            }
            return (
              <Field key={field.key} label={field.label}>
                <input
                  className={inputClass}
                  placeholder={field.placeholder}
                  value={form.complianceFields[field.formKey] || ""}
                  onChange={(e) => updateCompliance(field.formKey, field.upper ? e.target.value.toUpperCase() : e.target.value)}
                />
              </Field>
            );
          })}
        </div>
      </div>

      <div className="border-t border-border pt-6">
        <h3 className="text-[15px] font-bold text-foreground">
          Statutory details &mdash; {countryName(form.countryCode)}
        </h3>
        {form.countryCode === "DE" && germanyReadinessError && (
          <div className="mt-3 rounded-[10px] border border-warning/20 bg-warning/10 px-3.5 py-2.5 text-[12px] text-warning">
            Could not check Germany statutory configuration readiness: {germanyReadinessError}
          </div>
        )}
        {form.countryCode === "DE" && germanyReadiness && !germanyReadiness.ready && (
          <div className="mt-3 rounded-[10px] border border-warning/20 bg-warning/10 px-3.5 py-2.5 text-[12px] text-warning">
            <p className="font-bold">Germany statutory configuration is incomplete</p>
            <p className="mt-1">
              This employee can still be created, but Germany payroll will fail closed until a Super Admin
              publishes the missing registries (Compliance &gt; Germany statutory registries):
            </p>
            <ul className="mt-1.5 list-disc pl-4">
              {germanyReadiness.missing.map((item) => <li key={item}>{item}</li>)}
            </ul>
          </div>
        )}
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          {form.countryCode === "IN" && (
            <>
              <Field label="PAN number" error={errors.panNumber}>
                <input className={`${inputClass} ${errors.panNumber ? "border-error focus:border-error focus:ring-error/20" : ""}`} value={form.panNumber} onChange={(e) => update("panNumber", e.target.value.toUpperCase())} />
              </Field>
              <Field label="UAN (PF)">
                <input className={inputClass} value={form.uan} onChange={(e) => update("uan", e.target.value)} />
              </Field>
            </>
          )}
          {statutorySpec
            .filter((spec) => !spec.showWhen || spec.showWhen(form.complianceFields))
            .map((spec) =>
            spec.type === "select" ? (
              <Field key={spec.key} label={spec.label}>
                <select
                  className={selectClass}
                  value={form.complianceFields[spec.key] || ""}
                  onChange={(e) => updateCompliance(spec.key, e.target.value)}
                >
                  <option value="">Select&hellip;</option>
                  {spec.choices.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
              </Field>
            ) : (
              <Field key={spec.key} label={spec.label}>
                <input
                  type={spec.type === "date" ? "date" : "text"}
                  className={inputClass}
                  placeholder={spec.placeholder}
                  value={form.complianceFields[spec.key] || ""}
                  onChange={(e) => updateCompliance(spec.key, e.target.value)}
                />
              </Field>
            )
          )}
        </div>
        {form.countryCode === "US" && form.complianceFields.state_tax_jurisdiction && !form.complianceFields.w4_filing_status && (
          // Soft-required, non-blocking — some employees genuinely have no
          // filing status on file yet, so this warns rather than blocks
          // save. A blank filing status resolves to $0 federal withholding
          // with no signal anywhere today (found 2026-09-15
          // onboarding-guidance audit).
          <div className="mt-4 rounded-[12px] bg-warning/10 border border-warning/30 px-4 py-3 text-[12px] text-warning">
            This employee&apos;s state is set but no W-4 filing status is on file — federal (and possibly state)
            withholding will calculate as $0 until one is entered.
          </div>
        )}
      </div>

      {form.countryCode === "UK" && (
        <div className="border-t border-border pt-6">
          <h3 className="text-[15px] font-bold text-foreground">RTI details &mdash; home address &amp; starter declaration</h3>
          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label="Address line 1">
              <input className={inputClass} value={form.addressLine1} onChange={(e) => update("addressLine1", e.target.value)} />
            </Field>
            <Field label="Address line 2">
              <input className={inputClass} value={form.addressLine2} onChange={(e) => update("addressLine2", e.target.value)} />
            </Field>
            <Field label="Town/City">
              <input className={inputClass} value={form.addressTown} onChange={(e) => update("addressTown", e.target.value)} />
            </Field>
            <Field label="County">
              <input className={inputClass} value={form.addressCounty} onChange={(e) => update("addressCounty", e.target.value)} />
            </Field>
            <Field label="Postcode">
              <input className={inputClass} value={form.addressPostcode} onChange={(e) => update("addressPostcode", e.target.value.toUpperCase())} />
            </Field>
            <Field label="Starter declaration">
              <select className={selectClass} value={form.starterDeclaration} onChange={(e) => update("starterDeclaration", e.target.value)}>
                <option value="">Not a new starter / not applicable</option>
                <option value="A">A &mdash; First job since last 6 April</option>
                <option value="B">B &mdash; Only job, but had another since last 6 April</option>
                <option value="C">C &mdash; Has another job or pension</option>
              </select>
            </Field>
          </div>
        </div>
      )}

      {form.countryCode === "CA" && (
        <div className="border-t border-border pt-6">
          <h3 className="text-[15px] font-bold text-foreground">TD1X &mdash; commission employees</h3>
          <p className="mt-1 text-[12px] text-foreground-muted">
            Only applies if this employee has filed a TD1X commission declaration. Leave blank for a regular (non-commission) employee.
          </p>
          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label="Estimated annual commission income">
              <input
                type="number" min="0" step="0.01" className={inputClass}
                value={form.td1xEstimatedAnnualCommission}
                onChange={(e) => update("td1xEstimatedAnnualCommission", e.target.value)}
              />
            </Field>
            <Field label="Estimated annual commission expenses">
              <input
                type="number" min="0" step="0.01" className={inputClass}
                value={form.td1xEstimatedAnnualExpenses}
                onChange={(e) => update("td1xEstimatedAnnualExpenses", e.target.value)}
              />
            </Field>
          </div>
        </div>
      )}

      {submitError && (isPlanLimitError(submitError) ? (
        <PlanLimitMessage message={submitError.message} trace={submitError.trace} />
      ) : (
        <div className="rounded-[12px] bg-error/10 px-4 py-3 text-[13px] text-error border border-error/20">
          {submitError.message}
        </div>
      ))}

      <div className="flex justify-end gap-3 border-t border-border pt-6">
        <button
          type="button"
          onClick={onCancel}
          className="border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={saving}
          className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px] disabled:opacity-60 disabled:hover:translate-y-0"
        >
          {saving ? "Saving…" : isEdit ? "Save changes" : "Add employee"}
        </button>
      </div>
    </form>
  );
}
