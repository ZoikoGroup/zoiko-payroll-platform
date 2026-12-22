import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Building2,
  CheckCircle2,
  ChevronDown,
  Clock3,
  CreditCard,
  Download,
  FileText,
  Hourglass,
  Mail,
  RefreshCcw,
  RotateCcw,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { IncludeTestToggle, TestBadge } from "../../components/superAdmin/TestOrgControls";
import BillingEmailsDrawer from "../../components/superAdmin/BillingEmailsDrawer";
import PaymentTermsDialog from "../../components/superAdmin/PaymentTermsDialog";
import BillingEmailSettingsDialog from "../../components/superAdmin/BillingEmailSettingsDialog";
import OrganizationDetailDrawer from "../../components/superAdmin/OrganizationDetailDrawer";
import SubscriptionOverview from "../../components/superAdmin/SubscriptionOverview";
import PlanLimitsDialog from "../../components/superAdmin/PlanLimitsDialog";
import TaxRulesDialog from "../../components/superAdmin/TaxRulesDialog";
import ToolbarMenu from "../../components/superAdmin/ToolbarMenu";
import QaDiagnosticsDialog from "../../components/superAdmin/QaDiagnosticsDialog";
import DunningPolicyDialog from "../../components/superAdmin/DunningPolicyDialog";
import IssuingEntityDialog from "../../components/superAdmin/IssuingEntityDialog";
import Modal from "../../components/Modal";
import StatusPill from "../../components/StatusPill";
import { useToast } from "../../context/ToastContext";
import { getOverLimitOrganizations, listAllSubscriptions, syncOrganizationFromStripe } from "../../service/commandCenterService";
import { exportToCsv } from "../../utils/exportTable";
import { calendarDaysUntil, formatBillingDate, relativeBillingDays } from "../../utils/billingDates";
import { matchesSearch } from "../../utils/search";

// ── Status model ──────────────────────────────────────────────────────────
// One status per org, resolved on the server (billing/plan_resolver.py:
// resolved_status folds the trial stage in, so a closed trial never reads as
// running). Older responses without it fall back to status + trial_stage.
const STATUS_META = {
  ACTIVE: { pill: "active", label: "Paying", hint: "Active paid subscription", rank: 3 },
  INCOMPLETE: { pill: "on_hold", label: "Payment pending", hint: "Paid sign-up whose first payment hasn't gone through - Core access until it does", rank: 1 },
  TRIALING: { pill: "pending", label: "In trial", hint: "Free trial in progress (Core features)", rank: 4 },
  GRACE: { pill: "on_hold", label: "Trial ended · grace", hint: "Trial ended - read-only grace period before closure", rank: 1 },
  TRIAL_CLOSED: { pill: "rejected", label: "Trial closed", hint: "Trial and grace period have both ended", rank: 5 },
  PAST_DUE: { pill: "suspended", label: "Past due", hint: "Payment failed - in dunning", rank: 0 },
  SUSPENDED: { pill: "suspended", label: "Suspended", hint: "Subscription suspended", rank: 0 },
  CANCELLED: { pill: "deactivated", label: "Cancelled", hint: "Subscription cancelled", rank: 6 },
  NONE: { pill: "inactive", label: "No subscription", hint: "Never subscribed (often created before billing existed)", rank: 7 },
};

function displayStatus(row) {
  if (row.resolved_status && STATUS_META[row.resolved_status]) return row.resolved_status;
  if (row.status === "TRIALING") {
    if (row.trial_stage === "GRACE_READONLY") return "GRACE";
    if (row.trial_stage === "CLOSED") return "TRIAL_CLOSED";
    return "TRIALING";
  }
  return STATUS_META[row.status] ? row.status : "NONE";
}

// A paying org whose period has ended without a renewal (decision D6: flag
// it, never change its status automatically).
function statusLabel(row) {
  const ds = displayStatus(row);
  if (ds === "ACTIVE" && row.renewal_overdue) return "Paying · renewal overdue";
  return STATUS_META[ds]?.label || ds;
}

function statusPill(row) {
  const ds = displayStatus(row);
  if (ds === "ACTIVE" && row.renewal_overdue) return "on_hold";
  return STATUS_META[ds]?.pill || "inactive";
}

const CLASSIFICATION_LABEL = {
  COMMERCIAL_ACTIVE: "Commercial",
  NON_CHARGEABLE: "Non-chargeable",
  LEGACY: "Legacy",
  INTERNAL: "Internal",
  DEMO: "Demo",
  QA: "QA",
};

const ROUTE_LABEL = {
  STANDALONE: "Standalone",
  ZOIKO_ONE_BUNDLE: "Zoiko One bundle",
  ENTERPRISE_ORDER_FORM: "Enterprise order form",
};

const DUNNING_LABEL = {
  RETRY: "Retrying payment",
  RESTRICT_EXPANSION: "Expansion restricted",
  RESTRICT_NEW_RUN: "New runs restricted",
  READ_ONLY: "Read-only",
};
const DUNNING_PILL = {
  RETRY: "pending",
  RESTRICT_EXPANSION: "on_hold",
  RESTRICT_NEW_RUN: "on_hold",
  READ_ONLY: "rejected",
};

function isOverCountryLimit(row) {
  if ((row.countries_over_limit || 0) > 0) return true;
  return row.countries_limit != null && (row.countries_used || 0) > row.countries_limit;
}

function needsAttention(row) {
  const ds = displayStatus(row);
  return ds === "PAST_DUE" || ds === "SUSPENDED" || ds === "GRACE" || ds === "INCOMPLETE" ||
    Boolean(row.renewal_overdue) || isOverCountryLimit(row) ||
    (Boolean(row.dunning_stage) && ds !== "CANCELLED" && ds !== "NONE");
}

// Quick segments shown as KPI cards - each one is also a filter.
// B1: the segment of each row is decided on the server (billing/status_definitions.py), the same definition
// Revenue & Collections uses, so a count here always matches the same count there.
const SEGMENTS = [
  { key: "all", label: "All organizations", icon: Building2, test: () => true },
  { key: "paying", label: "Paying", icon: CheckCircle2, test: (r) => r.segment === "paying", hint: "Active subscription on a priced plan (MRR above $0)" },
  { key: "free_plan", label: "Free plan", icon: CheckCircle2, test: (r) => r.segment === "free_plan", hint: "Active on a $0 plan such as Core" },
  { key: "contract", label: "Contract", icon: FileText, test: (r) => r.segment === "contract", hint: "Billed by an accepted order form" },
  { key: "renewal", label: "Renewal overdue", icon: Clock3, test: (r) => Boolean(r.renewal_overdue), tone: "error" },
  { key: "trial", label: "In trial", icon: Hourglass, test: (r) => r.segment === "in_trial" },
  { key: "ended", label: "Trial ended", icon: Hourglass, test: (r) => r.segment === "trial_ended" },
  { key: "attention", label: "Needs attention", icon: AlertTriangle, test: needsAttention, tone: "error" },
  { key: "over_limit", label: "Over a plan limit", icon: AlertTriangle, test: (r) => (r.plan_limits_over || []).length > 0, tone: "error", hint: "Above a pay schedule, payroll run, entity, country or worker limit of its plan" },
  { key: "none", label: "No subscription", icon: CreditCard, test: (r) => r.segment === "no_subscription" },
];

function keyDate(row) {
  const ds = displayStatus(row);
  if (ds === "TRIAL" || ds === "TRIALING") return { label: "Trial ends", iso: row.current_period_end };
  if (ds === "GRACE") return { label: "Closes", iso: row.grace_period_ends_at };
  if (ds === "TRIAL_CLOSED") return { label: "Closed", iso: row.grace_period_ends_at || row.current_period_end };
  if (ds === "ACTIVE" && row.renewal_overdue) return { label: "Renewal overdue since", iso: row.current_period_end };
  if (ds === "ACTIVE") return { label: "Renews", iso: row.next_charge_date || row.current_period_end };
  if (ds === "CANCELLED") return { label: "Ended", iso: row.current_period_end };
  if (ds === "PAST_DUE" || ds === "SUSPENDED" || ds === "INCOMPLETE") return { label: "Period ended", iso: row.current_period_end };
  return { label: "", iso: null };
}

function remaining(row, now) {
  const ds = displayStatus(row);
  let startIso;
  let endIso;
  if (ds === "GRACE") {
    endIso = row.grace_period_ends_at;
    startIso = row.current_period_end || endIso;
  } else if (ds === "TRIAL" || ds === "TRIALING" || ds === "ACTIVE") {
    endIso = row.next_charge_date || row.current_period_end;
    startIso = row.current_period_start || endIso;
  } else {
    return null;
  }
  if (!endIso) return null;
  const daysLeft = calendarDaysUntil(endIso, now);
  const totalDays = Math.max(1, Math.abs((calendarDaysUntil(endIso, now) ?? 0) - (calendarDaysUntil(startIso, now) ?? 0)) || 30);
  const pct = Math.min(100, Math.max(0, ((daysLeft ?? 0) / totalDays) * 100));
  const tone = ds === "GRACE" || (daysLeft ?? 0) < 7 ? "var(--color-warning)" : "var(--color-success)";
  return { pct, tone: (daysLeft ?? 0) < 0 ? "var(--color-error)" : tone };
}

// ── Small presentational pieces ───────────────────────────────────────────
function SegmentCard({ segment, count, active, onClick }) {
  const Icon = segment.icon;
  const alert = segment.tone === "error" && count > 0;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`rounded-xl border bg-surface p-4 text-left shadow-sm transition hover:border-primary/50 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${
        active ? "border-primary ring-1 ring-primary" : "border-border"
      }`}
    >
      <span className="flex items-center justify-between gap-2 text-xs font-medium text-foreground-muted">
        {segment.label}
        <Icon size={16} className={alert ? "text-error" : active ? "text-primary" : ""} aria-hidden="true" />
      </span>
      <span className={`mt-2 block text-2xl font-bold tabular-nums ${alert ? "text-error" : "text-foreground"}`}>{count}</span>
    </button>
  );
}

function SortHeader({ label, sortKey, sort, onSort, className = "" }) {
  const active = sort.key === sortKey;
  const Icon = !active ? ArrowUpDown : sort.dir === "asc" ? ArrowUp : ArrowDown;
  return (
    <th className={`px-4 py-3 font-medium ${className}`} aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => onSort(sortKey)} className="inline-flex items-center gap-1 hover:text-foreground">
        {label}
        <Icon size={12} className={active ? "text-primary" : "opacity-50"} aria-hidden="true" />
      </button>
    </th>
  );
}

function FilterSelect({ label, value, onChange, children }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-foreground-muted">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="min-w-[150px] rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground"
      >
        {children}
      </select>
    </label>
  );
}

function SkeletonRows() {
  return Array.from({ length: 6 }, (_, i) => (
    <tr key={i} className="border-t border-border-light">
      {Array.from({ length: 7 }, (__, j) => (
        <td key={j} className="px-4 py-4">
          <div className="h-4 animate-pulse rounded bg-surface-muted" style={{ width: `${50 + ((i + j) % 4) * 12}%` }} />
        </td>
      ))}
    </tr>
  ));
}

// URL-backed filters, so a filtered view can be bookmarked or shared.
// Module level (not inside the component): visibleRows' useMemo calls it during
// render, so a `const` declared later in the component body was still in its
// temporal dead zone ("Cannot access 'P' before initialization" in production).
function rowMatchesSearch(r, query) {
  return matchesSearch(query, [r.organization_name, r.organization_code, r.organization_email, r.plan_name, r.plan_code, r.jurisdiction]);
}

const FILTER_KEYS = ["test", "segment", "search", "status", "plan", "jurisdiction", "workspace", "classification", "charge", "dunning", "currency", "limit", "renewal", "signup_path"];

export default function SubscriptionsBillingPage() {
  const { addToast } = useToast() || {};
  const [searchParams, setSearchParams] = useSearchParams();
  const [policyOpen, setPolicyOpen] = useState(false);
  const [termsOpen, setTermsOpen] = useState(false);
  const [emailSettingsOpen, setEmailSettingsOpen] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [entityOpen, setEntityOpen] = useState(false);
  const [limitsOpen, setLimitsOpen] = useState(false);
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);
  const [emailsDrawer, setEmailsDrawer] = useState(null);
  const [orgDrawerId, setOrgDrawerId] = useState(null);
  const [taxOpen, setTaxOpen] = useState(false);
  const [showMore, setShowMore] = useState(false);
  const [sort, setSort] = useState({ key: "attention", dir: "asc" });
  const [now, setNow] = useState(() => Date.now());
  const [syncTarget, setSyncTarget] = useState(null);
  const [syncingId, setSyncingId] = useState(null);

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60000);
    return () => window.clearInterval(id);
  }, []);

  const f = Object.fromEntries(FILTER_KEYS.map((k) => [k, searchParams.get(k) || ""]));
  const segment = f.segment || "all";
  const includeTest = f.test === "1";

  const setFilter = (key, value) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (value && !(key === "segment" && value === "all")) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });
  };
  const clearFilters = () => setSearchParams(new URLSearchParams(), { replace: true });

  // One request for everything; every filter below is applied in the
  // browser, so changing a filter is instant and the KPI counts always
  // describe the whole fleet.
  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await listAllSubscriptions({ include_test: includeTest || undefined });
      let over = {};
      try { over = (await getOverLimitOrganizations()).organizations || {}; } catch { /* the page works without the limits overlay */ }
      setRows((res.subscriptions || []).map((r) => ({ ...r, plan_limits_over: over[r.organization_id] || [] })));
      setLastUpdated(new Date());
    } catch (err) {
      const message = err?.message || "Subscriptions could not be loaded.";
      setError(message);
      addToast?.(message, "error");
    } finally {
      setLoading(false);
    }
  }, [includeTest]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]); // eslint-disable-line react-hooks/set-state-in-effect

  const runSync = async () => {
    if (!syncTarget) return;
    const orgId = syncTarget.organization_id;
    setSyncingId(orgId);
    try {
      const updated = await syncOrganizationFromStripe(orgId);
      setRows((prev) => prev.map((r) => (r.organization_id === orgId ? { ...r, ...updated } : r)));
      addToast?.("Subscription re-synced from Stripe.", "success");
      setSyncTarget(null);
    } catch (err) {
      addToast?.(err?.message || "Stripe re-sync failed.", "error");
    } finally {
      setSyncingId(null);
    }
  };

  const options = useMemo(() => {
    const uniq = (fn) => [...new Set(rows.map(fn).filter(Boolean))].sort();
    return {
      plans: uniq((r) => r.plan_name || r.plan_code),
      jurisdictions: uniq((r) => r.jurisdiction),
      currencies: uniq((r) => r.billing_currency),
      classifications: uniq((r) => r.billing_classification),
    };
  }, [rows]);

  const segmentCounts = useMemo(
    () => Object.fromEntries(SEGMENTS.map((s) => [s.key, rows.filter(s.test).length])),
    [rows],
  );

  const visibleRows = useMemo(() => {
    const seg = SEGMENTS.find((s) => s.key === segment) || SEGMENTS[0];
    const query = f.search.trim();
    const filtered = rows.filter((r) => {
      if (!seg.test(r)) return false;
      if (!rowMatchesSearch(r, query)) return false;
      if (f.status && displayStatus(r) !== f.status) return false;
      if (f.plan && (r.plan_name || r.plan_code) !== f.plan) return false;
      if (f.jurisdiction && r.jurisdiction !== f.jurisdiction) return false;
      if (f.workspace && r.workspace_type !== f.workspace) return false;
      if (f.classification && r.billing_classification !== f.classification) return false;
      if (f.charge && String(Boolean(r.charge_enabled)) !== f.charge) return false;
      if (f.dunning === "NONE" && r.dunning_stage) return false;
      if (f.dunning && f.dunning !== "NONE" && r.dunning_stage !== f.dunning) return false;
      if (f.currency && r.billing_currency !== f.currency) return false;
      if (f.limit === "OVER" && !isOverCountryLimit(r)) return false;
      if (f.renewal === "OVERDUE" && !r.renewal_overdue) return false;
      if (f.signup_path && r.signup_path !== f.signup_path) return false;
      return true;
    });

    const dir = sort.dir === "asc" ? 1 : -1;
    const time = (iso) => {
      if (!iso) return Number.MAX_SAFE_INTEGER;
      const t = Date.parse(iso);
      return Number.isNaN(t) ? Number.MAX_SAFE_INTEGER : t;
    };
    const value = {
      organization: (r) => (r.organization_name || "").toLowerCase(),
      plan: (r) => (r.effective_plan_name || r.plan_name || r.plan_code || "~").toLowerCase(),
      status: (r) => STATUS_META[displayStatus(r)]?.rank ?? 99,
      date: (r) => time(keyDate(r).iso),
      jurisdiction: (r) => (r.jurisdiction || "~").toLowerCase(),
      invoices: (r) => r.invoice_count || 0,
      attention: (r) => `${needsAttention(r) ? 0 : 1}-${STATUS_META[displayStatus(r)]?.rank ?? 99}-${(r.organization_name || "").toLowerCase()}`,
    }[sort.key];
    return [...filtered].sort((a, b) => {
      const va = value(a);
      const vb = value(b);
      if (va < vb) return -1 * dir;
      if (va > vb) return 1 * dir;
      return 0;
    });
  }, [rows, segment, f.search, f.status, f.plan, f.jurisdiction, f.workspace, f.classification, f.charge, f.dunning, f.currency, f.limit, f.renewal, f.signup_path, sort, now]); // eslint-disable-line react-hooks/exhaustive-deps

  const onSort = (key) => setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));

  const advancedCount = ["workspace", "classification", "charge", "dunning", "currency", "limit", "renewal", "signup_path"].filter((k) => f[k]).length;
  const activeFilterCount = FILTER_KEYS.filter((k) => f[k] && !(k === "segment" && f[k] === "all")).length;

  const exportCsv = () => {
    if (!visibleRows.length) {
      addToast?.("Nothing to export — no organizations match these filters.", "info");
      return;
    }
    exportToCsv(
      [
        { key: "organization_name", label: "Organization" },
        { key: "organization_code", label: "Org code" },
        { key: "organization_email", label: "Email" },
        { key: "jurisdiction", label: "Country" },
        { key: "signup_path", label: "Signup path", accessor: (r) => r.signup_path || "" },
        { key: "status", label: "Status", accessor: (r) => statusLabel(r) },
        { key: "segment", label: "Segment", accessor: (r) => r.segment_label || "" },
        { key: "effective_plan", label: "Effective plan", accessor: (r) => r.effective_plan_name || r.plan_name || r.plan_code || "" },
        { key: "scheduled_plan", label: "Scheduled plan", accessor: (r) => r.scheduled_plan_name || r.scheduled_plan_code || "" },
        { key: "renewal_overdue", label: "Renewal overdue", accessor: (r) => (r.renewal_overdue ? "Yes" : "No") },
        { key: "countries", label: "Countries used / limit", accessor: (r) => `${r.countries_used ?? 0} / ${r.countries_limit ?? "unlimited"}` },
        { key: "billing_currency", label: "Currency" },
        { key: "route", label: "Billing route", accessor: (r) => ROUTE_LABEL[r.billing_authority] || r.billing_route || "" },
        { key: "classification", label: "Classification", accessor: (r) => CLASSIFICATION_LABEL[r.billing_classification] || r.billing_classification || "" },
        { key: "charge", label: "Charge enabled", accessor: (r) => (r.charge_enabled ? "Yes" : "No") },
        { key: "workspace_type", label: "Workspace" },
        { key: "current_period_start", label: "Period start", accessor: (r) => formatBillingDate(r.current_period_start) },
        { key: "current_period_end", label: "Period end", accessor: (r) => formatBillingDate(r.current_period_end) },
        { key: "grace", label: "Grace ends", accessor: (r) => formatBillingDate(r.grace_period_ends_at) },
        { key: "dunning", label: "Dunning", accessor: (r) => DUNNING_LABEL[r.dunning_stage] || "" },
        { key: "invoice_count", label: "Invoices" },
        { key: "paid_invoice_count", label: "Paid invoices" },
      ],
      visibleRows,
      `subscriptions-${new Date().toISOString().slice(0, 10)}.csv`,
    );
  };

  return (
    <div className="space-y-5">
      {/* Header */}
      <header className="flex flex-col justify-between gap-4 lg:flex-row lg:items-start">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-foreground">
            <CreditCard size={22} className="text-primary" /> Subscriptions &amp; Billing
          </h1>
          <p className="mt-1 text-sm text-foreground-muted">
            Every organization&apos;s plan, trial and billing status in one place. Click a card to filter.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {lastUpdated && !loading && (
            <span className="text-xs text-foreground-muted" aria-live="polite">
              Updated {lastUpdated.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </span>
          )}
          <Link to="/super-admin/order-forms" className="inline-flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-sm font-medium text-foreground-secondary hover:bg-surface-muted">
            <FileText size={15} /> Order forms
          </Link>
          <ToolbarMenu label="Billing settings" icon={Settings} items={[
            { key: "entity", label: "Issuing entities", icon: Building2, onClick: () => setEntityOpen(true) },
            { key: "dunning", label: "Dunning policy", icon: Settings, onClick: () => setPolicyOpen(true) },
            { key: "tax", label: "Tax rules", icon: Settings, onClick: () => setTaxOpen(true) },
            { key: "terms", label: "Payment terms", icon: Settings, onClick: () => setTermsOpen(true) },
            { key: "limits", label: "Plan limits", icon: Settings, onClick: () => setLimitsOpen(true) },
            { key: "emails", label: "Billing emails", icon: Mail, onClick: () => setEmailSettingsOpen(true) },
          ]} />
          <ToolbarMenu label="Tools" icon={Mail} items={[
            { key: "log", label: "Email log", icon: Mail, onClick: () => setEmailsDrawer({ org: null }) },
            { key: "diag", label: "Diagnostics", icon: Settings, onClick: () => setDiagnosticsOpen(true) },
          ]} />
          <button type="button" onClick={exportCsv} disabled={loading} className="inline-flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-sm font-medium text-foreground-secondary hover:bg-surface-muted disabled:opacity-50">
            <Download size={15} /> Export CSV
          </button>
          <IncludeTestToggle checked={includeTest} onChange={(v) => setFilter("test", v ? "1" : "")} />
          <button type="button" onClick={load} disabled={loading} className="inline-flex items-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60">
            <RefreshCcw size={15} className={loading ? "animate-spin" : ""} /> {loading ? "Loading…" : "Refresh"}
          </button>
        </div>
      </header>

      {error && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-error/30 bg-error/5 p-4 text-sm">
          <span className="inline-flex items-center gap-2 text-error"><AlertTriangle size={16} /> {error}</span>
          <button type="button" onClick={load} disabled={loading} className="rounded-lg border border-error/30 px-3 py-1.5 font-medium text-error hover:bg-error/10 disabled:opacity-50">
            Try again
          </button>
        </div>
      )}

      {/* KPI / segment cards */}
      <section aria-label="Subscription overview" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-9">
        {loading && !rows.length
          ? SEGMENTS.map((s) => <div key={s.key} className="h-[88px] animate-pulse rounded-xl border border-border bg-surface-muted" />)
          : SEGMENTS.map((s) => (
            <SegmentCard
              key={s.key}
              segment={s}
              count={segmentCounts[s.key] || 0}
              active={segment === s.key}
              onClick={() => setFilter("segment", segment === s.key ? "all" : s.key)}
            />
          ))}
      </section>

      {/* Filters */}
      <section aria-label="Filters" className="rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-xs font-medium text-foreground-muted">
            Search
            <span className="relative">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" aria-hidden="true" />
              <input
                type="search"
                value={f.search}
                onChange={(e) => setFilter("search", e.target.value)}
                placeholder="Organization, plan or country"
                className="w-full rounded-lg border border-border bg-surface py-2 pl-9 pr-3 text-sm text-foreground"
              />
            </span>
          </label>
          <FilterSelect label="Status" value={f.status} onChange={(v) => setFilter("status", v)}>
            <option value="">Any status</option>
            {Object.entries(STATUS_META).map(([key, m]) => <option key={key} value={key}>{m.label}</option>)}
          </FilterSelect>
          <FilterSelect label="Plan" value={f.plan} onChange={(v) => setFilter("plan", v)}>
            <option value="">Any plan</option>
            {options.plans.map((p) => <option key={p} value={p}>{p}</option>)}
          </FilterSelect>
          <FilterSelect label="Country" value={f.jurisdiction} onChange={(v) => setFilter("jurisdiction", v)}>
            <option value="">Any country</option>
            {options.jurisdictions.map((j) => <option key={j} value={j}>{j}</option>)}
          </FilterSelect>
          <button
            type="button"
            onClick={() => setShowMore((v) => !v)}
            aria-expanded={showMore}
            className="inline-flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm font-medium text-foreground-secondary hover:bg-surface-muted"
          >
            <SlidersHorizontal size={15} /> More filters
            {advancedCount > 0 && <span className="rounded-full bg-primary px-1.5 text-xs text-white">{advancedCount}</span>}
            <ChevronDown size={14} className={`transition ${showMore ? "rotate-180" : ""}`} />
          </button>
          {activeFilterCount > 0 && (
            <button type="button" onClick={clearFilters} className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium text-primary hover:bg-primary/10">
              <X size={14} /> Clear all ({activeFilterCount})
            </button>
          )}
        </div>
        {(showMore || advancedCount > 0) && (
          <div className="mt-3 flex flex-wrap items-end gap-3 border-t border-border-light pt-3">
            <FilterSelect label="Workspace" value={f.workspace} onChange={(v) => setFilter("workspace", v)}>
              <option value="">Any workspace</option>
              <option value="PRODUCTION">Production</option>
              <option value="EVALUATION">Evaluation (trial)</option>
            </FilterSelect>
            <FilterSelect label="Classification" value={f.classification} onChange={(v) => setFilter("classification", v)}>
              <option value="">Any classification</option>
              {options.classifications.map((c) => <option key={c} value={c}>{CLASSIFICATION_LABEL[c] || c}</option>)}
            </FilterSelect>
            <FilterSelect label="Charging" value={f.charge} onChange={(v) => setFilter("charge", v)}>
              <option value="">Any</option>
              <option value="true">Charging enabled</option>
              <option value="false">Not charged</option>
            </FilterSelect>
            <FilterSelect label="Dunning" value={f.dunning} onChange={(v) => setFilter("dunning", v)}>
              <option value="">Any</option>
              <option value="NONE">Not in dunning</option>
              {Object.entries(DUNNING_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </FilterSelect>
            <FilterSelect label="Currency" value={f.currency} onChange={(v) => setFilter("currency", v)}>
              <option value="">Any currency</option>
              {options.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
            </FilterSelect>
            <FilterSelect label="Country limit" value={f.limit} onChange={(v) => setFilter("limit", v)}>
              <option value="">Any</option>
              <option value="OVER">Over plan limit</option>
            </FilterSelect>
            <FilterSelect label="Renewal" value={f.renewal} onChange={(v) => setFilter("renewal", v)}>
              <option value="">Any renewal</option>
              <option value="OVERDUE">Renewal overdue</option>
            </FilterSelect>
            <FilterSelect label="Signup path" value={f.signup_path} onChange={(v) => setFilter("signup_path", v)}>
              <option value="">Any signup path</option>
              <option value="trial">Trial</option>
              <option value="paid_immediately">Paid at sign-up</option>
              <option value="enterprise_order_form">Order form</option>
            </FilterSelect>
          </div>
        )}
      </section>

      {/* Table */}
      <section className="overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <p className="text-sm text-foreground-secondary">
            {loading && !rows.length
              ? "Loading organizations…"
              : <>Showing <strong className="text-foreground">{visibleRows.length}</strong> of {rows.length} organizations</>}
          </p>
          <p className="text-xs text-foreground-muted">Organizations needing attention are listed first.</p>
        </div>
        <div className="max-h-[70vh] overflow-auto">
          <table className="w-full min-w-[1080px] text-left text-sm">
            <thead className="sticky top-0 z-10 bg-surface-muted text-xs text-foreground-muted">
              <tr>
                <SortHeader label="Organization" sortKey="organization" sort={sort} onSort={onSort} />
                <SortHeader label="Status" sortKey="status" sort={sort} onSort={onSort} />
                <SortHeader label="Plan" sortKey="plan" sort={sort} onSort={onSort} />
                <SortHeader label="Key date" sortKey="date" sort={sort} onSort={onSort} />
                <SortHeader label="Country · billing" sortKey="jurisdiction" sort={sort} onSort={onSort} />
                <SortHeader label="Invoices" sortKey="invoices" sort={sort} onSort={onSort} className="text-right" />
                <th className="px-4 py-3 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading && !rows.length ? <SkeletonRows /> : visibleRows.map((row) => {
                const ds = displayStatus(row);
                const meta = STATUS_META[ds];
                const date = keyDate(row);
                const bar = remaining(row, now);
                const over = isOverCountryLimit(row);
                const rel = relativeBillingDays(date.iso, now);
                return (
                  <tr key={row.organization_id} className="border-t border-border-light align-top hover:bg-surface-muted/40">
                    <td className="px-4 py-3">
                      <button type="button" onClick={() => setOrgDrawerId(row.organization_id)} title={`Open ${row.organization_name}`}
                        className="block max-w-[260px] truncate text-left font-medium text-foreground hover:text-primary hover:underline">
                        {row.organization_name}
                      </button>
                      {row.is_test_org && <TestBadge show />}
                      <span className="mt-0.5 block text-xs text-foreground-muted">
                        {[row.organization_code, row.jurisdiction].filter(Boolean).join(" · ") || "—"}
                        {row.workspace_type === "EVALUATION" && <span className="ml-1 text-amber-600">· Evaluation</span>}
                      </span>
                      {row.duplicate_name_count > 0 && (
                        <span className="mt-1 inline-flex rounded-full bg-warning/10 px-2 py-0.5 text-[11px] font-medium text-warning" title={`${row.organization_email || "No email"} · created ${formatBillingDate(row.organization_created_at)}`}>
                          Same name ×{row.duplicate_name_count}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span title={meta.hint}><StatusPill status={statusPill(row)} label={statusLabel(row)} /></span>
                      {row.dunning_stage && ds !== "CANCELLED" && (
                        <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <StatusPill status={DUNNING_PILL[row.dunning_stage] || "pending"} label={DUNNING_LABEL[row.dunning_stage] || row.dunning_stage} />
                          {row.dunning_in_flight_run_guard && (
                            <span className="inline-flex items-center gap-1 text-xs text-success" title="A payroll run is in flight — dunning is paused until it finishes.">
                              <ShieldCheck size={12} /> Run protected
                            </span>
                          )}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {["in_trial", "trial_ended"].includes(row.segment) ? (
                        // B6: same wording as Revenue & Collections (built by the server, billing/status_definitions.py)
                        <span className="font-medium text-foreground">{row.plan_wording}</span>
                      ) : row.plan_name || row.plan_code ? (
                        <span className="font-medium text-foreground">{row.plan_name || row.plan_code}</span>
                      ) : row.billing_authority === "ENTERPRISE_ORDER_FORM" ? (
                        <span className="font-medium text-foreground">Enterprise (negotiated)</span>
                      ) : (
                        <span className="text-foreground-disabled">No plan</span>
                      )}
                      {row.status !== "NONE" && (
                        <span className={`mt-0.5 block text-xs ${over ? "font-semibold text-error" : "text-foreground-muted"}`}>
                          {row.countries_used ?? 0} of {row.countries_limit ?? "unlimited"} {row.countries_limit === 1 ? "country" : "countries"}
                          {over && " · over limit"}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {date.iso ? (
                        <div className="min-w-[150px]">
                          <span className="block text-foreground">
                            <span className="text-foreground-muted">{date.label} </span>{formatBillingDate(date.iso)}
                          </span>
                          {rel && <span className="block text-xs text-foreground-muted">{rel}</span>}
                          {bar && (
                            <span className="mt-1.5 block h-1.5 w-full overflow-hidden rounded-full bg-surface-muted">
                              <span className="block h-full rounded-full" style={{ width: `${bar.pct}%`, backgroundColor: bar.tone }} />
                            </span>
                          )}
                        </div>
                      ) : <span className="text-foreground-disabled">—</span>}
                    </td>
                    <td className="px-4 py-3">
                      <span className="block text-foreground">{row.jurisdiction || "—"}</span>
                      <span className="block text-xs text-foreground-muted">
                        {row.billing_currency || "—"}
                        {row.billing_authority && ` · ${ROUTE_LABEL[row.billing_authority] || row.billing_authority}`}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-foreground-secondary">
                      <div>{row.invoice_count ?? 0}</div>
                      {(row.invoice_count ?? 0) === 0 && row.segment === "contract" && <div className="text-[11px] text-foreground-muted">billed manually · per contract</div>}
                      {(row.invoice_count ?? 0) === 0 && !["contract", "free_plan", "no_subscription"].includes(row.segment) && <div className="text-[11px] text-foreground-muted">Not billed yet</div>}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex justify-end gap-2">
                        {row.billing_route === "stripe" && row.renewal_overdue && (
                          <button
                            type="button"
                            onClick={() => setSyncTarget(row)}
                            disabled={syncingId === row.organization_id}
                            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-foreground-secondary hover:bg-surface-muted disabled:opacity-50"
                          >
                            <RotateCcw size={13} className={syncingId === row.organization_id ? "animate-spin" : ""} /> Re-sync
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setEmailsDrawer({ org: row })}
                          className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-primary hover:bg-surface-muted"
                        >
                          <Mail size={13} /> Invoices &amp; emails
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!loading && rows.length > 0 && visibleRows.length === 0 && (
            <div className="flex flex-col items-center gap-2 px-4 py-14 text-center">
              <Search size={26} className="text-border-strong" />
              <p className="text-sm text-foreground-secondary">No organizations match these filters.</p>
              <button type="button" onClick={clearFilters} className="text-sm font-medium text-primary hover:underline">Clear filters</button>
            </div>
          )}
          {!loading && !error && rows.length === 0 && (
            <div className="flex flex-col items-center gap-2 px-4 py-14 text-center">
              <CreditCard size={26} className="text-border-strong" />
              <p className="text-sm text-foreground-secondary">No organizations yet.</p>
            </div>
          )}
        </div>
      </section>

      {entityOpen && (
        <IssuingEntityDialog
          onClose={() => setEntityOpen(false)}
          onSaved={() => addToast?.("Issuing entity saved.", "success")}
        />
      )}
      {emailSettingsOpen && <BillingEmailSettingsDialog onClose={() => setEmailSettingsOpen(false)} />}
      {diagnosticsOpen && <QaDiagnosticsDialog onClose={() => setDiagnosticsOpen(false)} />}
      {limitsOpen && <PlanLimitsDialog onClose={() => setLimitsOpen(false)} onChanged={load} addToast={addToast} />}
      {termsOpen && (
        <PaymentTermsDialog
          onClose={() => setTermsOpen(false)}
          onSaved={() => addToast?.("Payment terms saved.", "success")}
        />
      )}
      {policyOpen && (
        <DunningPolicyDialog
          onClose={() => setPolicyOpen(false)}
          onSaved={() => addToast?.("Dunning policy saved.", "success")}
        />
      )}
      {orgDrawerId !== null && (() => {
        const orgRow = rows.find((r) => r.organization_id === orgDrawerId);
        return (
          <OrganizationDetailDrawer organizationId={orgDrawerId} onClose={() => setOrgDrawerId(null)}
            overview={orgRow ? <SubscriptionOverview row={orgRow} addToast={addToast} onChanged={load} /> : null} />
        );
      })()}
      {taxOpen && <TaxRulesDialog onClose={() => setTaxOpen(false)} onSaved={() => addToast?.("Tax rules saved.", "success")} />}
      {emailsDrawer && <BillingEmailsDrawer organization={emailsDrawer.org} onClose={() => setEmailsDrawer(null)} />}
      {/* Modal has no `open` prop: it is shown only while rendered. */}
      {syncTarget && (
      <Modal onClose={() => !syncingId && setSyncTarget(null)} title="Re-sync from Stripe" maxWidth="max-w-md">
        <div className="space-y-4">
          <p className="text-sm text-foreground-secondary">Re-fetch the Stripe subscription for <span className="font-medium text-foreground">{syncTarget?.organization_name}</span> and update local billing state?</p>
          <p className="text-xs text-foreground-muted">This does not create charges or change Stripe. It refreshes local subscription state from Stripe.</p>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setSyncTarget(null)} disabled={Boolean(syncingId)} className="rounded-lg border border-border px-3 py-2 text-sm font-medium text-foreground-secondary hover:bg-surface-muted disabled:opacity-50">Cancel</button>
            <button type="button" onClick={runSync} disabled={Boolean(syncingId)} className="rounded-lg bg-primary px-3 py-2 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-50">{syncingId ? "Syncing..." : "Re-sync from Stripe"}</button>
          </div>
        </div>
      </Modal>
      )}
    </div>
  );
}
