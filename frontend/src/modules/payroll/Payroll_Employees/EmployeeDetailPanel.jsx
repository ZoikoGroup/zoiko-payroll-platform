import { MpfAccountReveal } from "../Compliances/HKMpfAccessControls";
import React, { useEffect, useState } from "react";
import { X, ArrowLeft, Edit, Trash2, Calculator, Scale, ShieldCheck, Landmark, Clock } from "lucide-react";
import EmployeeForm from "./EmployeeForm";
import { currencyInfoForCountry } from "../../../utils/currency";
import UKStatutoryPayCalculatorModal from "./UKStatutoryPayCalculatorModal";
import UKCourtOrdersModal from "./UKCourtOrdersModal";
import UKNiReliefFactsModal from "./UKNiReliefFactsModal";
import IndiaStatutoryFormsModal from "./IndiaStatutoryFormsModal";
import CAStatutoryFormsModal from "./CAStatutoryFormsModal";
import USStatutoryFormsModal from "./USStatutoryFormsModal";
import GermanyStatutoryProfilePanel from "./GermanyStatutoryProfilePanel";
import ItalyStatutoryProfilePanel from "./ItalyStatutoryProfilePanel";
import HKStatutoryProfilePanel from "./HKStatutoryProfilePanel";
import SwitzerlandStatutoryProfilePanel from "./SwitzerlandStatutoryProfilePanel";
import NetherlandsStatutoryProfilePanel from "./NetherlandsStatutoryProfilePanel";
import SaudiArabiaStatutoryProfilePanel from "./SaudiArabiaStatutoryProfilePanel";
import MexicoStatutoryProfilePanel from "./MexicoStatutoryProfilePanel";
import BrazilStatutoryProfilePanel from "./BrazilStatutoryProfilePanel";
import SouthAfricaStatutoryProfilePanel from "./SouthAfricaStatutoryProfilePanel";
import JapanStatutoryProfilePanel from "./JapanStatutoryProfilePanel";
import NewZealandStatutoryProfilePanel from "./NewZealandStatutoryProfilePanel";
import PolandStatutoryProfilePanel from "./PolandStatutoryProfilePanel";
import MalaysiaStatutoryProfilePanel from "./MalaysiaStatutoryProfilePanel";
import BelgiumStatutoryProfilePanel from "./BelgiumStatutoryProfilePanel";
import ZADeductionOrdersBlock from "./ZADeductionOrdersBlock";
import CHFamilyAllowancePanel from "./CHFamilyAllowancePanel";
import CHAbsenceEventsPanel from "./CHAbsenceEventsPanel";
import HKStatutoryFormsModal from "./HKStatutoryFormsModal";
import GermanyOvertimePanel from "./GermanyOvertimePanel";
import { deleteEmployee, getCustomFields } from "../../../service/payrollService";
import { COUNTRY_FIELD_SPECS } from "./countryFieldSpecs";
import { hasBasicHraSplit, specialAllowance } from "./salarySplit";

const DEPARTMENT_STYLES = {
  Engineering: "bg-info/10 text-info",
  Sales: "bg-primary/10 text-primary",
  Marketing: "bg-category-teal/10 text-category-teal",
  HR: "bg-error/10 text-error",
  Finance: "bg-warning/10 text-warning",
};

function DepartmentBadge({ dept }) {
  const style = DEPARTMENT_STYLES[dept] || "bg-foreground-muted/10 text-foreground-muted";
  return (
    <span className={`inline-flex items-center rounded-full px-3 py-1 text-[11px] font-bold ${style}`}>
      {dept}
    </span>
  );
}

function initials(name) {
  if (!name) return "";
  const parts = name.trim().split(/\s+/);
  return parts.length > 1 ? `${parts[0][0]}${parts[parts.length - 1][0]}` : parts[0].slice(0, 2);
}

function formatCurrency(value, info) {
  if (value === null || value === undefined || value === "") return "—";
  if (!info) return value;
  try {
    return new Intl.NumberFormat(info.locale, {
      style: "currency",
      currency: info.code,
      maximumFractionDigits: 0,
    }).format(value);
  } catch {
    return `${info.symbol}${value}`;
  }
}

// Every US compliance field (SSN, work state/locality, W-4 details,
// reciprocity/residency certifications, ...) is validated and persisted
// (see employee_validation.py's USEmployeeValidation) but this panel's
// read-only view previously showed none of them at all — only reachable
// by entering Edit mode. Mirrors EmployeeForm's own field list/labels so
// the view and edit modes never disagree on what a field is called.
// Booleans are stored as the literal strings "true"/"false"/"True"/"False"
// (see FIELD_SPECS choices) — shown as Yes/No here for readability.
const BOOLEAN_CHOICE_SETS = [["true", "false", "True", "False"]];

function formatComplianceValue(spec, raw) {
  if (raw === undefined || raw === null || raw === "") return null;
  const isBoolean = spec.choices && BOOLEAN_CHOICE_SETS.some(
    (set) => spec.choices.length === set.length && spec.choices.every((c) => set.includes(c))
  );
  if (isBoolean) return String(raw).toLowerCase() === "true" ? "Yes" : "No";
  return String(raw);
}

function DetailRow({ label, value }) {
  return (
    <div className="flex justify-between gap-4 py-3">
      <dt className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{label}</dt>
      <dd className="text-[13px] font-semibold text-foreground text-right">{value || "—"}</dd>
    </div>
  );
}

export default function EmployeeDetailPanel({ employee, onClose, onUpdated, onDeleted, currencyInfo, orgCountryCode, openPanel = null }) {
  const [mode, setMode] = useState(openPanel === "edit" ? "edit" : "view");   // ?focus=edit: a report's "Action needed"
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [customFieldDefs, setCustomFieldDefs] = useState([]);
  const [showStatutoryPayCalculator, setShowStatutoryPayCalculator] = useState(false);
  const [showCourtOrders, setShowCourtOrders] = useState(false);
  const [showNiReliefFacts, setShowNiReliefFacts] = useState(false);
  const [showIndiaStatutoryForms, setShowIndiaStatutoryForms] = useState(false);
  const [showCaStatutoryForms, setShowCaStatutoryForms] = useState(false);
  const [showUsStatutoryForms, setShowUsStatutoryForms] = useState(false);
  const [showGermanyStatutory, setShowGermanyStatutory] = useState(false);
const [showItalyStatutory, setShowItalyStatutory] = useState(false);
  // A readiness "Fill in" arrives with ?focus=hk_profile / hkg<Field>: open the Hong Kong statutory profile straight away.
  const [showHkStatutory, setShowHkStatutory] = useState(Boolean(openPanel && /^hk/i.test(openPanel)));
  const [showSwissStatutory, setShowSwissStatutory] = useState(false);
  const [showNlStatutory, setShowNlStatutory] = useState(false);
  const [showMxStatutory, setShowMxStatutory] = useState(false);
  const [showBrStatutory, setShowBrStatutory] = useState(false);
  const [showSaStatutory, setShowSaStatutory] = useState(false);
  const [showZaStatutory, setShowZaStatutory] = useState(false);
  const [showJpStatutory, setShowJpStatutory] = useState(Boolean(openPanel && /^jp/i.test(openPanel)));
  const [showNzStatutory, setShowNzStatutory] = useState(false);
  const [showPlStatutory, setShowPlStatutory] = useState(false);
  const [showMyStatutory, setShowMyStatutory] = useState(false);
  const [showBeStatutory, setShowBeStatutory] = useState(false);
  const [showChFamily, setShowChFamily] = useState(false);
  const [showChAbsence, setShowChAbsence] = useState(false);
  const [showHkForms, setShowHkForms] = useState(false);
  const [showGermanyOvertime, setShowGermanyOvertime] = useState(false);

  useEffect(() => {
    getCustomFields().then(setCustomFieldDefs).catch(() => {});
  }, []);

  if (!employee) return null;

  const customFieldEntries = customFieldDefs
    .map((def) => ({ label: def.label, value: employee.customFields?.[def.fieldKey] }))
    .filter((entry) => entry.value !== undefined && entry.value !== null && entry.value !== "");

  async function handleDelete() {
    setDeleting(true);
    setDeleteError("");
    try {
      await deleteEmployee(employee.id);
      onDeleted?.(employee.id);
    } catch (err) {
      setDeleteError(err.message || "Could not remove this employee. Please try again.");
    } finally {
      setDeleting(false);
      setConfirmingDelete(false);
    }
  }

  return (
    // Only a click on the backdrop itself closes the panel. The statutory
    // windows below sit inside this backdrop (outside the panel), so a click
    // inside one of them must not reach onClose.
    <div
      className="fixed inset-0 z-40 flex justify-end bg-background/40 backdrop-blur-sm"
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div
        className="flex h-full w-full max-w-lg flex-col bg-surface border-l border-border shadow-[0_24px_48px_rgba(0,0,0,0.15)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-6 py-5 border-b border-border">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={mode === "edit" ? () => setMode("view") : onClose}
              aria-label="Back"
              title="Back"
              className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface-muted px-2.5 py-1.5 text-xs font-semibold text-foreground-muted hover:bg-surface hover:text-foreground transition-all duration-150 shrink-0"
            >
              <ArrowLeft size={13} />
              <span>Back</span>
            </button>
            <h2 className="text-[15px] font-bold text-foreground">
              {mode === "edit" ? "Edit employee" : employee.name}
            </h2>
          </div>
          <button
            onClick={onClose}
            aria-label="Close panel"
            className="border border-border bg-surface-muted rounded-[12px] p-2 text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
          >
            <X size={15} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-6 pt-5 pb-24">
          {mode === "edit" ? (
            <EmployeeForm
              employee={employee}
              currencyInfo={currencyInfo}
              orgCountryCode={orgCountryCode}
              onCancel={() => setMode("view")}
              onSaved={(updated) => {
                setMode("view");
                onUpdated?.(updated);
              }}
            />
          ) : (
            <>
              <div className="flex items-center gap-4 mb-6 pb-6 border-b border-border">
                <div className="w-14 h-14 rounded-full bg-info/10 text-info flex items-center justify-center text-[18px] font-bold">
                  {initials(employee.name)}
                </div>
                <div>
                  <h3 className="text-[15px] font-bold text-foreground">{employee.name}</h3>
                  <div className="flex items-center gap-2 mt-1">
                    <span className="text-[13px] text-foreground-muted">{employee.employeeCode}</span>
                    <DepartmentBadge dept={employee.department} />
                  </div>
                </div>
              </div>

              <div className="bg-surface-muted rounded-[18px] p-5">
                <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Contact & employment</h4>
                <dl className="divide-y divide-border">
                  <DetailRow label="Email" value={employee.email} />
                  <DetailRow label="Phone" value={employee.phone} />
                  <DetailRow label="Date of birth" value={employee.dateOfBirth} />
                  <DetailRow label="Designation" value={employee.designation} />
                  <DetailRow label="Employment type" value={employee.employmentType} />
                  <DetailRow label="Status" value={employee.status} />
                  <DetailRow label="Date of joining" value={employee.dateOfJoining} />
                </dl>
              </div>

              <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Salary structure</h4>
                <dl className="divide-y divide-border">
                  <DetailRow label="Annual CTC" value={formatCurrency(employee.ctc, currencyInfoForCountry(employee.countryCode, currencyInfo, orgCountryCode))} />
                  {hasBasicHraSplit(employee.countryCode) && (
                    <>
                      <DetailRow label="Annual Basic" value={employee.basic == null ? "Not set — Payroll Policy split is used" : formatCurrency(employee.basic, currencyInfoForCountry(employee.countryCode, currencyInfo, orgCountryCode))} />
                      <DetailRow label="Annual HRA" value={employee.hra == null ? "Not set — Payroll Policy split is used" : formatCurrency(employee.hra, currencyInfoForCountry(employee.countryCode, currencyInfo, orgCountryCode))} />
                      {employee.basic != null && employee.hra != null && (
                        <DetailRow label="Special Allowance" value={formatCurrency(specialAllowance(employee.ctc, employee.basic, employee.hra), currencyInfoForCountry(employee.countryCode, currencyInfo, orgCountryCode))} />
                      )}
                    </>
                  )}
                </dl>
              </div>

              <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Statutory & bank</h4>
                <dl className="divide-y divide-border">
                  <DetailRow label="Bank name" value={employee.bankName} />
                  <DetailRow label="Bank account" value={employee.bankAccountNumber} />
                  <DetailRow label="Account holder" value={employee.accountHolderName} />
                  <DetailRow label="Bank branch" value={employee.bankBranch} />
                  {/* PAN is India's tax ID — a Hong Kong employee shows their HK
                      identifiers and HKICL routing in the block below instead. */}
                  {(employee.countryCode === "IN" || employee.panNumber) && <DetailRow label="PAN" value={employee.panNumber} />}
                  {/* Form V: "Father's / Mother's / Spouse's / Guardian's name", labelled by the relationship as on the payslip. */}
                  {employee.countryCode === "IN" && employee.complianceFields?.guardian_name && employee.complianceFields?.guardian_relationship && (
                    <DetailRow label={`${employee.complianceFields.guardian_relationship}'s name`} value={employee.complianceFields.guardian_name} />
                  )}
                </dl>
                {employee.countryCode === "UK" && (
                  <div className="mt-3 space-y-2">
                    <button
                      onClick={() => setShowStatutoryPayCalculator(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[13px] font-semibold text-foreground-secondary transition-all duration-200 hover:border-primary hover:text-primary"
                    >
                      <Calculator size={14} />
                      Statutory Pay Calculator (SSP / Family Pay)
                    </button>
                    <button
                      onClick={() => setShowCourtOrders(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[13px] font-semibold text-foreground-secondary transition-all duration-200 hover:border-primary hover:text-primary"
                    >
                      <Scale size={14} />
                      Court-Ordered Deductions
                    </button>
                    <button
                      onClick={() => setShowNiReliefFacts(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[13px] font-semibold text-foreground-secondary transition-all duration-200 hover:border-primary hover:text-primary"
                    >
                      <ShieldCheck size={14} />
                      NI Category Relief Facts
                    </button>
                  </div>
                )}
                {/* countryCode defaults to IN across most of this app's
                    existing orgs (never explicitly set) — same reasoning
                    as _resolve_employee_country's own org-default fallback
                    on the backend, so this is intentionally permissive
                    rather than an exact "=== IN" match like the UK block
                    above. */}
                {(!employee.countryCode || employee.countryCode === "IN") && (
                  <div className="mt-3 space-y-2">
                    <button
                      onClick={() => setShowIndiaStatutoryForms(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[13px] font-semibold text-foreground-secondary transition-all duration-200 hover:border-primary hover:text-primary"
                    >
                      <Calculator size={14} />
                      Gratuity &amp; Statutory Forms (122/123/124)
                    </button>
                  </div>
                )}
                {employee.countryCode === "CA" && (
                  <div className="mt-3 space-y-2">
                    <button
                      onClick={() => setShowCaStatutoryForms(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[13px] font-semibold text-foreground-secondary transition-all duration-200 hover:border-primary hover:text-primary"
                    >
                      <Calculator size={14} />
                      Statutory Forms &amp; Special Payments (T4 / RL-1 / ROE)
                    </button>
                  </div>
                )}
                {employee.countryCode === "US" && (
                  <div className="mt-3 space-y-2">
                    <button
                      onClick={() => setShowUsStatutoryForms(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[13px] font-semibold text-foreground-secondary transition-all duration-200 hover:border-primary hover:text-primary"
                    >
                      <Calculator size={14} />
                      Supplemental Wages Calculator
                    </button>
                  </div>
                )}
              </div>

              {employee.countryCode === "HK" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Hong Kong identity, MPF &amp; bank routing</h4>
                  {/* HKID / passport arrive masked from the API (employee_validation SENSITIVE_FIELDS). */}
                  <dl className="divide-y divide-border">
                    {COUNTRY_FIELD_SPECS.HK.map((spec) => (
                      <DetailRow key={spec.key} label={spec.label}
                        value={formatComplianceValue(spec, employee.complianceFields?.[spec.key])} />
                    ))}
                  </dl>
                  {employee.complianceFields?.mpf_member_account && <MpfAccountReveal employeeId={employee.id} />}
                </div>
              )}

              {employee.countryCode === "MX" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4" data-testid="mx-identity-block">
                  <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Mexico identity &amp; bank (CLABE)</h4>
                  {/* RFC / CURP / NSS / CLABE arrive masked from the API (MXEmployeeValidation SENSITIVE_FIELDS). */}
                  <dl className="divide-y divide-border">
                    {COUNTRY_FIELD_SPECS.MX.map((spec) => (
                      <DetailRow key={spec.key} label={spec.label}
                        value={formatComplianceValue(spec, employee.complianceFields?.[spec.key])} />
                    ))}
                  </dl>
                </div>
              )}

              {employee.countryCode === "BR" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4" data-testid="br-identity-block">
                  <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Brazil identity &amp; bank routing (PIX / COMPE)</h4>
                  {/* CPF / PIS-NIS / PIX / account arrive masked from the API (BREmployeeValidation SENSITIVE_FIELDS). */}
                  <dl className="divide-y divide-border">
                    {COUNTRY_FIELD_SPECS.BR.map((spec) => (
                      <DetailRow key={spec.key} label={spec.label}
                        value={formatComplianceValue(spec, employee.complianceFields?.[spec.key])} />
                    ))}
                  </dl>
                </div>
              )}

              {employee.countryCode === "US" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">US Tax Details</h4>
                  <dl className="divide-y divide-border">
                    {COUNTRY_FIELD_SPECS.US
                      .filter((spec) => !spec.showWhen || spec.showWhen(employee.complianceFields))
                      .map((spec) => (
                      <DetailRow
                        key={spec.key}
                        label={spec.label}
                        value={formatComplianceValue(spec, employee.complianceFields?.[spec.key])}
                      />
                    ))}
                  </dl>
                </div>
              )}

{employee.countryCode === "NL" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Netherlands statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowNlStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Income relationship, signed loonheffingskorting instruction, contract (AWf), insurance and Zvw,
                    pension, company car, sickness and termination — required before Netherlands payroll can be
                    calculated for this employee.
                  </p>
                </div>
              )}

{employee.countryCode === "MX" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Mexico statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowMxStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Establishment, IMSS registration, work state, contract and pay facts, INFONAVIT notices and
                    readiness — Mexico payroll stays blocked until its release gates are signed.
                  </p>
                </div>
              )}

{employee.countryCode === "BR" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Brazil statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowBrStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    eSocial category, CBO, contract and dependants, concurrent-employment INSS, court-ordered alimony
                    and vale-transporte elections, plus readiness — Brazil payroll stays blocked until its release
                    gates are signed.
                  </p>
                </div>
              )}

{employee.countryCode === "CH" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Switzerland statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowSwissStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Work / residence / QST cantons, source-tax tariff, BVG / UVG / KTG schemes and hours — required
                    before Switzerland payroll can be calculated for this employee.
                  </p>
                </div>
              )}

{employee.countryCode === "SA" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Saudi Arabia statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowSaStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Worker class, cohort and its evidence, GOSI-registered wage, identity and contract facts —
                    required before Saudi Arabia payroll can be calculated for this employee.
                  </p>
                </div>
              )}

              {employee.countryCode === "ZA" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4" data-testid="za-identity-block">
                  <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">South Africa identity &amp; bank routing</h4>
                  {/* ID / passport / tax number arrive masked from the API (ZAEmployeeValidation SENSITIVE_FIELDS). */}
                  <dl className="divide-y divide-border">
                    {COUNTRY_FIELD_SPECS.ZA.map((spec) => (
                      <DetailRow key={spec.key} label={spec.label}
                        value={formatComplianceValue(spec, employee.complianceFields?.[spec.key])} />
                    ))}
                  </dl>
                </div>
              )}

              {employee.countryCode === "ZA" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      South Africa statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowZaStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Employment type, tax residency, medical scheme, travel, UIF and ETI facts — required before South
                    African payroll can be calculated for this employee. Tax directives are captured and approved in the
                    Compliance Centre.
                  </p>
                </div>
              )}

              {employee.countryCode === "ZA" && <ZADeductionOrdersBlock employeeId={employee.id} />}

              {employee.countryCode === "JP" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Japan statutory records
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowJpStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Tax profile, social and employment insurance, resident-tax notices and My Number — approved
                    by the Org Admin before Japan payroll uses them (your own entries too, after you confirm). Attendance approvals need a second user.
                  </p>
                </div>
              )}

              {employee.countryCode === "NZ" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      New Zealand statutory records
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowNzStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Tax profile, KiwiSaver, work pattern, authority notices, IRD number (masked) and Holidays Act
                    records — each approved by a second user before New Zealand payroll uses it.
                  </p>
                </div>
              )}

              {employee.countryCode === "PL" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4" data-testid="pl-employee-block">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Poland statutory records
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowPlStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Worker profile and coverage, PIT / PPK statements, PPK participation, incapacity episodes, PESEL /
                    NIP (masked, vault) and the annual cap — each approved by a second user before Poland payroll uses it.
                  </p>
                </div>
              )}

              {employee.countryCode === "MY" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4" data-testid="my-employee-block">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Malaysia statutory records
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowMyStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Worker profile and coverage, work assignment (labour territory), TP1 / TP3 / CP38 / zakat declarations,
                    employer events and clearance holds, NRIC / TIN (masked, vault) — each approved by a second user before
                    Malaysia payroll uses it.
                  </p>
                </div>
              )}

              {employee.countryCode === "BE" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4" data-testid="be-employee-block">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Belgium statutory records
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowBeStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Worker profile, work schedules, Joint Committee classification, declarations, national number
                    (masked, vault) and the applicability resolver — each approved by a second user before Belgium
                    payroll uses it.
                  </p>
                </div>
              )}

{employee.countryCode === "IT" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Italy statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowItalyStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    INPS worker class, contract, tax domicile and TFR election — required before Italy payroll can be
                    calculated for this employee.
                  </p>
                </div>
              )}

              {employee.countryCode === "HK" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Hong Kong statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowHkStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    MPF coverage and exemption, residency, IRD reporting and departure facts, termination and the frozen
                    pre-1-May-2025 wage — effective-dated; required before Hong Kong payroll can be calculated.
                  </p>
                  <button
                    type="button"
                    onClick={() => setShowHkForms(true)}
                    className="mt-3 flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                  >
                    <Landmark size={13} /> Work hours, average wage, MPF record &amp; IR56
                  </button>
                </div>
              )}

              {employee.countryCode === "DE" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Germany statutory profile
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowGermanyStatutory(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Landmark size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Tax class, ELStAM data, church tax, PV/Saxony, health insurance status and employment
                    classification — required before Germany payroll can be calculated for this employee.
                  </p>
                </div>
              )}

              {employee.countryCode === "DE" && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <div className="flex items-center justify-between">
                    <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
                      Germany overtime / shift premium
                    </h4>
                    <button
                      type="button"
                      onClick={() => setShowGermanyOvertime(true)}
                      className="flex items-center gap-1.5 rounded-[10px] border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-primary transition-colors hover:border-primary"
                    >
                      <Clock size={13} /> Manage
                    </button>
                  </div>
                  <p className="mt-2 text-[12px] text-foreground-muted">
                    Overtime/shift-premium work records, §3b EStG statutory classification, wage-tax and
                    social-insurance calculation, and explicit payslip attachment.
                  </p>
                </div>
              )}

              {customFieldEntries.length > 0 && (
                <div className="bg-surface-muted rounded-[18px] p-5 mt-4">
                  <h4 className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-3">Custom fields</h4>
                  <dl className="divide-y divide-border">
                    {customFieldEntries.map((entry) => (
                      <DetailRow key={entry.label} label={entry.label} value={String(entry.value)} />
                    ))}
                  </dl>
                </div>
              )}

              {deleteError && (
                <div className="mt-4 rounded-[12px] bg-error/10 px-4 py-3 text-[13px] text-error border border-error/20">
                  {deleteError}
                </div>
              )}
            </>
          )}
        </div>

        {mode === "view" && (
          <div className="flex items-center justify-between gap-3 border-t border-border px-6 py-4">
            {confirmingDelete ? (
              <div className="flex w-full items-center justify-between gap-2">
                <span className="text-[13px] font-semibold text-foreground">Remove this employee?</span>
                <div className="flex gap-2">
                  <button
                    onClick={() => setConfirmingDelete(false)}
                    className="border border-border bg-surface-muted rounded-[12px] px-4 py-2 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleDelete}
                    disabled={deleting}
                    className="bg-error rounded-[12px] px-4 py-2 text-[13px] font-bold text-white transition-all duration-200 hover:bg-error shadow-[0_2px_8px_rgba(255,110,134,0.3)] disabled:opacity-60"
                  >
                    {deleting ? "Removing…" : "Confirm remove"}
                  </button>
                </div>
              </div>
            ) : (
              <>
                <button
                  onClick={() => setConfirmingDelete(true)}
                  className="border border-border bg-surface-muted rounded-[12px] px-4 py-2.5 text-[13px] font-semibold text-error transition-all duration-200 hover:border-error"
                >
                  <Trash2 size={14} className="inline mr-1.5 -mt-0.5" />
                  Remove
                </button>
                <button
                  onClick={() => setMode("edit")}
                  className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)] hover:shadow-[0_4px_14px_rgba(25,197,138,0.4)] hover:-translate-y-[1px]"
                >
                  <Edit size={14} className="inline mr-1.5 -mt-0.5" />
                  Edit details
                </button>
              </>
            )}
          </div>
        )}
      </div>

      {showStatutoryPayCalculator && (
        <UKStatutoryPayCalculatorModal employee={employee} onClose={() => setShowStatutoryPayCalculator(false)} />
      )}
      {showCourtOrders && (
        <UKCourtOrdersModal employee={employee} onClose={() => setShowCourtOrders(false)} />
      )}
      {showNiReliefFacts && (
        <UKNiReliefFactsModal employee={employee} onClose={() => setShowNiReliefFacts(false)} />
      )}
      {showIndiaStatutoryForms && (
        <IndiaStatutoryFormsModal employee={employee} onClose={() => setShowIndiaStatutoryForms(false)} />
      )}
      {showUsStatutoryForms && (
        <USStatutoryFormsModal employee={employee} onClose={() => setShowUsStatutoryForms(false)} />
      )}
      {showCaStatutoryForms && (
        <CAStatutoryFormsModal employee={employee} onClose={() => setShowCaStatutoryForms(false)} />
      )}
      {showItalyStatutory && (
        <ItalyStatutoryProfilePanel employee={employee} onClose={() => setShowItalyStatutory(false)} />
      )}
      {showGermanyStatutory && (
        <GermanyStatutoryProfilePanel employee={employee} onClose={() => setShowGermanyStatutory(false)} />
      )}
      {showHkStatutory && (
        <HKStatutoryProfilePanel employee={employee} focusField={openPanel} onClose={() => setShowHkStatutory(false)} />
      )}
      {showHkForms && (
        <HKStatutoryFormsModal employee={employee} onClose={() => setShowHkForms(false)} />
      )}
      {showNlStatutory && (
        <NetherlandsStatutoryProfilePanel employee={employee} onClose={() => setShowNlStatutory(false)} />
      )}
      {showMxStatutory && (
        <MexicoStatutoryProfilePanel employee={employee} onClose={() => setShowMxStatutory(false)} />
      )}
      {showBrStatutory && (
        <BrazilStatutoryProfilePanel employee={employee} onClose={() => setShowBrStatutory(false)} />
      )}
      {showSaStatutory && (
        <SaudiArabiaStatutoryProfilePanel employee={employee} onClose={() => setShowSaStatutory(false)} />
      )}
      {showZaStatutory && (
        <SouthAfricaStatutoryProfilePanel employee={employee} onClose={() => setShowZaStatutory(false)} />
      )}
      {showJpStatutory && (
        <JapanStatutoryProfilePanel employee={employee} onClose={() => setShowJpStatutory(false)} />
      )}
      {showNzStatutory && (
        <NewZealandStatutoryProfilePanel employee={employee} onClose={() => setShowNzStatutory(false)} />
      )}
      {showPlStatutory && (
        <PolandStatutoryProfilePanel employee={employee} onClose={() => setShowPlStatutory(false)} />
      )}
      {showMyStatutory && (
        <MalaysiaStatutoryProfilePanel employee={employee} onClose={() => setShowMyStatutory(false)} />
      )}
      {showBeStatutory && (
        <BelgiumStatutoryProfilePanel employee={employee} onClose={() => setShowBeStatutory(false)} />
      )}
      {showSwissStatutory && (
        <SwitzerlandStatutoryProfilePanel employee={employee} onClose={() => setShowSwissStatutory(false)} />
      )}
      {showChFamily && (
        <CHFamilyAllowancePanel employee={employee} onClose={() => setShowChFamily(false)} />
      )}
      {showChAbsence && (
        <CHAbsenceEventsPanel employee={employee} onClose={() => setShowChAbsence(false)} />
      )}
      {showGermanyOvertime && (
        <GermanyOvertimePanel employee={employee} onClose={() => setShowGermanyOvertime(false)} />
      )}
    </div>
  );
}
