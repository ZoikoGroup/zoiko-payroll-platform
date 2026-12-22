import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowUpRight,
  CheckCircle2,
  CircleDollarSign,
  Clock3,
  CreditCard,
  Download,
  FileText,
  Info,
  Loader2,
  RefreshCcw,
  Send,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  X,
} from "lucide-react";
import StatusPill from "../../components/StatusPill";
import { useToast } from "../../context/ToastContext";
import { IncludeTestToggle, TestBadge } from "../../components/superAdmin/TestOrgControls";
import PdfPreviewModal from "../../components/superAdmin/PdfPreviewModal";
import SendConfirmDialog from "../../components/superAdmin/SendConfirmDialog";
import {
  downloadBillingDocument,
  getOrganizationInvoiceDownload,
  getRevenueCollections,
  resendOrganizationInvoice,
} from "../../service/commandCenterService";
import { exportToCsv } from "../../utils/exportTable";
import { parseUtc } from "../../utils/time";

// Every figure on this page is defined once, here and in
// backend billing/revenue_report.py, and shown to the reader as-is.
const DEFINITIONS = {
  mrr: "Paying (active) subscriptions only: each one's monthly catalog price. An Enterprise order form counts with its contract fee per month (annual / 12, quarterly / 3, a one-time fee spread over the term). Trials and pending payments are not included.",
  pipeline: "Organizations in a free trial (in trial or grace): the monthly price of the plan they move to at their first charge. Not revenue yet.",
  collected: "Paid invoices issued in the selected period, NOT including tax. Tax collected is shown on its own line.",
  outstanding: "Open, past-due and failed invoices issued in the selected period, not including tax.",
  churn: "Subscriptions cancelled in the period ÷ (paying + cancelled).",
  currency: "Billing currency: the currency an organization is charged in (its subscription price), not its payroll currency. Currencies are never added together and no exchange rate is applied.",
};

const PERIODS = [
  ["this_month", "This month"],
  ["last_month", "Last month"],
  ["quarter", "This quarter"],
  ["custom", "Custom"],
];

const INVOICE_STATUS = {
  PAID: { pill: "active", label: "Paid" },
  PARTIALLY_REFUNDED: { pill: "active", label: "Partly refunded" },
  OPEN: { pill: "pending", label: "Outstanding" },
  PAST_DUE: { pill: "suspended", label: "Overdue" },
  OVERDUE: { pill: "suspended", label: "Overdue" },
  FAILED: { pill: "rejected", label: "Payment failed" },
  REFUNDED: { pill: "inactive", label: "Refunded" },
  UNCOLLECTIBLE: { pill: "deactivated", label: "Uncollectible" },
  DISPUTED: { pill: "on_hold", label: "Disputed" },
  DISPUTE_WON: { pill: "active", label: "Dispute won" },
  DISPUTE_LOST: { pill: "rejected", label: "Dispute lost" },
  CREDITED: { pill: "approved", label: "Credited" },
  VOID: { pill: "deactivated", label: "Void" },
  DRAFT: { pill: "inactive", label: "Draft" },
};

const DUNNING_LABEL = {
  RETRY: "Retrying payment",
  RESTRICT_EXPANSION: "Expansion restricted",
  RESTRICT_NEW_RUN: "New runs restricted",
  READ_ONLY: "Read-only",
};

const PRE_CHARGE_STATUS = {
  TRIALING: { pill: "pending", label: "In trial" },
  GRACE: { pill: "on_hold", label: "Trial ended · grace" },
  TRIAL_CLOSED: { pill: "rejected", label: "Trial closed" },
  INCOMPLETE: { pill: "on_hold", label: "Payment pending" },
};

const ROUTE_LABEL = {
  stripe: "Card (Stripe)",
  manual: "Manual billing",
  order_form: "Order form",
};

function money(amount, currency) {
  if (amount === null || amount === undefined || amount === "") return "—";
  const n = Number(amount);
  if (!Number.isFinite(n)) return "—";
  // B7: one money format everywhere ($0.00, never "0.00"); an amount with no currency is shown in the platform's USD.
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD" }).format(n);
  } catch {
    return `${currency} ${n.toFixed(2)}`;
  }
}

// API timestamps are naive UTC; parse them as UTC, not local time.
function formatDate(value) {
  const d = parseUtc(value);
  return d ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—";
}

// Plain calendar dates ("2026-12-01") are local days, not UTC instants.
function formatDay(value) {
  if (!value) return "—";
  const [y, m, d] = String(value).split("-").map(Number);
  if (!y || !m || !d) return "—";
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function dateInputValue(date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function titleCase(code) {
  if (!code) return "—";
  return code.charAt(0) + code.slice(1).toLowerCase();
}

// One line per currency — amounts in different currencies are never added.
function Amounts({ rows, field = "total", empty = "—", size = "text-2xl" }) {
  const nonEmpty = (rows || []).filter((r) => r[field] != null && r.currency);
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

function Kpi({ title, icon: Icon, definition, children, detail, tone }) {
  return (
    <div className="rounded-xl border border-border bg-surface p-4 shadow-sm">
      <span className="flex items-center justify-between gap-3 text-xs font-medium text-foreground-muted">
        <span className="inline-flex items-center gap-1.5">
          {title}
          {definition && (
            <span title={definition} aria-label={definition} className="inline-flex cursor-help">
              <Info size={12} aria-hidden="true" />
            </span>
          )}
        </span>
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

// The real default card from Stripe (server: billing/card_status.py). Grey for a trial's missing card (sign-up never asks for one),
// red only for a paying org whose card is missing or expired.
function CardCell({ card, fallbackOnFile }) {
  if (!card) return fallbackOnFile ? <>On file</> : <span className="text-foreground-muted">No card</span>;
  const tone = card.tone === "error" ? "font-medium text-error" : card.tone === "ok" ? "text-foreground-secondary" : "text-foreground-muted";
  return <span className={tone} data-testid="card-cell" data-card-state={card.state}>{card.label}</span>;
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

// Organization name plus its code, so two orgs with the same name are
// always distinguishable.
function OrgCell({ name, code, country, test }) {
  return (
    <>
      <span className="block font-medium text-foreground">{name}<TestBadge show={test} /></span>
      <span className="block text-xs text-foreground-muted">
        {[code, country].filter(Boolean).join(" · ") || "—"}
      </span>
    </>
  );
}

const TH = "whitespace-nowrap px-4 py-3 font-medium";
const TH_R = "whitespace-nowrap px-4 py-3 text-right font-medium";

function TrialTable({ title, subtitle, rows, emptyText, ended }) {
  return (
    <Panel title={title} subtitle={subtitle}>
      <div className="max-h-[420px] overflow-auto">
        <table className="w-full min-w-[920px] text-left text-sm">
          <thead className="sticky top-0 bg-surface-muted text-xs text-foreground-muted">
            <tr>
              <th className={TH}>Organization</th>
              <th className={TH}>Status</th>
              <th className={TH}>Plan</th>
              <th className={TH_R}>Chosen plan price</th>
              <th className={TH}>{ended ? "Trial ended" : "Trial ends"}</th>
              <th className={TH}>Card</th>
              <th className={TH_R}>Revenue</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-light">
            {rows.length ? rows.map((t) => {
              const meta = PRE_CHARGE_STATUS[t.status] || { pill: "inactive", label: t.status };
              return (
                <tr key={t.organization_id} className="hover:bg-surface-muted/40">
                  <td className="px-4 py-3"><OrgCell name={t.organization_name} code={t.organization_code} country={t.jurisdiction} test={t.is_test_org} /></td>
                  <td className="px-4 py-3"><StatusPill status={meta.pill} label={meta.label} /></td>
                  <td className="px-4 py-3 text-foreground-secondary">
                    {t.plan_wording || t.effective_plan_name}
                    {t.scheduled_plan_inferred && <span className="block text-xs text-foreground-muted">from their sign-up choice</span>}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums">{t.scheduled_price != null ? `${money(t.scheduled_price, t.currency)}/mo` : "—"}</td>
                  <td className="px-4 py-3 text-foreground-secondary">{t.status === "INCOMPLETE" ? "—" : formatDate(t.trial_end)}</td>
                  <td className="px-4 py-3 text-foreground-secondary">
                    <CardCell card={t.card} fallbackOnFile={t.has_payment_method} />
                    {t.has_payment_method && t.next_charge_date && <span className="block text-xs text-foreground-muted">first charge {formatDate(t.next_charge_date)}</span>}
                    {!t.has_payment_method && t.card?.state === "none" && <span className="block text-xs text-foreground-muted">trial sign-up does not ask for a card</span>}
                  </td>
                  <td className="px-4 py-3 text-right tabular-nums text-foreground-muted">{money(0, t.currency)}</td>
                </tr>
              );
            }) : <Empty colSpan={7}>{emptyText}</Empty>}
          </tbody>
        </table>
      </div>
    </Panel>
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
  const [preview, setPreview] = useState(null);
  const [confirmSend, setConfirmSend] = useState(null);

  const period = searchParams.get("period") || "this_month";
  const jurisdiction = searchParams.get("jurisdiction") || "";
  const plan = searchParams.get("plan") || "";
  const currency = searchParams.get("currency") || "";
  const status = searchParams.get("status") || "";
  const organizationId = searchParams.get("organization_id") || "";
  const includeTest = searchParams.get("test") === "1";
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
        organization_id: organizationId || undefined,
        include_test: includeTest || undefined,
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
  }, [currency, customInvalid, endDate, includeTest, jurisdiction, organizationId, period, plan, startDate, status]); // eslint-disable-line react-hooks/exhaustive-deps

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
  const filterCount = [jurisdiction, plan, currency, status, organizationId].filter(Boolean).length;
  const clearFilters = () => setSearchParams((prev) => {
    const next = new URLSearchParams(prev);
    ["jurisdiction", "plan", "currency", "status", "organization_id"].forEach((k) => next.delete(k));
    return next;
  }, { replace: true });

  const options = data?.filter_options || {};
  const totals = data?.invoice_totals_by_currency || [];
  const mrr = data?.mrr_by_currency || [];
  const pipeline = data?.trial_pipeline || { by_currency: [], trials: 0, with_card: 0, unpriced: 0 };
  const pending = data?.pending_payment || { count: 0, by_currency: [] };
  const pastDue = useMemo(() => data?.past_due || [], [data]);
  const invoices = useMemo(() => data?.invoices || [], [data]);
  const paying = useMemo(() => data?.paying_subscriptions || [], [data]);
  const trials = useMemo(() => data?.trials || [], [data]);
  const runningTrials = useMemo(() => trials.filter((t) => t.segment !== "trial_ended"), [trials]);
  const endedTrials = useMemo(() => trials.filter((t) => t.segment === "trial_ended"), [trials]);
  const planRows = data?.revenue_by_plan || [];
  const countryRows = useMemo(() => {
    const all = data?.revenue_by_jurisdiction || [];
    return [...all].sort((a, b) =>
      (b.paying - a.paying) || (b.in_trial - a.in_trial) || (Number(b.billed) - Number(a.billed)) || (b.organizations - a.organizations));
  }, [data]);
  const unpriced = data?.free_plan_subscriptions || 0;
  const contractsNoPrice = data?.contracts_without_price || 0;
  const contractsPriced = Math.max(0, (data?.segment_counts?.contract || 0) - contractsNoPrice);
  const renewalOverdueRows = paying.filter((p) => p.renewal_overdue);
  const overdueRows = totals.filter((r) => Number(r.overdue) > 0 && r.currency);
  const outstandingTotal = totals.reduce((sum, r) => sum + Number(r.outstanding || 0), 0);
  const payingWithoutInvoices = paying.filter((p) => !p.negotiated && p.invoices_total === 0).length;
  const filteredByCurrency = Boolean(currency);

  const periodLabel = data?.period_start ? `${formatDay(data.period_start)} – ${formatDay(data.period_end)}` : "";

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

  // View = in-app preview (never a download). Download is its own button. Email always asks first (A1).
  const openInvoice = (orgId, invoiceId) => runAction(`${invoiceId}:view`, async () => {
    const result = await getOrganizationInvoiceDownload(orgId, invoiceId);
    if (result?.documentId) {
      setPreview({ id: result.documentId, number: result.number });
      return;
    }
    const url = result?.hostedUrl || result?.pdfUrl || result?.url;
    if (!url) throw new Error("No invoice document is available for this invoice.");
    window.open(url, "_blank", "noopener,noreferrer");
  });

  const downloadInvoice = (orgId, invoiceId) => runAction(`${invoiceId}:download`, async () => {
    const result = await getOrganizationInvoiceDownload(orgId, invoiceId);
    if (result?.documentId) {
      await downloadBillingDocument({ id: result.documentId, number: result.number });
      return;
    }
    const url = result?.pdfUrl || result?.hostedUrl || result?.url;
    if (!url) throw new Error("No invoice document is available for this invoice.");
    window.open(url, "_blank", "noopener,noreferrer");
  });

  const resendInvoice = (orgId, invoiceId, number) => setConfirmSend({ orgId, invoiceId, number });

  const sendConfirmed = async ({ orgId, invoiceId }) => {
    const result = await resendOrganizationInvoice(orgId, invoiceId, "invoice");
    const outcomes = result?.results || [];
    if (!outcomes.length) throw new Error("This organization has no billing contact to email.");
    const failed = outcomes.filter((o) => o.outcome !== "sent");
    if (failed.length) throw new Error(failed.map((o) => o.error || o.outcome).join("; "));
    addToast?.("Invoice email sent.", "success");
  };

  const exportCsv = () => {
    if (!invoices.length && !pastDue.length && !paying.length && !trials.length) {
      addToast?.("Nothing to export for these filters.", "info");
      return;
    }
    const rows = [
      ...paying.map((p) => ({
        type: "Paying subscription",
        organization: p.organization_name,
        code: p.organization_code || "",
        country: p.jurisdiction || "",
        plan: p.plan_name || p.plan_code || "",
        status: `${p.segment === "free_plan" ? "Free plan" : p.segment === "contract" ? "Contract" : "Paying"}${p.renewal_overdue ? " · renewal overdue" : ""}`,
        amount: (p.monthly_amounts || []).map((m) => money(m.total, m.currency)).join(" + ") || (p.negotiated ? "Per contract" : ""),
        currency: p.billing_currency || "",
        date: formatDate(p.current_period_end),
        detail: `${ROUTE_LABEL[p.billing_route] || p.billing_route || ""} · ${p.invoices_total} invoice(s)`,
      })),
      ...trials.map((t) => ({
        type: t.status === "INCOMPLETE" ? "Pending payment" : t.segment === "trial_ended" ? "Trial ended" : "Trial",
        organization: t.organization_name,
        code: t.organization_code || "",
        country: t.jurisdiction || "",
        plan: t.plan_wording || t.effective_plan_name || "",
        status: PRE_CHARGE_STATUS[t.status]?.label || t.status,
        amount: t.scheduled_price != null ? money(t.scheduled_price, t.currency) : "",
        currency: t.currency || "",
        date: formatDate(t.trial_end),
        detail: t.card?.label || (t.has_payment_method ? "Card on file" : "No card"),
      })),
      ...invoices.map((i) => ({
        type: "Invoice",
        organization: i.organization_name,
        code: i.organization_code || "",
        country: i.jurisdiction || "",
        plan: "",
        status: INVOICE_STATUS[i.status]?.label || i.status,
        amount: money(i.total, i.currency),
        currency: i.currency || "",
        date: formatDate(i.issued_at),
        detail: "",
      })),
      ...pastDue.map((p) => ({
        type: "Past-due account",
        organization: p.organization_name,
        code: p.organization_code || "",
        country: p.jurisdiction || "",
        plan: p.plan_name || p.plan_code || "",
        status: INVOICE_STATUS[p.invoice_status]?.label || p.invoice_status || "Past due",
        amount: money(p.amount_due, p.invoice_currency || p.billing_currency),
        currency: p.invoice_currency || p.billing_currency || "",
        date: formatDate(p.dunning_entered_at),
        detail: `${DUNNING_LABEL[p.dunning_stage] || "Payment failed"}${p.days_in_stage != null ? ` (${p.days_in_stage} days)` : ""}${p.in_flight_run_guard ? " — payroll run protected" : ""}`,
      })),
    ];
    exportToCsv(
      [
        { key: "type", label: "Type" },
        { key: "organization", label: "Organization" },
        { key: "code", label: "Org code" },
        { key: "country", label: "Country" },
        { key: "plan", label: "Plan" },
        { key: "status", label: "Status" },
        { key: "amount", label: "Amount" },
        { key: "currency", label: "Currency" },
        { key: "date", label: "Date" },
        { key: "detail", label: "Detail" },
      ],
      rows,
      `revenue-${data?.period_start || "period"}.csv`,
    );
  };

  const firstLoad = loading && !data;
  const noMrrText = filteredByCurrency
    ? `No paying subscriptions billed in ${currency}`
    : "No paying subscriptions";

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
          <IncludeTestToggle checked={includeTest} onChange={(v) => setSearchParams((prev) => { const n = new URLSearchParams(prev); if (v) n.set("test", "1"); else n.delete("test"); return n; }, { replace: true })} />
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
        <FilterSelect label="Organization" value={organizationId} onChange={(v) => updateFilter("organization_id", v)}>
          <option value="">All organizations</option>
          {(options.organizations || []).map((o) => <option key={o.id} value={o.id}>{o.name || o.code || o.id}</option>)}
        </FilterSelect>
        <FilterSelect label="Plan" value={plan} onChange={(v) => updateFilter("plan", v)}>
          <option value="">All plans</option>
          {(options.plans || []).map((v) => <option key={v} value={v}>{titleCase(v)}</option>)}
        </FilterSelect>
        <FilterSelect label="Billing currency" value={currency} onChange={(v) => updateFilter("currency", v)}>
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
              title="MRR · paying only"
              icon={CircleDollarSign}
              definition={DEFINITIONS.mrr}
              detail={mrr.length
                ? [
                  `${data?.paying_subscription_count || 0} paying subscription(s)`,
                  contractsPriced ? `${contractsPriced} contract(s) at the accepted order-form price (annual ÷ 12)` : null,
                  unpriced ? `${unpriced} on a free plan ($0, not counted)` : null,
                  contractsNoPrice ? `${contractsNoPrice} contract(s) without price — add a price on Order Forms` : null,
                ].filter(Boolean).join(" · ")
                : (data?.trialing_subscriptions ? "Nobody is paying yet — see the trial pipeline." : "Appears once a subscription is paid.")}
            >
              <Amounts rows={mrr} empty={noMrrText} size="text-2xl" />
            </Kpi>
            <Kpi
              title="Trial pipeline"
              icon={Sparkles}
              definition={pipeline.how || DEFINITIONS.pipeline}
              detail={pipeline.trials
                ? [
                  `${pipeline.trials} running trial(s), ${pipeline.with_card} with a card on file`,
                  pipeline.unpriced ? `${pipeline.unpriced} with no priced plan chosen (not counted)` : null,
                  data?.trial_ended_subscriptions ? `${data.trial_ended_subscriptions} trial(s) already ended (not counted)` : null,
                ].filter(Boolean).join(" · ")
                : "No organizations are in a free trial."}
            >
              <Amounts rows={pipeline.by_currency} empty="—" />
            </Kpi>
            <Kpi
              title="Collected"
              icon={CheckCircle2}
              tone="success"
              definition={DEFINITIONS.collected}
              detail={totals.length
                ? `${data?.paid_invoices_in_period || 0} paid invoice(s) in this period`
                : (payingWithoutInvoices
                  ? `No invoices in this period. ${payingWithoutInvoices} paying subscription(s) have never been invoiced — see their billing route below.`
                  : "No invoices were issued in this period.")}
            >
              <Amounts rows={totals} field="paid" empty="Nothing collected" />
              {totals.some((r) => Number(r.tax_billed) > 0) && (
                <p className="mt-1 text-xs text-foreground-muted" data-testid="tax-collected">
                  Tax collected (not revenue): {totals.filter((r) => Number(r.tax_billed) > 0).map((r) => money(r.tax_collected, r.currency)).join(", ")}
                  {" · "}tax invoiced: {totals.filter((r) => Number(r.tax_billed) > 0).map((r) => money(r.tax_billed, r.currency)).join(", ")}
                </p>
              )}
            </Kpi>
            <Kpi
              title="Outstanding"
              icon={Clock3}
              tone={outstandingTotal > 0 || pastDue.length || renewalOverdueRows.length ? "error" : undefined}
              definition={DEFINITIONS.outstanding}
              detail={[
                pastDue.length ? `${pastDue.length} organization(s) past due` : null,
                renewalOverdueRows.length ? `${renewalOverdueRows.length} renewal(s) overdue` : null,
                !pastDue.length && !renewalOverdueRows.length ? "Nobody is past due." : null,
                overdueRows.length ? `Overdue (past due date): ${overdueRows.map((r) => money(r.overdue, r.currency)).join(", ")}` : null,
              ].filter(Boolean).join(" · ")}
            >
              <Amounts rows={totals.filter((r) => Number(r.outstanding) > 0)} field="outstanding"
                empty={pastDue.length || renewalOverdueRows.length ? "$0.00 invoiced" : "Nothing owed"} />
            </Kpi>
          </>
        )}
      </section>

      {/* Subscription mix */}
      {!firstLoad && (
        <section aria-label="Subscription mix" className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-border bg-surface px-4 py-3 text-sm">
          <span><b className="tabular-nums">{data?.paying_subscription_count || 0}</b> <span className="text-foreground-muted">paying</span></span>
          <span><b className="tabular-nums">{data?.free_plan_subscriptions || 0}</b> <span className="text-foreground-muted">free plan</span></span>
          <span><b className="tabular-nums">{data?.segment_counts?.contract || 0}</b> <span className="text-foreground-muted">contract(s)</span></span>
          <span><b className="tabular-nums">{data?.trialing_subscriptions || 0}</b> <span className="text-foreground-muted">in trial</span></span>
          <span><b className="tabular-nums">{data?.trial_ended_subscriptions || 0}</b> <span className="text-foreground-muted">trial ended</span></span>
          <span>
            <b className="tabular-nums">{pending.count}</b> <span className="text-foreground-muted">pending payment</span>
            {pending.by_currency.length > 0 && (
              <span className="ml-1 text-xs text-foreground-muted">({pending.by_currency.map((r) => money(r.total, r.currency)).join(" · ")}/mo waiting)</span>
            )}
          </span>
          <span title={DEFINITIONS.churn}>
            <b className="tabular-nums">{data?.cancelled_in_period || 0}</b> <span className="text-foreground-muted">cancelled · churn {Number(data?.churn_pct || 0).toFixed(1)}%</span>
          </span>
        </section>
      )}

      {/* Past due — the part that needs action */}
      {!firstLoad && renewalOverdueRows.length > 0 && (
        <div role="alert" className="rounded-xl border border-warning/40 bg-warning/5 px-4 py-3 text-sm">
          <p className="flex items-center gap-2 font-semibold text-foreground">
            <TriangleAlert size={16} className="text-warning" /> {renewalOverdueRows.length} renewal{renewalOverdueRows.length === 1 ? "" : "s"} overdue
          </p>
          <ul className="mt-1.5 space-y-0.5 text-foreground-secondary">
            {renewalOverdueRows.map((r) => (
              <li key={r.organization_id}>
                {r.organization_name}<TestBadge show={r.is_test_org} /> — period ended {formatDay(r.current_period_end)}, no renewal recorded
              </li>
            ))}
          </ul>
        </div>
      )}
      {firstLoad ? <Skeleton className="h-[140px]" /> : pastDue.length === 0 ? (
        renewalOverdueRows.length > 0 ? null : <div className="flex items-center gap-3 rounded-xl border border-success/30 bg-success/5 px-4 py-3 text-sm text-foreground">
          <CheckCircle2 size={18} className="shrink-0 text-success" />
          No past-due accounts and no overdue renewals. An organization whose payment fails appears here with reminder actions.
        </div>
      ) : (
        <Panel
          title={`Needs action · ${pastDue.length} past-due organization${pastDue.length === 1 ? "" : "s"}`}
          subtitle="The latest payment failed. Send a reminder or open the invoice."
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
                  <th className={TH}>Organization</th>
                  <th className={TH}>Plan</th>
                  <th className={TH_R}>Amount due</th>
                  <th className={TH}>Dunning stage</th>
                  <th className={TH_R}>Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {pastDue.map((row) => (
                  <tr key={row.organization_id} className="hover:bg-surface-muted/40">
                    <td className="px-4 py-3"><OrgCell name={row.organization_name} code={row.organization_code} country={row.jurisdiction} test={row.is_test_org} /></td>
                    <td className="px-4 py-3 text-foreground-secondary">{row.plan_name || row.plan_code || "—"}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums text-foreground">
                      {row.amount_due != null ? money(row.amount_due, row.invoice_currency || row.billing_currency) : <span className="font-normal text-foreground-muted">No open invoice on record</span>}
                    </td>
                    <td className="px-4 py-3">
                      <span className="inline-flex flex-wrap items-center gap-1.5">
                        <StatusPill status={row.dunning_stage === "READ_ONLY" ? "rejected" : "on_hold"} label={DUNNING_LABEL[row.dunning_stage] || "Payment failed"} />
                        {row.days_in_stage != null && <span className="text-xs text-foreground-muted">{row.days_in_stage} day{row.days_in_stage === 1 ? "" : "s"}</span>}
                        {row.in_flight_run_guard && <ShieldCheck size={14} className="text-success" aria-label="Payroll run protected" />}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-2">
                        <button type="button" disabled={!row.invoice_id || Boolean(rowAction)} onClick={() => resendInvoice(row.organization_id, row.invoice_id, row.invoice_number)} title={row.invoice_id ? "Email the invoice to the billing contact" : "No open invoice to send"} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-40">
                          <Send size={13} /> Send reminder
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

      {/* Paying subscriptions */}
      {firstLoad ? <Skeleton className="h-[180px]" /> : (
        <Panel
          title={`Paying subscriptions · ${paying.length}`}
          subtitle="Each paying organization, how it is billed, and what was invoiced and collected — so $0 collected is explained, not just shown."
          action={<Link to="/super-admin/subscriptions-billing" className="text-xs font-medium text-primary hover:underline">All subscriptions →</Link>}
        >
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full min-w-[980px] text-left text-sm">
              <thead className="sticky top-0 bg-surface-muted text-xs text-foreground-muted">
                <tr>
                  <th className={TH}>Organization</th>
                  <th className={TH}>Plan</th>
                  <th className={TH}>Billed by</th>
                  <th className={TH}>Card</th>
                  <th className={TH_R}>MRR</th>
                  <th className={TH}>Renews</th>
                  <th className={TH_R}>Invoices (period / all)</th>
                  <th className={TH_R}>Collected (period)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {paying.length ? paying.map((p) => (
                  <tr key={p.organization_id} className="hover:bg-surface-muted/40">
                    <td className="px-4 py-3"><OrgCell name={p.organization_name} code={p.organization_code} country={p.jurisdiction} test={p.is_test_org} /></td>
                    <td className="px-4 py-3 text-foreground-secondary">{p.plan_name || p.plan_code || "—"}</td>
                    <td className="px-4 py-3">
                      <span className="inline-flex items-center gap-1.5 text-foreground-secondary">
                        {p.billing_route === "stripe" && <CreditCard size={13} />}
                        {ROUTE_LABEL[p.billing_route] || "—"}
                      </span>
                      {p.billing_route === "manual" && (
                        <span className="block text-xs text-foreground-muted">No Stripe subscription, so no automatic invoices</span>
                      )}
                    </td>
                    <td className="px-4 py-3"><CardCell card={p.card} /></td>
                    <td className="px-4 py-3 text-right">
                      {p.monthly_amounts?.length
                        ? (
                          <>
                            <Amounts rows={p.monthly_amounts} size="text-sm" />
                            {p.negotiated && <span className="block text-xs text-foreground-muted">per contract, monthly</span>}
                          </>
                        )
                        : <span className="text-xs text-foreground-muted">{p.negotiated ? "Per contract (no price on file)" : "No catalog price"}</span>}
                    </td>
                    <td className="px-4 py-3">
                      <span className={p.renewal_overdue ? "font-semibold text-error" : "text-foreground-secondary"}>{formatDate(p.current_period_end)}</span>
                      {p.renewal_overdue && <span className="block text-xs text-error">Renewal overdue</span>}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">
                      {p.invoices_in_period} / {p.invoices_total}
                      {p.last_invoice_at && <span className="block text-xs text-foreground-muted">last {formatDate(p.last_invoice_at)}</span>}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Amounts rows={p.collected_in_period} size="text-sm" empty="—" />
                    </td>
                  </tr>
                )) : (
                  <Empty colSpan={8}>
                    {filterCount
                      ? "No paying subscriptions match these filters."
                      : "No organization is paying yet. Trials and pending payments are listed below."}
                  </Empty>
                )}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {/* Trials and pending payments, then ended trials (B6: separate lists, same wording as Subscriptions & Billing) */}
      {firstLoad ? <Skeleton className="h-[180px]" /> : (
        <>
          <TrialTable
            title={`Trials & pending payments · ${runningTrials.length}`}
            subtitle="A trial runs on Core; the plan it moves to starts at the first charge."
            rows={runningTrials}
            emptyText={filterCount ? "No trials or pending payments match these filters." : "No organization is in a free trial or waiting on a first payment."}
          />
          <TrialTable
            title={`Trial ended · ${endedTrials.length}`}
            subtitle="Trial over (read-only grace or closed). Not in the pipeline and not revenue."
            rows={endedTrials}
            ended
            emptyText="No ended trials match these filters."
          />
        </>
      )}

      {/* Invoices in period */}
      {firstLoad ? <Skeleton className="h-[180px]" /> : (
        <Panel
          title={`Invoices · ${invoices.length}`}
          subtitle={`Issued ${periodLabel ? `between ${periodLabel}` : "in this period"}`}
        >
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="sticky top-0 bg-surface-muted text-xs text-foreground-muted">
                <tr>
                  <th className={TH}>Issued</th>
                  <th className={TH}>Organization</th>
                  <th className={TH}>Status</th>
                  <th className={TH_R}>Amount</th>
                  <th className={TH_R}>Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-light">
                {invoices.length ? invoices.map((inv) => {
                  // E7: one set of labels (Outstanding / Paid / Overdue / Credited); an open invoice past its due date reads Overdue.
                  const meta = (inv.status === "OPEN" && inv.due_date && inv.due_date < new Date().toISOString().slice(0, 10))
                    ? { pill: "suspended", label: "Overdue" } : (INVOICE_STATUS[inv.status] || { pill: "inactive", label: inv.status });
                  return (
                    <tr key={inv.invoice_id} className="hover:bg-surface-muted/40">
                      <td className="whitespace-nowrap px-4 py-3 text-foreground-secondary">{formatDate(inv.issued_at)}</td>
                      <td className="px-4 py-3"><OrgCell name={inv.organization_name} code={inv.organization_code} country={inv.jurisdiction} test={inv.is_test_org} /></td>
                      <td className="px-4 py-3"><StatusPill status={meta.pill} label={meta.label} /></td>
                      <td className="px-4 py-3 text-right tabular-nums">
                        <span className="font-semibold text-foreground">{money(inv.total, inv.currency)}</span>
                        {Number(inv.tax_amount) > 0 && <span className="block text-xs text-foreground-muted">incl. {money(inv.tax_amount, inv.currency)} tax</span>}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-2">
                          <button type="button" disabled={Boolean(rowAction)} onClick={() => resendInvoice(inv.organization_id, inv.invoice_id, inv.number)} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:opacity-40">
                            <Send size={13} /> Email
                          </button>
                          <button type="button" disabled={Boolean(rowAction)} onClick={() => openInvoice(inv.organization_id, inv.invoice_id)} className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-surface-muted disabled:opacity-40">
                            <ArrowUpRight size={13} /> {rowAction === `${inv.invoice_id}:view` ? "Opening…" : "View"}
                          </button>
                          <button type="button" disabled={Boolean(rowAction)} onClick={() => downloadInvoice(inv.organization_id, inv.invoice_id)} title="Download PDF" aria-label="Download PDF" className="inline-flex items-center rounded-lg border border-border px-2 py-1.5 text-xs hover:bg-surface-muted disabled:opacity-40">
                            {rowAction === `${inv.invoice_id}:download` ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                }) : (
                  <Empty colSpan={5}>
                    No invoices were issued in this period{filterCount ? " for these filters" : ""}.
                    {" "}Invoices are created when Stripe bills a card; manually billed and order-form subscriptions don&apos;t produce them here.
                    {period !== "quarter" && <> Try <button type="button" onClick={() => updatePeriod("quarter")} className="font-medium text-primary hover:underline">this quarter</button>.</>}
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
            <Panel title="Paying subscriptions by plan" subtitle="Share of paying subscriptions and the MRR each plan brings in.">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[460px] text-left text-sm">
                  <thead className="bg-surface-muted text-xs text-foreground-muted">
                    <tr>
                      <th className={TH}>Plan</th>
                      <th className={TH_R}>Subscriptions</th>
                      <th className={TH}>Share</th>
                      <th className={TH_R}>MRR</th>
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
                          <Amounts rows={row.mrr_by_currency || []} size="text-sm"
                                   empty={row.negotiated ? "Per contract (no price on file)" : "No catalog price"} />
                        </td>
                      </tr>
                    )) : <Empty colSpan={4}>No paying subscriptions{filterCount ? " match these filters" : " yet"}.</Empty>}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel
              title="By country"
              subtitle="Every country with organizations, in each one's billing currency. Zero rows are shown, not hidden."
            >
              <div className="max-h-[360px] overflow-auto">
                <table className="w-full min-w-[640px] text-left text-sm">
                  <thead className="sticky top-0 bg-surface-muted text-xs text-foreground-muted">
                    <tr>
                      <th className={TH}>Country</th>
                      <th className={TH_R}>Orgs</th>
                      <th className={TH_R}>Paying</th>
                      <th className={TH_R}>Trial</th>
                      <th className={TH_R}>MRR</th>
                      <th className={TH_R}>Paid</th>
                      <th className={TH_R}>Outstanding</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border-light">
                    {countryRows.length ? countryRows.map((row) => (
                      <tr key={`${row.jurisdiction}-${row.currency || "none"}`}>
                        <td className="px-4 py-3">
                          <span className="font-medium text-foreground">{row.jurisdiction}</span>
                          <span className="ml-1.5 text-xs text-foreground-muted">{row.currency || "no billing currency"}</span>
                          {row.no_billing_currency_orgs > 0 && (
                            <span className="block text-xs text-foreground-muted">+ {row.no_billing_currency_orgs} org{row.no_billing_currency_orgs === 1 ? "" : "s"} with no billing currency</span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right tabular-nums">{row.organizations}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{row.paying}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{row.in_trial}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{row.currency ? money(row.mrr, row.currency) : "—"}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-success">{row.currency ? money(row.paid, row.currency) : "—"}</td>
                        <td className={`px-4 py-3 text-right tabular-nums ${Number(row.outstanding) > 0 ? "font-semibold text-error" : ""}`}>{row.currency ? money(row.outstanding, row.currency) : "—"}</td>
                      </tr>
                    )) : <Empty colSpan={7}>No organizations match these filters.</Empty>}
                  </tbody>
                </table>
              </div>
            </Panel>
          </>
        )}
      </section>

      {/* Definitions */}
      <section aria-label="Definitions" className="rounded-xl border border-border bg-surface px-4 py-3 text-xs text-foreground-muted">
        <p className="mb-1.5 flex items-center gap-2 font-semibold text-foreground-secondary"><FileText size={14} /> How these figures are worked out</p>
        <dl className="grid gap-x-6 gap-y-1 md:grid-cols-2">
          {[
            ["MRR", DEFINITIONS.mrr],
            ["Trial pipeline", DEFINITIONS.pipeline],
            ["Collected", DEFINITIONS.collected],
            ["Outstanding", DEFINITIONS.outstanding],
            ["Churn", DEFINITIONS.churn],
            ["Currency", DEFINITIONS.currency],
          ].map(([term, text]) => (
            <div key={term}><dt className="inline font-medium text-foreground-secondary">{term}: </dt><dd className="inline">{text}</dd></div>
          ))}
        </dl>
      </section>
      {preview && <PdfPreviewModal document={preview} onClose={() => setPreview(null)} />}
      {confirmSend && (
        <SendConfirmDialog
          title={`Send ${confirmSend.number || "the invoice"}?`}
          organizationId={confirmSend.orgId}
          onConfirm={() => sendConfirmed(confirmSend)}
          onClose={() => setConfirmSend(null)}
        />
      )}
    </main>
  );
}
