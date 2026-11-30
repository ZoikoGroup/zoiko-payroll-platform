import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowUpRight,
  CheckCircle2,
  CircleDollarSign,
  Clock3,
  Download,
  FileText,
  RefreshCcw,
  Send,
  ShieldCheck,
  TriangleAlert,
  Users,
  X,
} from "lucide-react";
import StatusPill from "../../components/StatusPill";
import { useToast } from "../../context/ToastContext";
import {
  getOrganizationInvoiceDownload,
  getRevenueCollections,
  resendOrganizationInvoice,
} from "../../service/commandCenterService";
import { exportToCsv } from "../../utils/exportTable";

const PERIODS = [
  ["this_month", "This month"],
  ["last_month", "Last month"],
  ["quarter", "This quarter"],
  ["custom", "Custom"],
];

const INVOICE_STATUS = {
  PAID: { pill: "active", label: "Paid" },
  OPEN: { pill: "pending", label: "Open" },
  PAST_DUE: { pill: "suspended", label: "Past due" },
  OVERDUE: { pill: "suspended", label: "Overdue" },
  FAILED: { pill: "rejected", label: "Payment failed" },
  REFUNDED: { pill: "inactive", label: "Refunded" },
  UNCOLLECTIBLE: { pill: "deactivated", label: "Uncollectible" },
  VOID: { pill: "deactivated", label: "Void" },
  DRAFT: { pill: "inactive", label: "Draft" },
};

const DUNNING_LABEL = {
  RETRY: "Retrying payment",
  RESTRICT_EXPANSION: "Expansion restricted",
  RESTRICT_NEW_RUN: "New runs restricted",
  READ_ONLY: "Read-only",
};

function money(amount, currency) {
  if (amount === null || amount === undefined || amount === "") return "—";
  const n = Number(amount);
  if (!Number.isFinite(n)) return "—";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD" }).format(n);
  } catch {
    return `${currency || ""} ${n.toFixed(2)}`.trim();
  }
}

function formatDate(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function dateInputValue(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

// One line per currency — amounts in different currencies are never added.
function Amounts({ rows, field, empty = "—", size = "text-2xl" }) {
  const nonEmpty = rows.filter((r) => r[field] != null);
  if (!nonEmpty.length) return <span className={`${size} font-bold text-foreground-muted`}>{empty}</span>;
  return (
    <span className="block space-y-0.5">
      {nonEmpty.map((r) => (
        <span key={r.currency} className={`block whitespace-nowrap font-bold tabular-nums text-foreground ${nonEmpty.length > 1 ? "text-lg" : size}`}>
          {money(r[field], r.currency)}
        </span>
      ))}
    </span>
  );
}

function Kpi({ title, icon: Icon, children, detail, tone }) {
  return (
    <div className="rounded-xl border border-border bg-surface p-4 shadow-sm">
      <span className="flex items-center justify-between gap-3 text-xs font-medium text-foreground-muted">
        {title}
        <Icon size={16} className={tone === "error" ? "text-error" : tone === "success" ? "text-success" : ""} aria-hidden="true" />
      </span>
      <span className="mt-2 block min-h-[32px]">{children}</span>
      {detail && <span className="mt-2 block text-xs text-foreground-muted">{detail}</span>}
    </div>
  );
}

function Panel({ title, subtitle, action, children }) {
  return (
    <section className="overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border px-4 py-3">
        <div>
          <h2 className="font-semibold text-foreground">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-foreground-muted">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function Empty({ colSpan, children }) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-4 py-10 text-center text-sm text-foreground-muted">{children}</td>
    </tr>
  );
}

function Skeleton({ className = "h-[120px]" }) {
  return <div className={`animate-pulse rounded-xl border border-border bg-surface-muted ${className}`} />;
}

function FilterSelect({ label, value, onChange, children }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-medium text-foreground-muted">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} className="min-w-[140px] rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground">
        {children}
      </select>
    </label>
  );
}

export default function RevenueCollectionsPage() {
  const { addToast } = useToast() || {};
  const [searchParams, setSearchParams] = useSearchParams();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);
  const [rowAction, setRowAction] = useState("");
  const [showAllCountries, setShowAllCountries] = useState(false);

  const period = searchParams.get("period") || "this_month";
  const jurisdiction = searchParams.get("jurisdiction") || "";
  const plan = searchParams.get("plan") || "";
  const currency = searchParams.get("currency") || "";
  const status = searchParams.get("status") || "";
  const startDate = searchParams.get("start_date") || "";
  const endDate = searchParams.get("end_date") || "";
  const customInvalid = period === "custom" && (!startDate || !endDate || startDate > endDate);

  const load = useCallback(async () => {
    if (customInvalid) return;
    setLoading(true);
    setError("");
    try {
      const result = await getRevenueCollections({
        period,
        jurisdiction: jurisdiction || undefined,
        plan: plan || undefined,
        currency: currency || undefined,
        status: status || undefined,
        start_date: period === "custom" ? startDate : undefined,
        end_date: period === "custom" ? endDate : undefined,
      });
      setData(result);
      setLastUpdated(new Date());
    } catch (err) {
      const message = err?.message || "Revenue data could not be loaded.";
      setError(message);
      addToast?.(message, "error");
    } finally {
      setLoading(false);
    }
  }, [currency, customInvalid, endDate, jurisdiction, period, plan, startDate, status]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load();
  }, [load]);

  const updateFilter = (key, value) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });
  };
  const updatePeriod = (value) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (value === "this_month") next.delete("period"); else next.set("period", value);
      if (value === "custom") {
        const today = new Date();
        if (!next.has("start_date")) next.set("start_date", dateInputValue(new Date(today.getFullYear(), today.getMonth(), 1)));
        if (!next.has("end_date")) next.set("end_date", dateInputValue(today));
      } else {
        next.delete("start_date");
        next.delete("end_date");
      }
      return next;
    }, { replace: true });
  };
  const filterCount = [jurisdiction, plan, currency, status].filter(Boolean).length;
  const clearFilters = () => setSearchParams((prev) => {
    const next = new URLSearchParams(prev);
    ["jurisdiction", "plan", "currency", "status"].forEach((k) => next.delete(k));
    return next;
  }, { replace: true });

  const options = data?.filter_options || {};
  const totals = data?.invoice_totals_by_currency || [];
  const mrr = data?.mrr_by_currency || [];
  const pastDue = useMemo(() => data?.past_due || [], [data]);
  const invoices = useMemo(() => data?.invoices || [], [data]);
  const planRows = data?.revenue_by_plan || [];
  const countryRows = useMemo(() => {
    const all = data?.revenue_by_jurisdiction || [];
    const sorted = [...all].sort((a, b) => Number(b.billed) - Number(a.billed) || b.organizations - a.organizations);
    return showAllCountries ? sorted : sorted.filter((r) => Number(r.billed) > 0);
  }, [data, showAllCountries]);
  const allCountryCount = (data?.revenue_by_jurisdiction || []).length;
  const negotiated = planRows.find((r) => r.negotiated)?.subscriptions || 0;
  const unpriced = Math.max(0, (data?.unpriced_active_subscriptions || 0) - negotiated);
  const outstandingTotal = totals.reduce((sum, r) => sum + Number(r.outstanding || 0), 0);

  const periodLabel = data?.period_start
    ? `${formatDate(data.period_start)} – ${formatDate(data.period_end)}`
    : "";

  const runAction = async (key, fn) => {
    setRowAction(key);
    try {
      await fn();
    } catch (err) {
      addToast?.(err?.message || "That action failed.", "error");
    } finally {
      setRowAction("");
    }
  };

  const openInvoice = (orgId, invoiceId) => runAction(`${invoiceId}:view`, async () => {
    const result = await getOrganizationInvoiceDownload(orgId, invoiceId);
    const url = result?.pdfUrl || result?.hostedUrl || result?.url || result?.download_url || result?.pdf_url;
    if (!url) throw new Error("No invoice document is available for this invoice.");
    window.open(url, "_blank", "noopener,noreferrer");
  });

  const resendInvoice = (orgId, invoiceId) => runAction(`${invoiceId}:send`, async () => {
    const result = await resendOrganizationInvoice(orgId, invoiceId, "invoice");
    const outcomes = result?.results || [];
    if (!outcomes.length) throw new Error("This organization has no billing contact to email.");
    const failed = outcomes.filter((o) => o.outcome !== "sent");
    if (failed.length) throw new Error(failed.map((o) => o.error || o.outcome).join("; "));
    addToast?.("Invoice email sent.", "success");
  });

  const exportCsv = () => {
    if (!invoices.length && !pastDue.length) {
      addToast?.("There are no invoices or past-due accounts to export for this period.", "info");
      return;
    }
    const rows = [
      ...invoices.map((i) => ({
        type: "Invoice",
        organization: i.organization_name,
        country: i.jurisdiction || "",
        status: INVOICE_STATUS[i.status]?.label || i.status,
        amount: money(i.total, i.currency),
        currency: i.currency,
        date: formatDate(i.issued_at),
        dunning: "",
      })),
      ...pastDue.map((p) => ({
        type: "Past-due account",
        organization: p.organization_name,
        country: p.jurisdiction || "",
        status: INVOICE_STATUS[p.invoice_status]?.label || p.invoice_status || "Past due",
        amount: money(p.amount_due, p.invoice_currency || p.billing_currency),
        currency: p.invoice_currency || p.billing_currency || "",
        date: formatDate(p.dunning_entered_at),
        dunning: `${DUNNING_LABEL[p.dunning_stage] || p.dunning_stage || ""}${p.days_in_stage != null ? ` (${p.days_in_stage} days)` : ""}${p.in_flight_run_guard ? " — payroll run protected" : ""}`,
      })),
    ];
    exportToCsv(
      [
        { key: "type", label: "Type" },
        { key: "organization", label: "Organization" },
        { key: "country", label: "Country" },
        { key: "status", label: "Status" },
        { key: "amount", label: "Amount" },
        { key: "currency", label: "Currency" },
        { key: "date", label: "Date" },
        { key: "dunning", label: "Dunning" },
      ],
      rows,
      `revenue-${data?.period_start || "period"}.csv`,
    );
  };

  const firstLoad = loading && !data;

  return (
    <main className="space-y-5">
      {/* Header */}
      <header className="flex flex-col justify-between gap-4 lg:flex-row lg:items-start">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-foreground">
            <CircleDollarSign size={22} className="text-primary" /> Revenue &amp; Collections
          </h1>
          <p className="mt-1 text-sm text-foreground-muted">
            What organizations pay Zoiko for their subscriptions{periodLabel && <> · <span className="font-medium text-foreground-secondary">{periodLabel}</span></>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {lastUpdated && !loading && (
            <span className="text-xs text-foreground-muted" aria-live="polite">
              Updated {lastUpdated.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
            </span>
          )}
          <button type="button" onClick={exportCsv} disabled={loading} className="inline-flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-sm font-medium text-foreground-secondary hover:bg-surface-muted disabled:opacity-50">
            <Download size={15} /> Export CSV
          </button>
          <button type="button" onClick={load} disabled={loading || customInvalid} className="inline-flex items-center gap-2 rounded-lg bg-primary px-3 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60">
            <RefreshCcw size={15} className={loading ? "animate-spin" : ""} /> {loading ? "Loading…" : "Refresh"}
          </button>
        </div>
      </header>

      {/* Filters */}
      <section aria-label="Filters" className="flex flex-wrap items-end gap-3 rounded-xl border border-border bg-surface p-4">
        <div className="flex flex-col gap-1 text-xs font-medium text-foreground-muted">
          Period
          <div className="flex rounded-lg border border-border p-0.5" role="group" aria-label="Period">
            {PERIODS.map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={period === value}
                onClick={() => updatePeriod(value)}
                className={`rounded-md px-3 py-1.5 text-sm font-medium ${period === value ? "bg-primary text-white" : "text-foreground-secondary hover:bg-surface-muted"}`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        {period === "custom" && (
          <>
            <label className="flex flex-col gap-1 text-xs font-medium text-foreground-muted">
              From
              <input type="date" value={startDate} max={endDate || undefined} onChange={(e) => updateFilter("start_date", e.target.value)} className="rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
            </label>
            <label className="flex flex-col gap-1 text-xs font-medium text-foreground-muted">
              To
              <input type="date" value={endDate} min={startDate || undefined} onChange={(e) => updateFilter("end_date", e.target.value)} className="rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
            </label>
          </>
        )}
        <FilterSelect label="Country" value={jurisdiction} onChange={(v) => updateFilter("jurisdiction", v)}>
          <option value="">All countries</option>
          {(options.jurisdictions || []).map((v) => <option key={v} value={v}>{v}</option>)}
        </FilterSelect>
        <FilterSelect label="Plan" value={plan} onChange={(v) => updateFilter("plan", v)}>
          <option value="">All plans</option>
          {(options.plans || []).map((v) => <option key={v} value={v}>{v.charAt(0) + v.slice(1).toLowerCase()}</option>)}
        </FilterSelect>
        <FilterSelect label="Currency" value={currency} onChange={(v) => updateFilter("currency", v)}>
          <option value="">All currencies</option>
          {(options.currencies || []).map((v) => <option key={v} value={v}>{v}</option>)}
        </FilterSelect>
        <FilterSelect label="Invoice status" value={status} onChange={(v) => updateFilter("status", v)}>
          <option value="">All statuses</option>
          {(options.invoice_statuses || Object.keys(INVOICE_STATUS)).map((v) => <option key={v} value={v}>{INVOICE_STATUS[v]?.label || v}</option>)}
        </FilterSelect>
        {filterCount > 0 && (
          <button type="button" onClick={clearFilters} className="inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium text-primary hover:bg-primary/10">
            <X size={14} /> Clear filters ({filterCount})
          </button>
        )}
        {customInvalid && <p className="basis-full text-xs text-error" role="alert">Choose a start date that is on or before the end date.</p>}
      </section>

      {error && !loading && (
        <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-error/30 bg-error/5 p-4 text-sm">
          <span className="inline-flex items-center gap-2 text-error"><TriangleAlert size={17} /> {error}</span>
          <button type="button" onClick={load} className="rounded-lg border border-error/30 px-3 py-1.5 font-medium text-error hover:bg-error/10">Try again</button>
        </div>
      )}

      {/* KPIs */}
      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Key figures">
        {firstLoad ? Array.from({ length: 4 }, (_, i) => <Skeleton key={i} />) : (
          <>
            <Kpi
              title="Monthly recurring revenue"
              icon={CircleDollarSign}
              detail={[
                `From ${mrr.reduce((n, r) => n + (r.subscriptions || 0), 0)} priced paying subscription(s)`,
                negotiated ? `${negotiated} enterprise order form(s) not included` : null,
                unpriced ? `${unpriced} without a catalog price` : null,
              ].filter(Boolean).join(" · ")}
            >
              <Amounts rows={mrr} field="total" empty={money(0, currency || "USD")} />
            </Kpi>
            <Kpi title="Collected" icon={CheckCircle2} tone="success" detail={totals.length ? "Paid invoices in this period" : "No invoices issued in this period"}>
              <Amounts rows={totals} field="paid" empty={money(0, currency || "USD")} />
            </Kpi>
            <Kpi
              title="Outstanding"
              icon={Clock3}
              tone={outstandingTotal > 0 || pastDue.length ? "error" : undefined}
              detail={pastDue.length ? `${pastDue.length} organization(s) past due` : "Nobody is past due"}
            >
              <Amounts rows={totals} field="outstanding" empty={money(0, currency || "USD")} />
            </Kpi>
            <Kpi
              title="Subscriptions"
              icon={Users}
              detail={`${data?.cancelled_this_month || 0} cancelled this month · churn ${Number(data?.churn_pct || 0).toFixed(1)}%`}
            >
              <span className="flex items-baseline gap-4">
                <span><span className="text-2xl font-bold tabular-nums text-foreground">{data?.active_subscriptions || 0}</span> <span className="text-sm text-foreground-muted">paying</span></span>
                <span><span className="text-2xl font-bold tabular-nums text-foreground">{data?.trialing_subscriptions || 0}</span> <span className="text-sm text-foreground-muted">in trial</span></span>
              </span>
            </Kpi>
          </>
        )}
      </section>

      {/* Past due — the part that needs action */}
      {firstLoad ? <Skeleton className="h-[140px]" /> : pastDue.length === 0 ? (
        <div className="flex items-center gap-3 rounded-xl border border-success/30 bg-success/5 px-4 py-3 text-sm text-foreground">
          <CheckCircle2 size={18} className="shrink-0 text-success" />
          No past-due accounts. Organizations whose payment fails will appear here with reminder actions.
        </div>
      ) : (
        <Panel
          title={`Needs action · ${pastDue.length} past-due organization${pastDue.length === 1 ? "" : "s"}`}
          subtitle="Payment failed and the subscription is in dunning. Send a reminder or open the invoice."
          action={(
            <span className="inline-flex items-center gap-1.5 text-xs text-foreground-muted" title="A payroll run in flight stops dunning from interrupting it.">
              <ShieldCheck size={14} /> = payroll run protected
            </span>
          )}
        >
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="bg-surface-muted text-xs text-foreground-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Organization</th>
                  <th className="px-4 py-3 font-medium">Plan</th>
                  <th className="px-4 py-3 text-right font-medium">Amount due</th>
                  <th className="px-4 py-3 font-medium">Dunning stage</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {pastDue.map((row) => (
                  <tr key={row.organization_id} className="hover:bg-surface-muted/40">
                    <td className="px-4 py-3">
                      <span className="block font-medium text-foreground">{row.organization_name}</span>
                      <span className="block text-xs text-foreground-muted">{row.jurisdiction || "—"}</span>
                    </td>
                    <td className="px-4 py-3 text-foreground-secondary">{row.plan_name || row.plan_code || "—"}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums text-foreground">
                      {row.amount_due != null ? money(row.amount_due, row.invoice_currency || row.billing_currency) : <span className="font-normal text-foreground-muted">No open invoice</span>}
                    </td>
                    <td className="px-4 py-3">
                      <span className="inline-flex flex-wrap items-center gap-1.5">
                        <StatusPill status={row.dunning_stage === "READ_ONLY" ? "rejected" : "on_hold"} label={DUNNING_LABEL[row.dunning_stage] || row.dunning_stage || "—"} />
                        {row.days_in_stage != null && <span className="text-xs text-foreground-muted">{row.days_in_stage} day{row.days_in_stage === 1 ? "" : "s"}</span>}
                        {row.in_flight_run_guard && <ShieldCheck size={14} className="text-success" aria-label="Payroll run protected" />}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-2">
                        <button type="button" disabled={!row.invoice_id || Boolean(rowAction)} onClick={() => resendInvoice(row.organization_id, row.invoice_id)} title={row.invoice_id ? "Email the invoice to the billing contact" : "No open invoice to send"} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40">
                          <Send size={13} /> {rowAction === `${row.invoice_id}:send` ? "Sending…" : "Send reminder"}
                        </button>
                        <button type="button" disabled={!row.invoice_id || Boolean(rowAction)} onClick={() => openInvoice(row.organization_id, row.invoice_id)} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40">
                          <ArrowUpRight size={13} /> {rowAction === `${row.invoice_id}:view` ? "Opening…" : "View invoice"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {/* Invoices in period */}
      {firstLoad ? <Skeleton className="h-[180px]" /> : (
        <Panel
          title="Invoices"
          subtitle={`${invoices.length} invoice${invoices.length === 1 ? "" : "s"} issued ${periodLabel ? `between ${periodLabel}` : "in this period"}`}
          action={<Link to="/super-admin/subscriptions-billing" className="text-xs font-medium text-primary hover:underline">All subscriptions →</Link>}
        >
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="sticky top-0 bg-surface-muted text-xs text-foreground-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Issued</th>
                  <th className="px-4 py-3 font-medium">Organization</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 text-right font-medium">Amount</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {invoices.length ? invoices.map((inv) => {
                  const meta = INVOICE_STATUS[inv.status] || { pill: "inactive", label: inv.status };
                  return (
                    <tr key={inv.invoice_id} className="hover:bg-surface-muted/40">
                      <td className="whitespace-nowrap px-4 py-3 text-foreground-secondary">{formatDate(inv.issued_at)}</td>
                      <td className="px-4 py-3">
                        <span className="block font-medium text-foreground">{inv.organization_name}</span>
                        <span className="block text-xs text-foreground-muted">{inv.jurisdiction || "—"}</span>
                      </td>
                      <td className="px-4 py-3"><StatusPill status={meta.pill} label={meta.label} /></td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        <span className="font-semibold text-foreground">{money(inv.total, inv.currency)}</span>
                        {Number(inv.tax_amount) > 0 && <span className="block text-xs text-foreground-muted">incl. {money(inv.tax_amount, inv.currency)} tax</span>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" disabled={Boolean(rowAction)} onClick={() => resendInvoice(inv.organization_id, inv.invoice_id)} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:opacity-40">
                            <Send size={13} /> {rowAction === `${inv.invoice_id}:send` ? "Sending…" : "Email"}
                          </button>
                          <button type="button" disabled={Boolean(rowAction)} onClick={() => openInvoice(inv.organization_id, inv.invoice_id)} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:opacity-40">
                            <ArrowUpRight size={13} /> {rowAction === `${inv.invoice_id}:view` ? "Opening…" : "View"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                }) : (
                  <Empty colSpan={5}>
                    No invoices were issued in this period{filterCount ? " for these filters" : ""}.
                    {period !== "quarter" && <> Try <button type="button" onClick={() => updatePeriod("quarter")} className="font-medium text-primary hover:underline">this quarter</button> or a custom range.</>}
                  </Empty>
                )}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {/* Breakdowns */}
      <section className="grid gap-4 xl:grid-cols-2" aria-label="Breakdowns">
        {firstLoad ? <><Skeleton className="h-[240px]" /><Skeleton className="h-[240px]" /></> : (
          <>
            <Panel title="Paying subscriptions by plan" subtitle="Share of paying subscriptions and the recurring revenue each plan brings in.">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[460px] text-left text-sm">
                  <thead className="bg-surface-muted text-xs text-foreground-muted">
                    <tr>
                      <th className="px-4 py-3 font-medium">Plan</th>
                      <th className="px-4 py-3 text-right font-medium">Subscriptions</th>
                      <th className="px-4 py-3 font-medium">Share</th>
                      <th className="px-4 py-3 text-right font-medium">MRR</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-light">
                    {planRows.length ? planRows.map((row) => (
                      <tr key={row.plan_code}>
                        <td className="px-4 py-3 font-medium text-foreground">{row.plan_name || row.plan_code}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{row.subscriptions}</td>
                        <td className="px-4 py-3">
                          <span className="flex min-w-[110px] items-center gap-2">
                            <span className="h-2 flex-1 overflow-hidden rounded-full bg-surface-muted">
                              <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.min(100, Number(row.share_pct || 0))}%` }} />
                            </span>
                            <span className="w-11 text-right text-xs tabular-nums text-foreground-muted">{Math.round(Number(row.share_pct || 0))}%</span>
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          {row.negotiated
                            ? <span className="text-xs text-foreground-muted">Negotiated</span>
                            : <Amounts rows={row.mrr_by_currency || []} field="total" size="text-sm" />}
                        </td>
                      </tr>
                    )) : <Empty colSpan={4}>No paying subscriptions match these filters.</Empty>}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel
              title="Revenue by country"
              subtitle="Invoice totals in each country's own currency — currencies are never added together."
              action={allCountryCount > 0 && (
                <button type="button" onClick={() => setShowAllCountries((v) => !v)} className="text-xs font-medium text-primary hover:underline">
                  {showAllCountries ? "Only countries with invoices" : `Show all ${allCountryCount} countries`}
                </button>
              )}
            >
              <div className="max-h-[360px] overflow-auto">
                <table className="w-full min-w-[520px] text-left text-sm">
                  <thead className="sticky top-0 bg-surface-muted text-xs text-foreground-muted">
                    <tr>
                      <th className="px-4 py-3 font-medium">Country</th>
                      <th className="px-4 py-3 text-right font-medium">Orgs</th>
                      <th className="px-4 py-3 text-right font-medium">Billed</th>
                      <th className="px-4 py-3 text-right font-medium">Paid</th>
                      <th className="px-4 py-3 text-right font-medium">Outstanding</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-light">
                    {countryRows.length ? countryRows.map((row) => (
                      <tr key={`${row.jurisdiction}-${row.currency}`}>
                        <td className="px-4 py-3">
                          <span className="font-medium text-foreground">{row.jurisdiction || "Unknown"}</span>
                          <span className="ml-1.5 text-xs text-foreground-muted">{row.currency}</span>
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums">{row.organizations}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{money(row.billed, row.currency)}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-success">{money(row.paid, row.currency)}</td>
                        <td className={`px-4 py-3 text-right tabular-nums ${Number(row.outstanding) > 0 ? "font-semibold text-error" : ""}`}>{money(row.outstanding, row.currency)}</td>
                      </tr>
                    )) : (
                      <Empty colSpan={5}>
                        No invoices in this period.
                        {allCountryCount > 0 && <> <button type="button" onClick={() => setShowAllCountries(true)} className="font-medium text-primary hover:underline">Show all {allCountryCount} countries</button></>}
                      </Empty>
                    )}
                  </tbody>
                </table>
              </div>
            </Panel>
          </>
        )}
      </section>

      <p className="flex items-start gap-2 px-1 text-xs text-foreground-muted">
        <FileText size={14} className="mt-0.5 shrink-0" />
        MRR uses published monthly catalog prices for paying subscriptions. Collected and outstanding come from invoices issued in the selected period. Amounts stay in their own currency; no exchange-rate conversion is applied.
      </p>
    </main>
  );
}
