import { useState, useEffect, useCallback, useMemo } from "react";
import { Settings, ChevronDown, Users, Plug, CalendarClock, Lock, Info, AlertTriangle, Loader2, RotateCcw, Save } from "lucide-react";
import { useToast } from "../ToastContext";
import PayrollEmailSettingsPanel from "./PayrollEmailSettingsPanel";
import {
  getActivePolicy,
  updatePolicy,
  enablePolicyIntegration,
  disablePolicyIntegration,
  CALCULATION_MODE_LABELS,
  INTEGRATION_LABELS,
  EMPLOYEE_CATEGORY_LABELS,
} from "../../../service/payrollService";
import { usePayrollSetup } from "../PayrollSetupContext";
import { useEntitledCountries } from "../EntitledCountriesContext";
import { installBackGuard } from "./unsavedBackGuard";
import { policyScope } from "./policyCountryScope";

const tabs = ["General", "Employee Categories", "Leave & Overtime", "Integrations"];

const INTEGRATION_CATEGORY_ORDER = ["attendance", "banking", "notifications"];
// Attendance gate settings (backend: PayrollPolicy.attendance_*).
const ATTENDANCE_EMPLOYMENT_TYPES = ["Full-time", "Part-time", "Contract", "Intern"];
const WEEKDAY_OPTIONS = [
  { value: 0, label: "Mon" }, { value: 1, label: "Tue" }, { value: 2, label: "Wed" }, { value: 3, label: "Thu" },
  { value: 4, label: "Fri" }, { value: 5, label: "Sat" }, { value: 6, label: "Sun" },
];
const DEFAULT_WEEKLY_OFF_DAYS = [5, 6];
const INTEGRATION_CATEGORY_LABELS = {
  attendance: "Attendance",
  banking: "Banking",
  notifications: "Notifications",
};

// Providers that are locked from editing for product/rollout reasons.
// `forceOff` = the toggle is shown off and can't be enabled (not yet available).
// !forceOff  = the provider keeps its current on/off state but can't be changed.
const INTEGRATION_STATUS = {
  biometric: {
    label: "Coming Soon", tone: "amber", forceOff: true,
    tooltip: "Biometric attendance integration is coming soon and can't be enabled yet.",
  },
  zoiko_time: {
    label: "Under Maintenance", tone: "amber", forceOff: false,
    tooltip: "Zoiko Time integration is under maintenance. Editing is temporarily disabled.",
  },
  bank_api: {
    label: "Under Production", tone: "blue", forceOff: true,
    tooltip: "Bank API integration is under production and isn't available yet.",
  },
  csv_export: {
    label: "Coming Soon", tone: "amber", forceOff: true,
    tooltip: "CSV Bank Export is coming soon.",
  },
  whatsapp: {
    label: "Coming Soon", tone: "amber", forceOff: true,
    tooltip: "WhatsApp notifications are coming soon and can't be enabled yet.",
  },
  sms: {
    label: "Coming Soon", tone: "amber", forceOff: true,
    tooltip: "SMS notifications are coming soon and can't be enabled yet.",
  },
  slack: {
    label: "Coming Soon", tone: "amber", forceOff: true,
    tooltip: "Slack notifications are coming soon and can't be enabled yet.",
  },
  teams: {
    label: "Coming Soon", tone: "amber", forceOff: true,
    tooltip: "Microsoft Teams notifications are coming soon and can't be enabled yet.",
  },
};

function StatusBadge({ label, tone = "amber" }) {
  const toneClasses = {
    amber: "bg-warning/10 text-warning",
    blue: "bg-info/10 text-info",
    green: "bg-primary/10 text-primary",
    gray: "bg-foreground-muted/10 text-foreground-muted",
  };
  return (
    <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold whitespace-nowrap ${toneClasses[tone] || toneClasses.amber}`}>
      {label}
    </span>
  );
}

// ── Small shared UI bits ─────────────────────────────────────────────

function Toggle({ checked, onChange, disabled = false, title }) {
  return (
    <button
      type="button"
      title={title}
      disabled={disabled}
      onClick={() => !disabled && onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors duration-200 ${
        checked ? "bg-error" : "bg-border"
      } ${disabled ? "opacity-40 cursor-not-allowed" : "cursor-pointer"}`}
    >
      <span
        className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform duration-200 ${
          checked ? "translate-x-6" : "translate-x-1"
        }`}
      />
    </button>
  );
}

function Card({ children, className = "" }) {
  return (
    <div
      className={`rounded-[16px] border border-border bg-surface p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)] ${className}`}
    >
      {children}
    </div>
  );
}

function ExpandableCard({ title, subtitle, badge, defaultOpen = false, children }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <Card className="!p-0 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between gap-3 px-5 py-4 text-left"
      >
        <div>
          <p className="text-[14px] font-bold text-foreground">{title}</p>
          {subtitle && <p className="text-[12px] text-foreground-muted mt-0.5">{subtitle}</p>}
        </div>
        <div className="flex items-center gap-3">
          {badge}
          <ChevronDown
            size={18}
            className={`text-foreground-muted transition-transform duration-200 ${open ? "rotate-180" : ""}`}
          />
        </div>
      </button>
      {open && (
        <div className="border-t border-border px-5 py-4 space-y-4">{children}</div>
      )}
    </Card>
  );
}

function Field({ label, children }) {
  return (
    <label className="block">
      <span className="block text-[12px] font-semibold text-foreground-muted mb-1.5">{label}</span>
      {children}
    </label>
  );
}

const inputClass =
  "w-full rounded-[10px] border border-border bg-background px-3 py-2 text-[13px] text-foreground focus:outline-none focus:ring-2 focus:ring-error/30";

// Reads policy.policyLocks (see JurisdictionPack.policy_defaults on the
// backend) — returns null when this field isn't locked, or
// {value, allowOverride: false} when the org's compliance policy pack
// requires this field stay at `value`. Mirrors the intern-paid-leave lock
// pattern already used elsewhere in this file, just data-driven instead
// of hardcoded to one field.
function getLock(policyLocks, path) {
  let node = policyLocks;
  for (const key of path) {
    if (!node || typeof node !== "object") return null;
    node = node[key];
  }
  if (!node || typeof node !== "object" || node.allowOverride !== false) return null;
  return node;
}

function LockNote({ lock, formatValue }) {
  if (!lock) return null;
  return (
    <span
      title={`Locked by your organization's compliance policy — must stay ${formatValue ? formatValue(lock.value) : lock.value}`}
      className="inline-flex items-center gap-1 text-[10px] font-semibold text-foreground-muted"
    >
      <Lock size={11} /> Locked
    </span>
  );
}

// Shows that a field's current value was inherited from the Super Admin's
// master configuration. The Org Admin can overwrite it — this is purely
// informational so they know where the default came from.
function InheritedDefaultsNote({ hasLock }) {
  if (hasLock) return null;
  return (
    <span className="inline-flex items-center gap-1 text-[10px] font-semibold text-foreground-muted" title="Inherited from Super Admin configuration — you can overwrite this value">
      <Info size={11} /> Inherited
    </span>
  );
}

// ── Unsaved changes (General, Employee Categories, Leave & Overtime) ───
// Edits on these tabs are kept as a draft and saved together with one
// "Save changes" click (one PATCH). Calculation mode and the CTC rule keep
// saving on their own confirmation dialog; the Integrations tab's switches
// save immediately.

const DRAFT_TAB_KEYS = [
  ["name", "description", "status", "effectiveDate", "basicPct", "hraPct", "allowanceComponents"],
  ["employeeCategories"],
  ["overtimeRule", "standardDayMinutes"],
  [],
];
const DRAFT_SECTION_LABELS = {
  name: "Policy name", description: "Description", status: "Status", effectiveDate: "Effective date",
  basicPct: "Basic %", hraPct: "HRA %", allowanceComponents: "Allowances",
  employeeCategories: "Employee categories", overtimeRule: "Overtime rules", standardDayMinutes: "Standard working day",
};

// Comparable form: "40.00" and "40" are the same value, "" is "not set".
function normalized(value) {
  return JSON.stringify(value ?? null, (_k, x) => {
    if (x === "") return null;
    if (typeof x === "string" && x.trim() !== "" && !Number.isNaN(Number(x))) return Number(x);
    return x;
  });
}

const toNumberOrNull = (v) => (v === "" || v === null || v === undefined ? null : Number(v));

function isNumberIn(value, min, max) {
  if (value === "" || value === null || value === undefined) return false;
  const n = Number(value);
  return Number.isFinite(n) && n >= min && n <= max;
}

// Field errors for the drafted sections only (an untouched section is never
// blocked by data the server already holds).
function validateDraft(view, draft, policyLocks) {
  const errors = {};
  if ("name" in draft && !String(view.name || "").trim()) errors.name = "Enter a policy name.";
  if ("effectiveDate" in draft && !view.effectiveDate) errors.effectiveDate = "Choose the effective date.";
  const salaryTouched = ["basicPct", "hraPct", "allowanceComponents"].some((k) => k in draft);
  if (salaryTouched) {
    if (!getLock(policyLocks, ["basic_pct"]) && !isNumberIn(view.basicPct, 0, 100)) errors.basicPct = "Enter a percentage from 0 to 100.";
    if (!getLock(policyLocks, ["hra_pct"]) && !isNumberIn(view.hraPct, 0, 100)) errors.hraPct = "Enter a percentage from 0 to 100.";
    let allowancePct = 0;
    for (const c of view.allowanceComponents || []) {
      if (c.pct !== null && c.pct !== undefined && c.pct !== "") {
        if (!isNumberIn(c.pct, 0, 100)) errors[`alloc:${c.key}`] = "Enter a percentage from 0 to 100.";
        else allowancePct += Number(c.pct);
      } else if (c.flatAmount !== null && c.flatAmount !== undefined && c.flatAmount !== "" && !isNumberIn(c.flatAmount, 0, Number.MAX_SAFE_INTEGER)) {
        errors[`alloc:${c.key}`] = "Enter an amount of 0 or more.";
      }
    }
    const total = Number(view.basicPct || 0) + Number(view.hraPct || 0) + allowancePct;
    if (!errors.basicPct && !errors.hraPct && total > 100) {
      errors.salary = `Basic, HRA and the allowance percentages add up to ${Math.round(total * 100) / 100}% of gross; they can be at most 100%.`;
    }
  }
  if ("overtimeRule" in draft && view.overtimeRule) {
    const m = view.overtimeRule.minimumOvertimeMinutes;
    if (!isNumberIn(m, 0, 1440) || !Number.isInteger(Number(m))) errors.overtimeMinutes = "Enter whole minutes from 0 to 1440.";
    const o = view.overtimeRule;
    const blank = (v) => v === "" || v === null || v === undefined;
    if (!blank(o.overtimeMultiplier) && !isNumberIn(o.overtimeMultiplier, 0.001, 10)) errors.overtimeMultiplier = "Enter a multiplier such as 1.25 or 1.5.";
    if (!blank(o.overtimeTier2Multiplier) && !isNumberIn(o.overtimeTier2Multiplier, 0.001, 10)) errors.overtimeTier2 = "Enter a multiplier such as 1.5.";
    if (!blank(o.overtimeTier2AfterWeeklyHours) && !isNumberIn(o.overtimeTier2AfterWeeklyHours, 0.01, 168)) errors.overtimeTier2After = "Enter weekly hours from 1 to 168.";
    if (!blank(o.overtimeMultiplier) && blank(o.overtimeBasis)) errors.overtimeBasis = "Choose whether overtime is counted per day or per week.";
  }
  if ("standardDayMinutes" in draft) {
    const m = view.standardDayMinutes;
    if (m !== null && m !== "" && m !== undefined && (!Number.isInteger(Number(m)) || Number(m) < 1 || Number(m) > 1440)) {
      errors.standardDay = "Enter a working day between 1 minute and 24 hours.";
    }
  }
  if ("employeeCategories" in draft) {
    for (const c of view.employeeCategories || []) {
      const bad = [
        !isNumberIn(c.workingDays, 0, 31) && "working days (0–31)",
        !isNumberIn(c.expectedHours, 0, 744) && "expected hours",
        !isNumberIn(c.minimumHours, 0, 744) && "minimum hours",
        !isNumberIn(c.graceTimeMinutes, 0, 1440) && "grace time",
      ].filter(Boolean);
      if (bad.length) errors[`cat:${c.category}`] = `Check ${bad.join(", ")}.`;
    }
  }
  return errors;
}

// Draft -> the update API's shape (numbers as numbers).
function draftPayload(draft) {
  const payload = { ...draft };
  if ("basicPct" in payload) payload.basicPct = toNumberOrNull(payload.basicPct);
  if ("hraPct" in payload) payload.hraPct = toNumberOrNull(payload.hraPct);
  if (payload.allowanceComponents) {
    payload.allowanceComponents = payload.allowanceComponents.map((c) => ({
      ...c, pct: toNumberOrNull(c.pct), flatAmount: toNumberOrNull(c.flatAmount),
    }));
  }
  if (payload.overtimeRule) {
    payload.overtimeRule = {
      ...payload.overtimeRule, minimumOvertimeMinutes: Number(payload.overtimeRule.minimumOvertimeMinutes),
      overtimeBasis: payload.overtimeRule.overtimeBasis || null,
      overtimeBase: payload.overtimeRule.overtimeBase || null,
      overtimeMultiplier: toNumberOrNull(payload.overtimeRule.overtimeMultiplier),
      overtimeTier2Multiplier: toNumberOrNull(payload.overtimeRule.overtimeTier2Multiplier),
      overtimeTier2AfterWeeklyHours: toNumberOrNull(payload.overtimeRule.overtimeTier2AfterWeeklyHours),
    };
  }
  if (payload.employeeCategories) {
    payload.employeeCategories = payload.employeeCategories.map((c) => ({
      ...c,
      workingDays: Number(c.workingDays), expectedHours: Number(c.expectedHours),
      minimumHours: Number(c.minimumHours), graceTimeMinutes: Number(c.graceTimeMinutes),
    }));
  }
  if ("standardDayMinutes" in payload) payload.standardDayMinutes = toNumberOrNull(payload.standardDayMinutes);
  if ("name" in payload) payload.name = String(payload.name).trim();
  return payload;
}

function FieldError({ message }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] font-medium text-error">{message}</p>;
}

// Save / Discard live in the policy tab bar (right side, next to Integrations) so they stay in view while scrolling.
// Greyed out with "No changes" until something is edited; shows the unsaved count and the changed sections.
function SaveControls({ changes, errorCount, saving, saveError, onSave, onDiscard }) {
  const dirty = changes.length > 0;
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="policy-save-controls">
      <div className="min-w-0 text-right" aria-live="polite">
        {dirty ? (
          <p className="text-[12px] font-semibold text-foreground" data-testid="policy-unsaved-count">
            <AlertTriangle size={13} className={`mr-1 inline ${errorCount || saveError ? "text-error" : "text-warning"}`} />
            {changes.length} unsaved change{changes.length === 1 ? "" : "s"}
            <span className="font-normal text-foreground-muted"> · {changes.join(", ")}</span>
          </p>
        ) : (
          <p className="text-[12px] text-foreground-muted">No changes</p>
        )}
        {errorCount > 0 && <p className="text-[11px] text-error">Fix {errorCount} problem{errorCount === 1 ? "" : "s"} marked in red before saving.</p>}
        {saveError && !errorCount && <p className="text-[11px] text-error">Not saved: {saveError}</p>}
      </div>
      <button type="button" onClick={onDiscard} disabled={saving || !dirty}
        className="inline-flex items-center gap-1.5 rounded-[10px] border border-border px-3 py-1.5 text-[13px] font-semibold text-foreground-muted hover:text-foreground disabled:opacity-50">
        <RotateCcw size={14} /> Discard
      </button>
      <button type="button" onClick={onSave} disabled={saving || !dirty || errorCount > 0}
        className="inline-flex items-center gap-1.5 rounded-[10px] bg-error px-3.5 py-1.5 text-[13px] font-bold text-white shadow-[0_2px_8px_rgba(255,110,134,0.3)] disabled:opacity-50">
        {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
        {saving ? "Saving…" : "Save changes"}
      </button>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────

// Standard working day editor. Hours and minutes are typed into local text state so a field can be emptied while typing (the old controlled-from-total
// inputs snapped back to the pack default the moment a field was cleared, which made the value look read-only). A valid total (1-1440 min) goes to the
// draft; "Use default" clears the override (null) so the country default applies again.
const fmtDay = (minutes) => `${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ""}`;
export function StandardDayEditor({ stored, effective, packDefaultMinutes, countryCodes, error, onChange }) {
  const [hours, setHours] = useState(String(Math.floor(effective / 60)));
  const [minutes, setMinutes] = useState(String(effective % 60));
  const [seen, setSeen] = useState(stored);
  if (seen !== stored) { // saved / discarded / "Use default" from outside: show that value
    setSeen(stored);
    setHours(String(Math.floor(effective / 60)));
    setMinutes(String(effective % 60));
  }
  const commit = (h, m) => {
    const total = Number(h || 0) * 60 + Number(m || 0);
    if (Number.isFinite(total) && total >= 1 && total <= 1440) { setSeen(total); onChange(total); }
  };
  const typedTotal = Number(hours || 0) * 60 + Number(minutes || 0);
  const invalid = !(typedTotal >= 1 && typedTotal <= 1440);
  const codes = (countryCodes || []).filter(Boolean).join(", ");
  const defaultText = packDefaultMinutes ? `Default from country: ${fmtDay(packDefaultMinutes)}${codes ? ` (${codes})` : ""}` : "Default: 8 h (no country value)";
  return (
    <div className="space-y-3" data-testid="standard-day">
      <p className="text-[13px] text-foreground">1 working day = <strong>{fmtDay(effective)}</strong></p>
      <div className="flex items-center gap-2">
        <input type="number" min="0" max="24" step="1" aria-label="Standard day hours" data-testid="standard-day-hours" className={inputClass + " w-24"} value={hours}
          onChange={(e) => { setHours(e.target.value); commit(e.target.value, minutes); }} />
        <span className="text-[12px] text-foreground-muted">hours</span>
        <input type="number" min="0" max="59" step="1" aria-label="Standard day minutes" data-testid="standard-day-minutes" className={inputClass + " w-24"} value={minutes}
          onChange={(e) => { setMinutes(e.target.value); commit(hours, e.target.value); }} />
        <span className="text-[12px] text-foreground-muted">minutes</span>
      </div>
      {invalid && <p className="text-[11px] font-medium text-error">Enter at least 1 minute (at most 24 hours).</p>}
      <FieldError message={error} />
      <p className="text-[11px] text-foreground-muted" data-testid="standard-day-default">
        {defaultText}. {stored ? "Set by your organisation." : "Using the default."} Attendance, overtime and leave conversions all use this one value.
      </p>
      {stored ? (
        <button type="button" data-testid="standard-day-use-default" className="text-[12px] font-semibold text-primary" onClick={() => onChange(null)}>Use default</button>
      ) : null}
    </div>
  );
}

export default function PayrollPolicyPage() {
  const { addToast } = useToast();
  const { refresh: refreshPayrollSetup } = usePayrollSetup();
  const { entitled, loaded: countriesLoaded } = useEntitledCountries();
  const scope = policyScope(entitled, countriesLoaded);
  const [policy, setPolicy] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [activeTab, setActiveTab] = useState(0);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getActivePolicy();
      setPolicy(data);
      if (data?.calculationMode) localStorage.setItem("zoiko_payroll_calc_mode", data.calculationMode);
    } catch {
      addToast?.("Failed to load payroll policy.", "error");
    } finally {
      setLoading(false);
    }
  }, [addToast]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load();
  }, [load]);

  const handleSaveGeneral = async (patch) => {
    if (!policy) return;
    setSaving(true);
    try {
      const updated = await updatePolicy(policy.id, patch);
      // Merge into the existing policy object rather than replacing it
      // wholesale — keeps this a plain data update (tab/scroll/any other
      // page-local state untouched) instead of swapping in a brand new
      // object identity for the whole page on every save.
      setPolicy((prev) => ({ ...prev, ...updated }));
      if (updated?.calculationMode) localStorage.setItem("zoiko_payroll_calc_mode", updated.calculationMode);
      // Refresh the shared module-wide context so the onboarding gate (and
      // every other sub-module reading calc mode from it) picks up
      // "configured" immediately, without a reload.
      refreshPayrollSetup();
      addToast?.("Policy updated.", "success");
    } catch (err) {
      addToast?.(err?.message ? `Failed to update policy: ${err.message}` : "Failed to update policy.", "error");
    } finally {
      setSaving(false);
    }
  };

  const handleCalculationModeChange = (mode) => {
    if (mode === policy.calculationMode) return;
    const label = CALCULATION_MODE_LABELS[mode];
    const ok = window.confirm(
      `Switch to ${label}? This only affects FUTURE payroll runs — already-approved or paid runs are never recalculated.`
    );
    if (!ok) return;
    handleSaveGeneral({ calculationMode: mode });
  };

  // ── Draft (unsaved edits) ──
  const [draft, setDraft] = useState({});
  const [saveError, setSaveError] = useState("");
  const view = useMemo(() => (policy ? { ...policy, ...draft } : null), [policy, draft]);
  const basedFallback = scope.known && !scope.showSalaryStructure && ["basic", "basic_da"].includes(view?.overtimeRule?.overtimeBase);
  const dirtyKeys = Object.keys(draft);
  const isDirty = dirtyKeys.length > 0;
  const errors = useMemo(
    () => (view && isDirty ? validateDraft(view, draft, policy?.policyLocks) : {}),
    [view, draft, isDirty, policy],
  );
  const errorCount = Object.keys(errors).length;

  // Set a drafted field; going back to the saved value drops it from the draft.
  const setDraftField = (key, value) => {
    setSaveError("");
    setDraft((prev) => {
      const next = { ...prev };
      if (normalized(value) === normalized(policy[key])) delete next[key];
      else next[key] = value;
      return next;
    });
  };

  const handleCategoryChange = (category, field, value) => {
    const base = view.employeeCategories || [];
    setDraftField("employeeCategories", base.map((c) => (c.category === category ? { ...c, [field]: value } : c)));
  };

  const setOvertime = (patch) => setDraftField("overtimeRule", { ...view.overtimeRule, ...patch });

  const setAllowance = (key, patch) =>
    setDraftField("allowanceComponents", (view.allowanceComponents || []).map((c) => (c.key === key ? { ...c, ...patch } : c)));

  const discardDraft = () => {
    setDraft({});
    setSaveError("");
  };

  const saveDraft = async () => {
    if (!isDirty || errorCount) return;
    if ("status" in draft && draft.status !== "active") {
      const ok = window.confirm(
        `Set this payroll policy to "${draft.status}"? An inactive or draft policy may stop new payroll runs from using it.`,
      );
      if (!ok) return;
    }
    setSaving(true);
    setSaveError("");
    try {
      const updated = await updatePolicy(policy.id, draftPayload(draft));
      setPolicy((prev) => ({ ...prev, ...updated }));
      setDraft({});
      if (updated?.calculationMode) localStorage.setItem("zoiko_payroll_calc_mode", updated.calculationMode);
      refreshPayrollSetup();
      addToast?.("Payroll policy saved.", "success");
    } catch (err) {
      setSaveError(err?.message || "The server refused the change.");
      addToast?.(err?.message ? `Failed to save policy: ${err.message}` : "Failed to save policy.", "error");
    } finally {
      setSaving(false);
    }
  };

  // Closing the tab / reloading with unsaved edits asks first.
  useEffect(() => {
    if (!isDirty) return undefined;
    const warn = (e) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [isDirty]);

  // In-app navigation (sidebar / links) with unsaved edits asks first. BrowserRouter has no route blocker, so internal link clicks are intercepted.
  useEffect(() => {
    if (!isDirty) return undefined;
    const onClick = (e) => {
      const a = e.target?.closest?.("a[href]");
      if (!a || a.target === "_blank" || e.defaultPrevented || e.metaKey || e.ctrlKey) return;
      const href = a.getAttribute("href") || "";
      if (!href.startsWith("/") || href.startsWith("//")) return;
      if (!window.confirm("You have unsaved policy changes. Leave this page and discard them?")) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    document.addEventListener("click", onClick, true);
    return () => document.removeEventListener("click", onClick, true);
  }, [isDirty]);

  // Browser Back with unsaved edits asks first (popstate guard; see unsavedBackGuard.js).
  useEffect(() => {
    if (!isDirty) return undefined;
    return installBackGuard(window, () => window.confirm("You have unsaved policy changes. Leave this page and discard them?"));
  }, [isDirty]);

  const handleToggleIntegration = async (category, providerKey, currentlyEnabled) => {
    // Optimistic update so the toggle feels instant, reverted on failure.
    const prevIntegrations = policy.integrations;
    const next = policy.integrations.map((i) =>
      i.category === category && i.providerKey === providerKey ? { ...i, enabled: !currentlyEnabled } : i
    );
    setPolicy({ ...policy, integrations: next });
    try {
      if (currentlyEnabled) {
        await disablePolicyIntegration(policy.id, category, providerKey);
      } else {
        await enablePolicyIntegration(policy.id, category, providerKey);
      }
      addToast?.(`${INTEGRATION_LABELS[providerKey] || providerKey} ${currentlyEnabled ? "disabled" : "enabled"}.`, "success");
    } catch {
      setPolicy((p) => ({ ...p, integrations: prevIntegrations }));
      addToast?.("Failed to update integration.", "error");
    }
  };

  if (loading) {
    return (
      <div className="bg-background min-h-screen p-6 lg:p-8">
        <p className="text-[13px] text-foreground-muted">Loading payroll policy…</p>
      </div>
    );
  }

  if (!policy) {
    return (
      <div className="bg-background min-h-screen p-6 lg:p-8">
        <p className="text-[13px] text-foreground-muted">Could not load payroll policy.</p>
      </div>
    );
  }

  return (
    <div className="bg-background min-h-screen p-6 lg:p-8 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-[12px] bg-error flex items-center justify-center shadow-[0_2px_8px_rgba(255,110,134,0.3)]">
            <Settings size={20} className="text-white" />
          </div>
          <div>
            <h1 className="text-[28px] font-extrabold tracking-tight text-foreground">
              Payroll Policy
            </h1>
            <p className="text-[13px] font-medium text-foreground-muted">
              Central configuration for how payroll is calculated and processed
            </p>
          </div>
        </div>
        <span className="rounded-full bg-error/10 border border-error/20 px-3.5 py-1.5 text-[11px] font-bold text-error">
          <span data-testid="policy-badge">{policy.displayName || policy.name}</span>
        </span>
      </div>

      {/* Tabs */}
      <div className="sticky top-16 z-20 flex flex-wrap items-center justify-between gap-2 rounded-[14px] border border-border bg-surface/95 px-2 py-1.5 backdrop-blur" data-testid="policy-tab-bar">
      <div className="flex gap-1 bg-surface-muted rounded-[14px] p-1 w-fit flex-wrap">
        {tabs.map((t, i) => {
          const tabDirty = DRAFT_TAB_KEYS[i].some((k) => k in draft);
          return (
            <button
              key={t}
              onClick={() => setActiveTab(i)}
              className={`inline-flex items-center gap-1.5 px-4 py-2 rounded-[12px] text-[13px] font-semibold transition-all duration-200 ${
                activeTab === i
                  ? "bg-surface text-error shadow-[0_1px_3px_rgba(0,0,0,0.08)]"
                  : "text-foreground-muted hover:text-foreground"
              }`}
            >
              {t}
              {tabDirty && <span className="h-1.5 w-1.5 rounded-full bg-warning" title="Unsaved changes" />}
            </button>
          );
        })}
      </div>
      <SaveControls
        changes={dirtyKeys.map((k) => DRAFT_SECTION_LABELS[k] || k)}
        errorCount={errorCount}
        saving={saving}
        saveError={saveError}
        onSave={saveDraft}
        onDiscard={discardDraft}
      />
      </div>

      {/* General */}
      {activeTab === 0 && (
        <Card className="space-y-5">
          <div className="rounded-[12px] bg-info/5 border border-info/15 px-4 py-3 text-[12px] text-foreground-muted flex items-center gap-2">
            <Info size={14} className="text-info shrink-0" />
            <span>
              Values below are inherited from the <strong>Super Admin&apos;s</strong> master configuration. You can overwrite any unlocked field — changes apply only to your organization.
              {" "}Edit the fields, then click <strong>Save changes</strong> at the top of the page.
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label={<span className="flex items-center gap-1">Policy Name <InheritedDefaultsNote /></span>}>
              <input
                className={inputClass}
                value={view.name ?? ""}
                onChange={(e) => setDraftField("name", e.target.value)}
                aria-invalid={Boolean(errors.name)}
              />
              <FieldError message={errors.name} />
            </Field>
            <Field label="Status">
              <select
                className={inputClass}
                value={view.status}
                onChange={(e) => setDraftField("status", e.target.value)}
              >
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
                <option value="draft">Draft</option>
              </select>
            </Field>
          </div>
          <Field label="Description">
            <textarea
              className={inputClass}
              rows={2}
              value={view.description ?? ""}
              onChange={(e) => setDraftField("description", e.target.value)}
            />
          </Field>
          <Field label="Effective Date">
            <input
              type="date"
              className={inputClass}
              value={view.effectiveDate ?? ""}
              onChange={(e) => setDraftField("effectiveDate", e.target.value)}
            />
            <FieldError message={errors.effectiveDate} />
          </Field>

          <div>
            <div className="flex items-center justify-between mb-2">
              <span className="block text-[12px] font-semibold text-foreground-muted">
                Payroll Calculation Mode
              </span>
              <LockNote lock={getLock(policy.policyLocks, ["calculation_mode"])} formatValue={(v) => CALCULATION_MODE_LABELS[v] || v} />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {Object.entries(CALCULATION_MODE_LABELS).map(([mode, label]) => {
                const calcModeLock = getLock(policy.policyLocks, ["calculation_mode"]);
                const isLockedOut = calcModeLock && mode !== calcModeLock.value;
                return (
                  <button
                    key={mode}
                    disabled={saving || isLockedOut}
                    onClick={() => handleCalculationModeChange(mode)}
                    title={isLockedOut ? `Locked by your organization's compliance policy to ${CALCULATION_MODE_LABELS[calcModeLock.value] || calcModeLock.value}` : undefined}
                    className={`rounded-[12px] border px-4 py-3 text-left transition-all ${
                      policy.calculationMode === mode
                        ? "border-error bg-error/5"
                        : "border-border hover:border-error/40"
                    } ${isLockedOut ? "opacity-50 cursor-not-allowed hover:border-border" : ""}`}
                  >
                    <div className="flex items-center gap-2">
                      <p className="text-[13px] font-bold text-foreground">{label}</p>
                      {isLockedOut && <Lock size={12} className="text-foreground-muted" />}
                    </div>
                    {mode === "simple" && (
                      <p className="text-[11px] text-foreground-muted mt-1">{scope.hasIndia ? "Net = Gross − Unpaid Leave. No PF/ESI/PT/TDS." : "Net = Gross − Unpaid Leave. No statutory deductions."}</p>
                    )}
                  </button>
                );
              })}
            </div>
            <p className="text-[11px] text-foreground-muted mt-2">
              Switching modes only affects future payroll runs — never already-approved or paid ones.
              {" "}A mode change is saved as soon as you confirm it.
            </p>
          </div>

          {scope.showSalaryStructure && (
          <>
          <div className="mt-5">
            <div className="flex items-center justify-between mb-2">
              <span className="block text-[12px] font-semibold text-foreground-muted">
                Salary Structure
              </span>
            </div>
            <p className="text-[11px] text-foreground-muted mb-2">
              Default percentages inherited from the <strong>Super Admin&apos;s</strong> configuration. Percentage of monthly gross paid as Basic and HRA for employees without their own explicit
              amounts set — Special Allowance is always whatever&apos;s left of gross.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {(() => {
                const basicLock = getLock(policy.policyLocks, ["basic_pct"]);
                const hraLock = getLock(policy.policyLocks, ["hra_pct"]);
                return (
                  <>
                    <Field label={<span className="flex items-center gap-1">Basic % of Gross <LockNote lock={basicLock} formatValue={(v) => `${v}%`} /><InheritedDefaultsNote hasLock={!!basicLock} /></span>}>
                      <input
                        type="number" step="0.01" min="0" max="100" className={inputClass}
                        value={view.basicPct ?? ""}
                        disabled={!!basicLock}
                        onChange={(e) => setDraftField("basicPct", e.target.value)}
                        aria-invalid={Boolean(errors.basicPct)}
                      />
                      <FieldError message={errors.basicPct} />
                    </Field>
                    <Field label={<span className="flex items-center gap-1">HRA % of Gross <LockNote lock={hraLock} formatValue={(v) => `${v}%`} /><InheritedDefaultsNote hasLock={!!hraLock} /></span>}>
                      <input
                        type="number" step="0.01" min="0" max="100" className={inputClass}
                        value={view.hraPct ?? ""}
                        disabled={!!hraLock}
                        onChange={(e) => setDraftField("hraPct", e.target.value)}
                        aria-invalid={Boolean(errors.hraPct)}
                      />
                      <FieldError message={errors.hraPct} />
                    </Field>
                  </>
                );
              })()}
            </div>
            <FieldError message={errors.salary} />
          </div>

          </>
          )}
          {scope.showIndiaCtc && (
          <>
          {/* India CTC convention (policy ctc_includes_employer_contributions). */}
          <div className="mt-5 rounded-[12px] border border-border p-3">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-[13px] font-semibold text-foreground">CTC includes employer contributions (India)</p>
                <p className="text-[11px] text-foreground-muted mt-0.5">
                  {policy.ctcIncludesEmployerContributions
                    ? "On: employer PF, employer ESI and EDLI are paid out of each India employee's CTC. Monthly gross is reduced so gross + these contributions = CTC ÷ 12 (e.g. CTC ₹12,00,000 → gross ₹98,200 + employer PF ₹1,800)."
                    : "Off: monthly gross = CTC ÷ 12, and employer PF, ESI and EDLI are paid on top of CTC (e.g. CTC ₹12,00,000 → gross ₹1,00,000 + employer PF ₹1,800)."}
                  {" "}Applies to India employees from the next payroll run; approved payslips never change. Overtime and bonuses stay on top of CTC.
                </p>
              </div>
              <Toggle
                checked={!!policy.ctcIncludesEmployerContributions}
                disabled={saving}
                onChange={() => {
                  const next = !policy.ctcIncludesEmployerContributions;
                  const msg = next
                    ? "Include employer PF, ESI and EDLI in CTC? Every India employee's gross and net pay will be lower from the next payroll run."
                    : "Pay employer PF, ESI and EDLI on top of CTC again? Every India employee's gross and net pay will be higher from the next payroll run.";
                  if (window.confirm(msg)) handleSaveGeneral({ ctcIncludesEmployerContributions: next });
                }}
              />
            </div>
          </div>

          </>
          )}
          {scope.showSalaryStructure && (
          <>
          <div className="mt-5">
            <span className="block text-[12px] font-semibold text-foreground-muted mb-2">
              Special Allowance
            </span>
            <p className="text-[11px] text-foreground-muted mb-2">
              Special Allowance is always whatever&apos;s left of gross after Basic, HRA, and any named components below.
              Components are defined by your <strong>Super Admin</strong> — you can adjust the value where override is allowed.
            </p>
            {(view.allowanceComponents || []).length === 0 ? (
              <p className="text-[11px] text-foreground-disabled italic">No named allowance components configured.</p>
            ) : (
              <div className="space-y-2">
                {view.allowanceComponents.map((comp) => {
                  const lock = getLock(policy.policyLocks, ["allowance_components", comp.key]);
                  const formatComp = (v) => (v?.pct != null ? `${v.pct}% of gross` : v?.flat_amount != null ? `flat ${v.flat_amount}` : "fixed");
                  return (
                    <Field
                      key={comp.key}
                      label={<span className="flex items-center gap-1">{comp.label} <LockNote lock={lock} formatValue={formatComp} /><InheritedDefaultsNote hasLock={!!lock} /></span>}
                    >
                      <div className="flex items-center gap-2">
                        {/* A component is either a % of gross or a flat amount: typing one clears the other. */}
                        <input
                          type="number" step="0.01" min="0" max="100" className={inputClass}
                          value={comp.pct ?? ""}
                          disabled={!!lock}
                          placeholder="% of gross"
                          onChange={(e) => setAllowance(comp.key, e.target.value === ""
                            ? { pct: null }
                            : { pct: e.target.value, flatAmount: null })}
                        />
                        <input
                          type="number" step="0.01" min="0" className={inputClass}
                          value={comp.flatAmount ?? ""}
                          disabled={!!lock}
                          placeholder="Flat amount"
                          onChange={(e) => setAllowance(comp.key, e.target.value === ""
                            ? { flatAmount: null }
                            : { flatAmount: e.target.value, pct: null })}
                        />
                      </div>
                      <FieldError message={errors[`alloc:${comp.key}`]} />
                    </Field>
                  );
                })}
              </div>
            )}
          </div>
          </>
          )}
          {scope.hasSouthAfrica && (
            <div className="mt-5 rounded-[12px] border border-border p-3" data-testid="policy-za-card">
              <p className="text-[13px] font-semibold text-foreground">South Africa payroll</p>
              <p className="text-[11px] text-foreground-muted mt-0.5">
                South African employees are paid their whole monthly salary as Basic (there is no separate allowance split). Statutory deductions are
                PAYE (employee tax withheld), UIF (an employee and a separate employer contribution) and, for the employer, the Skills Development Levy (SDL)
                where the employer is liable and not exempt. COIDA (workers&apos; compensation) is handled according to your South Africa employer registration.
                Rates, ceilings and effective dates come from the South Africa statutory pack, not from this policy; see Compliance &gt; South Africa Compliance Centre.
              </p>
            </div>
          )}
        </Card>
      )}

      {/* Employee Categories */}
      {activeTab === 1 && (
        <div className="space-y-4">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 items-start">
          {(view.employeeCategories || []).map((cat) => {
            const isIntern = cat.category === "intern";
            const wdLock = getLock(policy.policyLocks, ["employee_categories", cat.category, "working_days"]);
            const ehLock = getLock(policy.policyLocks, ["employee_categories", cat.category, "expected_hours"]);
            const mhLock = getLock(policy.policyLocks, ["employee_categories", cat.category, "minimum_hours"]);
            const pleLock = getLock(policy.policyLocks, ["employee_categories", cat.category, "paid_leave_eligible"]);
            return (
              <ExpandableCard
                key={cat.category}
                title={EMPLOYEE_CATEGORY_LABELS[cat.category] || cat.category}
                subtitle={`${cat.workingDays} working days · ${cat.expectedHours}h expected`}
                badge={
                  <Users size={16} className="text-foreground-muted" />
                }
              >
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                  <Field label={<span className="flex items-center gap-1">Working Days <LockNote lock={wdLock} /></span>}>
                    <input
                      type="number"
                      disabled={!!wdLock}
                      className={`${inputClass} ${wdLock ? "opacity-60 cursor-not-allowed" : ""}`}
                      value={cat.workingDays}
                      onChange={(e) => handleCategoryChange(cat.category, "workingDays", Number(e.target.value))}
                    />
                  </Field>
                  <Field label={<span className="flex items-center gap-1">Expected Hours <LockNote lock={ehLock} /></span>}>
                    <input
                      type="number"
                      disabled={!!ehLock}
                      className={`${inputClass} ${ehLock ? "opacity-60 cursor-not-allowed" : ""}`}
                      value={cat.expectedHours}
                      onChange={(e) => handleCategoryChange(cat.category, "expectedHours", Number(e.target.value))}
                    />
                  </Field>
                  <Field label={<span className="flex items-center gap-1">Minimum Hours <LockNote lock={mhLock} /></span>}>
                    <input
                      type="number"
                      disabled={!!mhLock}
                      className={`${inputClass} ${mhLock ? "opacity-60 cursor-not-allowed" : ""}`}
                      value={cat.minimumHours}
                      onChange={(e) => handleCategoryChange(cat.category, "minimumHours", Number(e.target.value))}
                    />
                  </Field>
                  <Field label="Grace Time (min)">
                    <input
                      type="number"
                      className={inputClass}
                      value={cat.graceTimeMinutes}
                      onChange={(e) => handleCategoryChange(cat.category, "graceTimeMinutes", Number(e.target.value))}
                    />
                  </Field>
                </div>
                <div className="flex items-center justify-between rounded-[10px] bg-background px-4 py-3">
                  <div className="flex items-center gap-2">
                    {(isIntern || pleLock) && <Lock size={14} className="text-foreground-muted" />}
                    <span className="text-[13px] font-semibold text-foreground">
                      Paid Leave Eligible
                    </span>
                  </div>
                  <Toggle
                    checked={isIntern ? false : cat.paidLeaveEligible}
                    disabled={isIntern || !!pleLock}
                    title={isIntern ? "Interns are never eligible for paid leave" : pleLock ? "Locked by your organization's compliance policy" : undefined}
                    onChange={(val) => handleCategoryChange(cat.category, "paidLeaveEligible", val)}
                  />
                </div>
                {isIntern && (
                  <p className="text-[11px] text-foreground-muted">
                    Interns never receive paid leave — this is enforced by the backend regardless of this toggle.
                  </p>
                )}
                <FieldError message={errors[`cat:${cat.category}`]} />
              </ExpandableCard>
            );
          })}
        </div>
          <p className="text-[11px] text-foreground-muted">
            Changes here are saved together with the other policy changes: click <strong>Save changes</strong> at the top of the page.
          </p>
        </div>
      )}

      {/* Leave & Overtime */}
      {activeTab === 2 && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          <Card>
            <div className="flex items-center gap-2 mb-3">
              <CalendarClock size={16} className="text-foreground-muted" />
              <p className="text-[14px] font-bold text-foreground">Standard working day</p>
            </div>
            <StandardDayEditor
              stored={view.standardDayMinutes ?? null}
              effective={view.standardDayMinutes || policy.standardDayEffectiveMinutes || 480}
              packDefaultMinutes={policy.standardDayPackDefaultMinutes}
              countryCodes={entitled}
              error={errors.standardDay}
              onChange={(minutes) => setDraftField("standardDayMinutes", minutes)}
            />
          </Card>

          <Card>
            <div className="flex items-center gap-2 mb-3">
              <CalendarClock size={16} className="text-foreground-muted" />
              <p className="text-[14px] font-bold text-foreground">Overtime Rules</p>
            </div>
            {view.overtimeRule ? (() => {
              const enabledLock = getLock(policy.policyLocks, ["overtime_rule", "enabled"]);
              const approvalLock = getLock(policy.policyLocks, ["overtime_rule", "approval_required"]);
              const minutesLock = getLock(policy.policyLocks, ["overtime_rule", "minimum_overtime_minutes"]);
              return (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1 text-[13px] font-semibold text-foreground">
                    Enable Overtime <LockNote lock={enabledLock} formatValue={(v) => (v ? "on" : "off")} />
                  </span>
                  <Toggle
                    checked={view.overtimeRule.enabled}
                    disabled={!!enabledLock}
                    title={enabledLock ? "Locked by your organization's compliance policy" : undefined}
                    onChange={(val) => setOvertime({ enabled: val })}
                  />
                </div>
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1 text-[13px] font-semibold text-foreground">
                    Approval Required <LockNote lock={approvalLock} formatValue={(v) => (v ? "on" : "off")} />
                  </span>
                  <Toggle
                    checked={view.overtimeRule.approvalRequired}
                    disabled={!view.overtimeRule.enabled || !!approvalLock}
                    title={approvalLock ? "Locked by your organization's compliance policy" : undefined}
                    onChange={(val) => setOvertime({ approvalRequired: val })}
                  />
                </div>
                <Field label={<span className="flex items-center gap-1">Minimum Overtime (minutes) <LockNote lock={minutesLock} /></span>}>
                  <input
                    type="number"
                    min="0"
                    step="1"
                    disabled={!view.overtimeRule.enabled || !!minutesLock}
                    className={`${inputClass} ${minutesLock ? "opacity-60 cursor-not-allowed" : ""}`}
                    value={view.overtimeRule.minimumOvertimeMinutes ?? ""}
                    onChange={(e) => setOvertime({ minimumOvertimeMinutes: e.target.value })}
                  />
                  <FieldError message={errors.overtimeMinutes} />
                </Field>
                <div className="border-t border-border pt-3 space-y-3" data-testid="overtime-rate">
                  <p className="text-[13px] font-bold text-foreground">Overtime rate</p>
                  <p className="text-[11px] text-foreground-muted">
                    Your country&apos;s compliance pack decides the basis and multiplier where it defines them. These values are used only where the pack has none.
                    If neither exists, overtime is not paid and Payroll Readiness shows &ldquo;Set an overtime rate&rdquo;.
                  </p>
                  <Field label="Counted per">
                    <select className={inputClass} disabled={!view.overtimeRule.enabled} value={view.overtimeRule.overtimeBasis || ""}
                      onChange={(e) => setOvertime({ overtimeBasis: e.target.value || null })}>
                      <option value="">Not set</option>
                      <option value="daily">Day (hours above the standard day)</option>
                      <option value="weekly">Week (hours above the standard week)</option>
                    </select>
                    <FieldError message={errors.overtimeBasis} />
                  </Field>
                  <Field label="Overtime base (what the hourly rate is taken from)">
                    <select className={inputClass} disabled={!view.overtimeRule.enabled} value={basedFallback ? "gross" : (view.overtimeRule.overtimeBase || "")}
                      onChange={(e) => setOvertime({ overtimeBase: e.target.value || null })} data-testid="overtime-base">
                      <option value="">{scope.hasIndia ? "Default (India: Basic + DA if you have DA, else Basic · other countries: monthly gross)" : "Default (monthly gross)"}</option>
                      <option value="gross">Monthly gross</option>
                      {scope.showSalaryStructure && <option value="basic">Basic only</option>}
                      {scope.showSalaryStructure && <option value="basic_da">Basic + DA</option>}
                    </select>
                    {basedFallback && (
                      <p className="text-[11px] text-warning mt-1" data-testid="overtime-base-fallback">
                        The saved Overtime base ({view.overtimeRule.overtimeBase === "basic_da" ? "Basic + DA" : "Basic only"}) does not apply to your country - overtime is calculated on monthly gross. Choose Monthly gross to clear this note.
                      </p>
                    )}
                    <p className="text-[11px] text-foreground-muted mt-1">Where a country&apos;s rules fix the base (for example UAE: Basic wage), that rule is used instead.</p>
                  </Field>
                  <Field label="Overtime multiplier (e.g. 1.5 = time and a half)">
                    <input type="number" min="0" step="0.01" disabled={!view.overtimeRule.enabled} className={inputClass}
                      value={view.overtimeRule.overtimeMultiplier ?? ""} onChange={(e) => setOvertime({ overtimeMultiplier: e.target.value })} />
                    <FieldError message={errors.overtimeMultiplier} />
                  </Field>
                  {view.overtimeRule.overtimeBasis === "weekly" && (
                    <div className="grid grid-cols-2 gap-3">
                      <Field label="Second-band multiplier (optional)">
                        <input type="number" min="0" step="0.01" disabled={!view.overtimeRule.enabled} className={inputClass}
                          value={view.overtimeRule.overtimeTier2Multiplier ?? ""} onChange={(e) => setOvertime({ overtimeTier2Multiplier: e.target.value })} />
                        <FieldError message={errors.overtimeTier2} />
                      </Field>
                      <Field label="…above weekly hours">
                        <input type="number" min="0" step="0.5" disabled={!view.overtimeRule.enabled} className={inputClass}
                          value={view.overtimeRule.overtimeTier2AfterWeeklyHours ?? ""} onChange={(e) => setOvertime({ overtimeTier2AfterWeeklyHours: e.target.value })} />
                        <FieldError message={errors.overtimeTier2After} />
                      </Field>
                    </div>
                  )}
                </div>
                <p className="text-[11px] text-foreground-muted">Saved with <strong>Save changes</strong> at the top of the page.</p>
              </div>
              );
            })() : (
              <p className="text-[12px] text-foreground-muted">No overtime rule configured yet.</p>
            )}
          </Card>

          <Card>
            <p className="text-[14px] font-bold text-foreground mb-3">Leave Rules</p>
            <p className="text-[12px] text-foreground-muted">
              Paid Leave, Unpaid Leave, Half Day, Absent, Holiday, Week Off, and Intern Leave rules are configured
              here per policy. Detailed per-rule editing UI ships alongside the Leave Rules backend endpoints
              (planned next).
            </p>
          </Card>
        </div>
      )}

      {/* Integrations */}
      {activeTab === 3 && (
        <p className="flex items-center gap-2 text-[12px] text-foreground-muted">
          <Info size={13} className="shrink-0 text-info" />
          Settings on this tab are saved as soon as you change them.
        </p>
      )}
      {activeTab === 3 && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
          {INTEGRATION_CATEGORY_ORDER.map((cat) => {
            const items = policy.integrations.filter((i) => i.category === cat);
            // The attendance card also holds the payroll attendance-gate
            // settings, so it renders even with no attendance integrations.
            if (!items.length && cat !== "attendance") return null;
            return (
              <Card key={cat}>
                <div className="flex items-center gap-2 mb-3">
                  <Plug size={16} className="text-foreground-muted" />
                  <p className="text-[14px] font-bold text-foreground">
                    {INTEGRATION_CATEGORY_LABELS[cat]}
                  </p>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {items.map((i) => {
                    const lockInfo = INTEGRATION_STATUS[i.providerKey];
                    return (
                      <div
                        key={i.providerKey}
                        title={lockInfo?.tooltip}
                        className="flex items-center justify-between rounded-[10px] bg-background px-4 py-3"
                      >
                        <span className="flex items-center gap-2 text-[13px] font-semibold text-foreground">
                          {INTEGRATION_LABELS[i.providerKey] || i.providerKey}
                          {lockInfo && <StatusBadge label={lockInfo.label} tone={lockInfo.tone} />}
                        </span>
                        <Toggle
                          checked={lockInfo?.forceOff ? false : i.enabled}
                          disabled={Boolean(lockInfo)}
                          title={lockInfo?.tooltip}
                          onChange={() => handleToggleIntegration(cat, i.providerKey, i.enabled)}
                        />
                      </div>
                    );
                  })}
                </div>
                {cat === "banking" && (
                  <div className="mt-4 border-t border-border pt-4">
                    <Field label="Bank Transfer File Format">
                      <select
                        className={inputClass}
                        value={policy.bankExportFormat || "pdf"}
                        onChange={(e) => handleSaveGeneral({ bankExportFormat: e.target.value })}
                      >
                        <option value="csv">CSV</option>
                        <option value="xlsx">Excel (.xlsx)</option>
                        <option value="txt">TXT</option>
                        <option value="pdf">PDF</option>
                      </select>
                    </Field>
                    <p className="text-[11px] text-foreground-muted mt-2">
                      Used to generate the downloadable bank transfer file when a payroll run is approved.
                    </p>
                  </div>
                )}
                {cat === "attendance" && (
                  <div className="mt-4 border-t border-border pt-4 space-y-3">
                    <div className="flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-[13px] font-semibold text-foreground">Require complete attendance before payroll runs</p>
                        <p className="text-[11px] text-foreground-muted mt-0.5">
                          When on, a payroll run is blocked until every employee below has attendance (present, absent or leave) for every working day of the period. Days with no attendance are otherwise paid as present. Admins can still override a run with a recorded reason.
                        </p>
                      </div>
                      <Toggle
                        checked={policy.attendanceRequired !== false}
                        disabled={saving}
                        onChange={() => handleSaveGeneral({ attendanceRequired: policy.attendanceRequired === false })}
                      />
                    </div>
                    <div className="flex items-center justify-between gap-3" data-testid="allow-before-period-end">
                      <div className="min-w-0">
                        <p className="text-[13px] font-semibold text-foreground">Allow payroll before the period ends</p>
                        <p className="text-[11px] text-foreground-muted mt-0.5">
                          Off (default): a payroll run can only be created for a period that has already ended. On: the current period (started, not yet ended) can also be run. A period that has not started is never allowed.
                        </p>
                      </div>
                      <Toggle
                        checked={policy.allowPayrollBeforePeriodEnd === true}
                        disabled={saving}
                        onChange={() => handleSaveGeneral({ allowPayrollBeforePeriodEnd: policy.allowPayrollBeforePeriodEnd !== true })}
                      />
                    </div>
                    <Field label="Applies to">
                      <div className="flex flex-wrap gap-3">
                        {ATTENDANCE_EMPLOYMENT_TYPES.map((t) => {
                          const selected = policy.attendanceRequiredEmploymentTypes || [];
                          const checked = selected.length === 0 || selected.includes(t);
                          return (
                            <label key={t} className="flex items-center gap-1.5 text-[12px] text-foreground cursor-pointer">
                              <input
                                type="checkbox"
                                checked={checked}
                                disabled={saving || policy.attendanceRequired === false}
                                onChange={() => {
                                  const current = selected.length === 0 ? [...ATTENDANCE_EMPLOYMENT_TYPES] : selected;
                                  const next = checked ? current.filter((x) => x !== t) : [...current, t];
                                  if (next.length === 0) {
                                    addToast?.("Select at least one employment type, or turn the requirement off.", "error");
                                    return;
                                  }
                                  // Every type selected is stored as [] (= all employees).
                                  handleSaveGeneral({ attendanceRequiredEmploymentTypes: next.length === ATTENDANCE_EMPLOYMENT_TYPES.length ? [] : next });
                                }}
                              />
                              {t}
                            </label>
                          );
                        })}
                      </div>
                    </Field>
                    <Field label="Weekly off days (not expected in attendance)">
                      <div className="flex flex-wrap gap-3">
                        {WEEKDAY_OPTIONS.map((d) => {
                          const offDays = policy.attendanceWeeklyOffDays ?? DEFAULT_WEEKLY_OFF_DAYS;
                          const checked = offDays.includes(d.value);
                          return (
                            <label key={d.value} className="flex items-center gap-1.5 text-[12px] text-foreground cursor-pointer">
                              <input
                                type="checkbox"
                                checked={checked}
                                disabled={saving || policy.attendanceRequired === false}
                                onChange={() => {
                                  const next = checked ? offDays.filter((x) => x !== d.value) : [...offDays, d.value].sort();
                                  if (next.length >= 7) {
                                    addToast?.("At least one day of the week must be a working day.", "error");
                                    return;
                                  }
                                  handleSaveGeneral({ attendanceWeeklyOffDays: next });
                                }}
                              />
                              {d.label}
                            </label>
                          );
                        })}
                      </div>
                    </Field>
                    <p className="text-[11px] text-foreground-muted">
                      Company holidays from the Attendance › Holidays tab are excluded automatically.
                    </p>
                  </div>
                )}
                {cat === "notifications" && <PayrollEmailSettingsPanel />}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}