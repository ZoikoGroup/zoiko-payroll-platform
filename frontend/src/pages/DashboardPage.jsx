import React, { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Building2, Users, ShieldCheck, CreditCard, RefreshCcw, LayoutGrid, Info, AlertTriangle, CheckCircle2, ChevronRight,
} from "lucide-react";
import {
  ResponsiveContainer, AreaChart, Area, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend,
} from "recharts";

import { apiFetch, clearSession } from "../api/client";
import StatusPill from "../components/StatusPill";
import DateRangeFilter from "../components/DateRangeFilter";
import { resolveDateRange } from "../utils/dateRangePresets";
import { parseUtc } from "../utils/time";
import {
  getDashboardCharts, getDashboardStats, isSuppressed, numericOrNull,
  SUPPRESSED, SUPPRESSED_EXPLANATION, aggregateRefusalMessage,
} from "../service/superAdminService";
import { listAlerts } from "../service/commandCenterService";

// Muted chip for a k-suppressed value (ZP-PRIV B.2).
function SuppressedChip({ large = false }) {
  return (
    <span
      title={SUPPRESSED_EXPLANATION}
      aria-label={SUPPRESSED_EXPLANATION}
      className={`inline-flex cursor-help items-center rounded-full border border-border bg-surface-muted font-medium text-foreground-muted dark:bg-white/5 ${large ? "px-2.5 py-1 text-sm" : "px-2 py-0.5 text-[11px]"}`}
    >
      {SUPPRESSED}
    </span>
  );
}

// Note under a chart when some of its points are hidden — the chart itself
// draws those points as gaps, never as zero.
function HiddenPointsNote({ count }) {
  if (!count) return null;
  return (
    <p className="mt-2 text-xs text-foreground-disabled" title={SUPPRESSED_EXPLANATION}>
      {count} point{count === 1 ? "" : "s"} hidden (fewer than 5 workers or 2 organizations) to protect individuals.
    </p>
  );
}

// All-time totals (the date filter applies to the charts only); each card
// opens the page that lists what it counts.
const CARDS = [
  { key: "total_organizations", label: "Organizations", icon: Building2, to: "/super-admin/organizations" },
  { key: "active_organizations", label: "Active Organizations", icon: Building2, to: "/super-admin/organizations" },
  { key: "total_users", label: "Users", icon: Users, to: "/super-admin/users" },
  { key: "super_admins", label: "Super Admins", icon: ShieldCheck, to: "/super-admin/users" },
  { key: "org_admins", label: "Org Admins", icon: Users, to: "/super-admin/users" },
  { key: "payroll_admins", label: "Payroll Admins", icon: Users, to: "/super-admin/users" },
  { key: "total_payroll_employees", label: "Payroll Employees", icon: CreditCard, to: "/super-admin/finance" },
  { key: "total_payroll_runs", label: "Payroll Runs", icon: RefreshCcw, to: "/super-admin/payroll-runs" },
];

// Axis labels: "12.5M" instead of a 8-digit number that the axis clips.
const COMPACT = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const compactTick = (value) => (typeof value === "number" ? COMPACT.format(value) : value);

const SEVERITY_STYLE = {
  high: "bg-error-light text-error",
  medium: "bg-warning-light text-warning",
  low: "bg-surface-muted text-foreground-muted",
};

// What needs a Super Admin's attention right now - the same feed as Alerts &
// Incidents (and the sidebar badge), each line linking to its source page.
function NeedsAttention({ alerts, failed }) {
  if (failed) {
    return (
      <p className="mb-6 rounded-xl border border-border bg-surface px-4 py-3 text-sm text-foreground-muted">
        Open issues could not be loaded. <Link to="/super-admin/alerts" className="font-medium text-primary">Open Alerts &amp; Incidents</Link>
      </p>
    );
  }
  if (alerts == null) return null;
  if (alerts.length === 0) {
    return (
      <div className="mb-6 flex items-center gap-3 rounded-xl border border-border bg-surface px-4 py-3 shadow-sm">
        <CheckCircle2 size={18} className="shrink-0 text-success" />
        <p className="text-sm text-foreground">No open issues across payroll runs, filings, security, platform or billing.</p>
      </div>
    );
  }
  const high = alerts.filter((a) => a.severity === "high").length;
  return (
    <div className="mb-6 overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-light px-4 py-3">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-foreground">
          <AlertTriangle size={16} className={high ? "text-error" : "text-warning"} />
          Needs attention
          <span className="text-xs font-normal text-foreground-muted">
            {alerts.length} open{high ? ` · ${high} high severity` : ""}
          </span>
        </h2>
        <Link to="/super-admin/alerts" className="text-sm font-medium text-primary-hover hover:text-primary-active">
          All alerts →
        </Link>
      </div>
      <ul>
        {alerts.slice(0, 5).map((alert, i) => (
          <li key={`${alert.category}-${i}`} className="border-t border-border-light first:border-t-0">
            <Link to={alert.link} className="flex items-center gap-3 px-4 py-2.5 hover:bg-surface-muted">
              <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold capitalize ${SEVERITY_STYLE[alert.severity] || SEVERITY_STYLE.low}`}>
                {alert.severity}
              </span>
              <span className="min-w-0 flex-1 break-words text-sm text-foreground">{alert.message}</span>
              <ChevronRight size={16} className="shrink-0 text-foreground-disabled" />
            </Link>
          </li>
        ))}
      </ul>
      {alerts.length > 5 && (
        <p className="border-t border-border-light px-4 py-2 text-xs text-foreground-muted">
          {alerts.length - 5} more on Alerts &amp; Incidents.
        </p>
      )}
    </div>
  );
}

const PIE_COLORS = [
  "var(--color-primary)",
  "var(--color-category-teal)",
  "var(--color-success)",
  "var(--color-info)",
  "var(--color-error)",
  "var(--color-warning)",
  "var(--color-brand-cyan)",
];

function CardSkeleton() {
  return (
    <div className="bg-surface rounded-xl shadow-sm p-5 animate-pulse">
      <div className="h-7 w-12 rounded bg-border" />
      <div className="mt-2 h-3 w-24 rounded bg-surface-muted" />
    </div>
  );
}

function ChartCard({ title, note, action, footer, children, height = 280 }) {
  return (
    <div className="bg-surface border border-border rounded-xl shadow-sm p-5">
      <div className="mb-4 flex items-start justify-between gap-2">
        <h3 className="text-sm font-semibold text-foreground">{title}</h3>
        <div className="flex items-center gap-2">
          {action}
          {note && (
            <span title={note} className="flex items-center gap-1 text-xs text-foreground-disabled">
              <Info size={13} />
            </span>
          )}
        </div>
      </div>
      <div style={{ height }}>{children}</div>
      {footer}
    </div>
  );
}

function EmptyChart({ message }) {
  return (
    <div className="flex h-full items-center justify-center text-sm text-foreground-disabled">
      {message}
    </div>
  );
}

function ChartTooltip({ active, payload, label, currency }) {
  if (!active || !payload?.length) return null;
  // A row may carry its own currency (Payroll by Jurisdiction).
  const unit = currency || payload[0]?.payload?.currency || "";
  return (
    <div className="rounded-lg border border-border bg-surface-muted px-3 py-2 text-xs shadow-lg">
      {label && <p className="mb-1 font-semibold text-foreground-muted">{label}</p>}
      {payload.map((p) => (
        <p key={p.dataKey || p.name} className="flex items-center gap-1.5" style={{ color: p.color || p.fill }}>
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: p.color || p.fill }} />
          {p.name}: {typeof p.value === "number" ? p.value.toLocaleString() : p.value}{unit && typeof p.value === "number" ? ` ${unit}` : ""}
        </p>
      ))}
    </div>
  );
}

const UNKNOWN_CURRENCY = "";
const currencyLabel = (c) => c || "Unknown currency";

export default function DashboardPage() {
  const [stats, setStats] = useState(null);
  const [charts, setCharts] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [dateRange, setDateRange] = useState({ preset: "thisYear", ...resolveDateRange("thisYear") });
  const [alerts, setAlerts] = useState(null);
  const [alertsFailed, setAlertsFailed] = useState(false);
  const [pickedCurrency, setPickedCurrency] = useState(null);
  const navigate = useNavigate();

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    setNotice("");
    // Open issues load on their own: a failure here never blanks the dashboard.
    listAlerts()
      .then((res) => { setAlerts(res?.alerts || []); setAlertsFailed(false); })
      .catch(() => setAlertsFailed(true));
    Promise.all([
      getDashboardStats(),
      getDashboardCharts({ start_date: dateRange.startDate || undefined, end_date: dateRange.endDate || undefined }),
    ])
      .then(([statsRes, chartsRes]) => {
        setStats(statsRes);
        setCharts(chartsRes);
      })
      .catch((err) => {
        // 401 means the session is invalid — clear it and go to login. A 403
        // is a missing permission (or a cancelled step-up), not a dead
        // session, so it is shown as an error instead of signing the user out.
        if (err.status === 401) {
          clearSession();
          navigate("/login", { replace: true });
          return;
        }
        const friendly = aggregateRefusalMessage(err);
        if (friendly) setNotice(friendly);
        else setError(err.message);
      })
      .finally(() => setLoading(false));
  }, [dateRange, navigate]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load();
  }, [load]);

  const orgCountryData = charts?.organizationsByCountry?.map((r) => ({ name: r.country, value: r.count })) || [];

  // Money is per currency (never added across currencies). The picker lists
  // every currency with payroll in the period; default = the largest gross.
  const grossVsNetRows = charts?.grossVsNetByCurrency || [];
  const currencies = [...new Set([
    ...grossVsNetRows.map((r) => r.currency ?? UNKNOWN_CURRENCY),
    ...(charts?.payrollTrend || []).map((p) => p.currency ?? UNKNOWN_CURRENCY),
  ])];
  const largestCurrency = [...grossVsNetRows]
    .sort((a, b) => (numericOrNull(b.gross) ?? -1) - (numericOrNull(a.gross) ?? -1))[0]?.currency ?? currencies[0] ?? null;
  const currency = currencies.includes(pickedCurrency) ? pickedCurrency : largestCurrency;
  const inCurrency = (row) => (row.currency ?? UNKNOWN_CURRENCY) === currency;

  // Hidden money/headcount points become null so Recharts leaves a gap.
  const trendPoints = (charts?.payrollTrend || []).filter(inCurrency);
  const payrollTrend = trendPoints.map((p) => ({ ...p, gross: numericOrNull(p.gross), net: numericOrNull(p.net) }));
  const trendHidden = trendPoints.filter((p) => isSuppressed(p.gross) || isSuppressed(p.net)).length;
  const payrollByJurisdiction = (charts?.payrollByJurisdiction || []).map((p) => ({
    ...p,
    label: p.currency ? `${p.country} · ${p.currency}` : p.country,
    grossPay: numericOrNull(p.grossPay),
  }));
  const jurisdictionHidden = (charts?.payrollByJurisdiction || []).filter((p) => isSuppressed(p.grossPay)).length;
  const employeesByCountry = (charts?.employeesByCountry || []).map((p) => ({ ...p, employees: numericOrNull(p.employees) }));
  const employeesHidden = (charts?.employeesByCountry || []).filter((p) => isSuppressed(p.employees)).length;
  const grossVsNet = grossVsNetRows.find(inCurrency) || null;
  const grossVsNetHidden = isSuppressed(grossVsNet?.gross) || isSuppressed(grossVsNet?.net);

  const currencyPicker = currencies.length > 1 ? (
    <select
      value={currency ?? ""}
      onChange={(e) => setPickedCurrency(e.target.value)}
      aria-label="Currency for the payroll charts"
      className="rounded-lg border border-border bg-surface px-2 py-1 text-xs text-foreground"
    >
      {currencies.map((c) => <option key={c || "unknown"} value={c}>{currencyLabel(c)}</option>)}
    </select>
  ) : currency != null ? (
    <span className="rounded-full bg-surface-muted px-2 py-0.5 text-xs font-medium text-foreground-muted">{currencyLabel(currency)}</span>
  ) : null;
  const complianceByStatus = charts ? Object.entries(charts.complianceOverview?.byStatus || {}).map(([name, value]) => ({ name, value })) : [];

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-foreground">Dashboard</h1>
          <p className="text-sm text-foreground-muted mt-0.5">Monitor and manage your Zoiko Payroll platform.</p>
        </div>
        <div className="flex items-center gap-2">
          <DateRangeFilter value={dateRange} onChange={setDateRange} />
          <button
            onClick={load}
            disabled={loading}
            title="Refresh stats"
            className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm text-foreground-secondary hover:bg-slate-100 dark:hover:bg-white/5 disabled:opacity-50"
          >
            <RefreshCcw size={15} className={loading ? "animate-spin" : ""} />
            Refresh
          </button>
        </div>
      </div>

      {notice && (
        <p className="mb-4 rounded-lg border border-warning/30 bg-warning-light px-4 py-3 text-sm text-warning">
          {notice}
        </p>
      )}

      {error && (
        <p className="mb-4 rounded-lg border border-error/30 bg-error-light px-4 py-3 text-sm text-error">
          {error}
        </p>
      )}

      <NeedsAttention alerts={alerts} failed={alertsFailed} />

      <p className="mb-2 text-xs text-foreground-muted">All-time totals · the date range applies to the charts below.</p>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {stats == null && loading
          ? CARDS.map(({ key }) => <CardSkeleton key={key} />)
          : stats &&
            CARDS.map(({ key, label, icon: Icon, to }) => (
              <Link
                key={key}
                to={to}
                className="block bg-surface border border-border rounded-xl shadow-sm p-5 transition hover:border-primary/40 hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-focus-ring"
              >
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-3xl font-bold text-foreground">
                      {isSuppressed(stats[key]) ? <SuppressedChip large /> : stats[key] ?? 0}
                    </div>
                    <div className="text-xs text-foreground-muted mt-1">{label}</div>
                  </div>
                  <Icon size={20} className="text-primary" />
                </div>
              </Link>
            ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 mt-8">
        <ChartCard
          title="Payroll Trend"
          note="Gross and net payroll per month in the selected currency only - amounts are never added across currencies. Months with fewer than 5 workers or 2 organizations are hidden."
          action={currencyPicker}
          footer={<HiddenPointsNote count={trendHidden} />}
        >
          {payrollTrend.length === 0 ? (
            <EmptyChart message="No payroll runs in this period." />
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={payrollTrend} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="gGross" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-primary)" stopOpacity={0.18} />
                    <stop offset="100%" stopColor="var(--color-primary)" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gNet" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="var(--color-category-teal)" stopOpacity={0.18} />
                    <stop offset="100%" stopColor="var(--color-category-teal)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
                <XAxis dataKey="month" tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} axisLine={{ stroke: "var(--color-border)" }} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} tickFormatter={compactTick} axisLine={false} tickLine={false} width={56} />
                <Tooltip content={<ChartTooltip currency={currency} />} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Area type="monotone" dataKey="gross" name="Gross" stroke="var(--color-primary)" fill="url(#gGross)" strokeWidth={2} />
                <Area type="monotone" dataKey="net" name="Net" stroke="var(--color-category-teal)" fill="url(#gNet)" strokeWidth={2} strokeDasharray="5 3" />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard
          title="Gross vs Net Pay"
          note="Total for the selected period in the selected currency only - amounts are never added across currencies."
          action={currencyPicker}
        >
          {charts && grossVsNet && grossVsNetHidden ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-sm text-foreground-disabled">
              <SuppressedChip large />
              <span>Hidden: too few workers or organizations in this period to show a total.</span>
            </div>
          ) : !grossVsNet || (!grossVsNet.gross && !grossVsNet.net) ? (
            <EmptyChart message="No payroll data in this period." />
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={[{ name: `Selected period · ${currencyLabel(currency)}`, gross: grossVsNet.gross, net: grossVsNet.net }]} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} axisLine={{ stroke: "var(--color-border)" }} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} tickFormatter={compactTick} axisLine={false} tickLine={false} width={56} />
                <Tooltip content={<ChartTooltip currency={currency} />} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="gross" name="Gross" fill="var(--color-primary)" radius={[6, 6, 0, 0]} maxBarSize={80} />
                <Bar dataKey="net" name="Net" fill="var(--color-category-teal)" radius={[6, 6, 0, 0]} maxBarSize={80} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard
          title="Payroll by Jurisdiction"
          note="Each bar is its own currency — figures are never combined across countries."
          footer={<HiddenPointsNote count={jurisdictionHidden} />}
        >
          {payrollByJurisdiction.length === 0 ? (
            <EmptyChart message="No payroll data yet." />
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={payrollByJurisdiction} layout="vertical" margin={{ top: 10, right: 20, left: 10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="var(--color-border)" />
                <XAxis type="number" tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} tickFormatter={compactTick} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="label" tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} axisLine={false} tickLine={false} width={90} />
                <Tooltip content={<ChartTooltip />} />
                <Bar dataKey="grossPay" name="Gross Pay" fill="var(--color-primary)" radius={[0, 6, 6, 0]} maxBarSize={22} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard title="Organization Distribution">
          {orgCountryData.length === 0 ? (
            <EmptyChart message="No organizations yet." />
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={orgCountryData} dataKey="value" nameKey="name" innerRadius={55} outerRadius={90} paddingAngle={2}>
                  {orgCountryData.map((entry, i) => <Cell key={entry.name} fill={PIE_COLORS[i % PIE_COLORS.length]} />)}
                </Pie>
                <Tooltip content={<ChartTooltip />} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
          )}
        </ChartCard>

        <ChartCard title="Compliance Overview" height={240}>
          {!charts ? (
            <EmptyChart message="Loading…" />
          ) : (
            <div className="flex h-full flex-col justify-between">
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg bg-warning-light px-3 py-2.5">
                  <div className="text-xl font-bold text-warning">{charts.complianceOverview.expiringSoon}</div>
                  <div className="text-xs text-warning/80">Expiring within 60 days</div>
                </div>
                <div className="rounded-lg bg-error-light px-3 py-2.5">
                  <div className="text-xl font-bold text-error">{charts.complianceOverview.pendingReview}</div>
                  <div className="text-xs text-error/80">Pending review</div>
                </div>
              </div>
              {complianceByStatus.length > 0 && (
                <ResponsiveContainer width="100%" height={120}>
                  <BarChart data={complianceByStatus} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                    <XAxis dataKey="name" tick={{ fontSize: 10, fill: "var(--color-foreground-muted)" }} axisLine={false} tickLine={false} interval={0} angle={-15} textAnchor="end" height={40} />
                    <YAxis hide />
                    <Tooltip content={<ChartTooltip />} />
                    <Bar dataKey="value" name="Policies" fill="var(--color-category-teal)" radius={[4, 4, 0, 0]} maxBarSize={32} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </div>
          )}
        </ChartCard>

        <ChartCard title="Employee Distribution by Jurisdiction" footer={<HiddenPointsNote count={employeesHidden} />}>
          {employeesByCountry.length === 0 ? (
            <EmptyChart message="No employees yet." />
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={employeesByCountry} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--color-border)" />
                <XAxis dataKey="country" tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} axisLine={{ stroke: "var(--color-border)" }} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: "var(--color-foreground-muted)" }} axisLine={false} tickLine={false} width={40} />
                <Tooltip content={<ChartTooltip />} />
                <Bar dataKey="employees" name="Employees" fill="var(--color-info)" radius={[6, 6, 0, 0]} maxBarSize={44} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </ChartCard>
      </div>

      <div className="flex items-center flex-wrap justify-between gap-3 mt-8 mb-3">
        <h2 className="text-lg font-semibold text-foreground">Recent Organizations</h2>
        <Link to="/super-admin/organizations" className="text-sm font-medium text-primary-hover hover:text-primary-active">
          View all →
        </Link>
      </div>
      <div className="bg-surface border border-border rounded-xl shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-background text-left text-xs text-foreground-muted">
              <tr>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Code</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Created</th>
              </tr>
            </thead>
            <tbody>
              {(stats?.recent_organizations || []).map((org) => (
                <tr key={org.id} className="border-t border-border-light">
                  <td className="px-4 py-3 font-medium text-foreground">{org.organization_name}</td>
                  <td className="px-4 py-3 font-mono text-xs text-foreground-muted">{org.organization_code}</td>
                  <td className="px-4 py-3">
                    <StatusPill status={org.is_active ? "active" : "inactive"} />
                  </td>
                  <td className="px-4 py-3 text-foreground-muted">
                    {parseUtc(org.created_at)?.toLocaleDateString() ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {stats && (stats.recent_organizations || []).length === 0 && (
          <div className="flex flex-col items-center justify-center gap-2 px-4 py-14 text-center">
            <LayoutGrid size={28} className="text-border-strong" />
            <p className="text-sm text-foreground-disabled">No organizations yet.</p>
          </div>
        )}
      </div>
    </div>
  );
}
