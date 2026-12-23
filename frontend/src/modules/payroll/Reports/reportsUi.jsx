import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, Loader2 } from "lucide-react";
import { LoadError } from "../../../components/LoadState";
import { createCurrencyFormatterForCode } from "../../../utils/currency";
import { employeeSearchFields, matchesSearch } from "../../../utils/search";
import { useSearchInput } from "../../../utils/useSearchInput";
import { getEmployees } from "../../../service/payrollService";
import { toEmployeeCountryCode } from "../EntitledCountriesContext";

// Shared building blocks for /payroll/reports and its country panels: one
// input / field / button style, one date and money format, a searchable
// employee picker and a load state that never shows an error as "no data".

export const inputClass =
  "w-full rounded-[12px] border border-border bg-background px-3.5 py-2.5 text-[13px] text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 transition-all duration-200 disabled:opacity-60";
export const cardClass = "rounded-[14px] border border-border bg-surface p-5";
export const sectionTitleClass = "flex items-center gap-2 text-[15px] font-bold text-foreground";
export const labelTextClass = "mb-1.5 block text-[11px] font-bold uppercase tracking-widest text-foreground-muted";

export function Field({ label, children, className = "" }) {
  return (
    <label className={`block ${className}`}>
      <span className={labelTextClass}>{label}</span>
      {children}
    </label>
  );
}

const buttonBase = "inline-flex items-center justify-center gap-1.5 rounded-[12px] px-4 py-2 text-[13px] font-bold transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40";
export const primaryButtonClass = `${buttonBase} bg-primary text-white hover:bg-primary-hover`;
export const secondaryButtonClass = `${buttonBase} border border-border bg-surface text-foreground-secondary hover:bg-surface-muted`;
export const smallButton = "!px-3 !py-1.5 !text-[12px]";

// Compact controls for dense filing tables (South Africa SARS filing).
export const compactInput = "rounded-lg border border-border bg-surface px-2 py-1 text-[12px] text-foreground";
export const compactButton = "rounded-lg border border-border px-3 py-1.5 text-[12px] font-semibold text-foreground hover:bg-surface-muted disabled:opacity-40";
export const compactPrimaryButton = "rounded-lg bg-primary px-3 py-1.5 text-[12px] font-semibold text-white hover:opacity-90 disabled:opacity-40";

export function PrimaryButton({ busy, busyLabel = "Working…", children, className = "", ...props }) {
  return (
    <button type="button" {...props} disabled={busy || props.disabled} className={`${primaryButtonClass} ${className}`}>
      {busy && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
      {busy ? busyLabel : children}
    </button>
  );
}

// Success / error / info line under a form.
export function Notice({ tone = "success", children }) {
  if (!children) return null;
  const styles = {
    success: ["bg-success/10 text-success", CheckCircle2],
    error: ["bg-error/10 text-error", AlertTriangle],
    warning: ["bg-warning/10 text-foreground", AlertTriangle],
    info: ["bg-surface-muted text-foreground-secondary", Info],
  }[tone] || ["bg-surface-muted text-foreground-secondary", Info];
  const Icon = styles[1];
  return (
    <p role={tone === "error" ? "alert" : "status"} className={`flex items-start gap-2 rounded-[12px] px-3.5 py-2.5 text-[12px] ${styles[0]}`}>
      <Icon size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

export function LoadingLine({ children = "Loading…" }) {
  return (
    <p role="status" className="flex items-center gap-2 py-6 text-[13px] text-foreground-muted">
      <Loader2 size={14} className="animate-spin" aria-hidden="true" /> {children}
    </p>
  );
}

export function EmptyLine({ children }) {
  return <p className="py-6 text-center text-[13px] text-foreground-muted">{children}</p>;
}

// Loading, error (with Retry) or the content — never an error shown as an empty list.
export function LoadGate({ state, loadingText, children }) {
  if (state.loading) return <LoadingLine>{loadingText}</LoadingLine>;
  if (state.error) return <LoadError message={state.error} onRetry={state.reload} />;
  return children;
}

// "2026-07-31" -> "31 Jul 2026"; anything unparseable is shown as given.
export function formatDate(value) {
  if (!value) return "—";
  const text = String(value);
  const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(text) ? `${text}T00:00:00` : text);
  return Number.isNaN(d.getTime()) ? text : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTimeShort(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? String(value)
    : d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

// Amount in one explicit currency (₹1,00,000.00 / £8,000.00); "—" when there is no amount.
export function formatMoney(amount, currency) {
  if (amount == null || amount === "" || Number.isNaN(Number(amount))) return "—";
  return currency ? createCurrencyFormatterForCode(currency)(Number(amount)) : Number(amount).toLocaleString();
}


// GET list responses come as an array or wrapped in { data } / { items }.
export const asList = (res) => (Array.isArray(res) ? res : res?.data || res?.items || []);

// { data, loading, error, refreshing, reload } for `fetcher` (keep it stable
// with useCallback; a new fetcher loads again). reload keeps the current data
// on screen while it refreshes.
export function useLoadState(fetcher) {
  const [state, setState] = useState({ for: null, data: null, error: "", refreshing: false });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let cancelled = false;
    Promise.resolve()
      .then(fetcher)
      .then(
        (data) => !cancelled && setState({ for: fetcher, data, error: "", refreshing: false }),
        (err) => !cancelled && setState({ for: fetcher, data: null, error: err?.message || "Could not load this.", refreshing: false }),
      );
    return () => { cancelled = true; };
  }, [fetcher, tick]);
  const reload = useCallback(() => {
    setState((s) => ({ ...s, refreshing: true }));
    setTick((t) => t + 1);
  }, []);
  const current = state.for === fetcher;
  return {
    data: current ? state.data : null,
    error: current ? state.error : "",
    loading: !current,
    refreshing: state.refreshing,
    reload,
  };
}

// One country's employees for EmployeeSelect ({ data, loading, error, reload });
// a failed load is an error, never "no employees".
export function useCountryEmployees(country) {
  const fetcher = useCallback(
    () => getEmployees({ limit: 1000 }, { throwOnError: true })
      .then((list) => list.filter((e) => toEmployeeCountryCode(e.countryCode || e.country_code) === country)),
    [country],
  );
  return useLoadState(fetcher);
}

// Searchable single-employee picker: a search box narrows a labelled <select>.
// The chosen employee stays listed even when the search hides it.
export function EmployeeSelect({ employees, value, onChange, label = "Employee", loading = false, error = "", id }) {
  const autoId = useId();
  const selectId = id || autoId;
  const [typed, setTyped, query] = useSearchInput();
  const list = useMemo(() => employees || [], [employees]);
  const shown = useMemo(
    () => list.filter((e) => String(e.id) === String(value) || matchesSearch(query, employeeSearchFields(e))),
    [list, query, value],
  );
  const placeholder = loading ? "Loading employees…" : error ? "Employees could not be loaded"
    : list.length === 0 ? "No employees in this country"
    : shown.length === 0 ? "No employee matches the search" : "Select an employee…";
  return (
    <div>
      <label htmlFor={selectId} className={labelTextClass}>{label}</label>
      {list.length > 8 && (
        <input
          type="search"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          placeholder="Search name or code"
          aria-label={`Search ${label.toLowerCase()}`}
          className={`${inputClass} mb-2`}
        />
      )}
      <select id={selectId} className={inputClass} value={value} onChange={(e) => onChange(e.target.value)} disabled={loading || !!error}>
        <option value="">{placeholder}</option>
        {shown.map((e) => (
          <option key={e.id} value={e.id}>{e.name || e.employeeName}{e.employeeCode ? ` (${e.employeeCode})` : ""}</option>
        ))}
      </select>
      {error && <p role="alert" className="mt-1 text-[12px] text-error">{error}</p>}
    </div>
  );
}

// Plain-language label for a status enum: "NOT_SENT" -> "Not sent".
export function statusLabel(value) {
  if (value == null || value === "") return "—";
  const text = String(value).replace(/_/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}
