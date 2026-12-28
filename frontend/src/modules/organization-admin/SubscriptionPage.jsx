import { calendarDaysUntil, formatBillingDate } from "../../utils/billingDates";
/**
 * modules/organization-admin/SubscriptionPage.jsx
 * ------------------------------------------------
 * Organization Admin subscription dashboard — shows current plan,
 * billing status, Stripe integration, and upgrade options.
 *
 * Route: /organization-admin/subscription (org_admin)
 *        /hr-admin/subscription (payroll_admin)
 */

import { useState, useEffect } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { ROLES } from "../../config/roles";
import {
  getMySubscription,
  listPublishedPlans,
  createCheckoutSession,
  cancelScheduledPlanChange,
  getPlanChangeImpact,
  cancelMySubscription,
  createBillingPortalSession,
  listMyInvoices,
  getMyInvoiceExplanation,
  getMyInvoiceDownload,
  listMyDocuments,
  downloadMyDocument,
  resendMyInvoice,
  getMyBillingEmailLog,
} from "../../service/billingService";
import {
  X,
  CheckCircle,
  AlertTriangle,
  RefreshCw,
  CreditCard,
  Calendar,
  ArrowRight,
  Zap,
  ShieldCheck,
  Loader2,
  ExternalLink,
  Package,
  FileText,
  ChevronDown,
  ChevronUp,
  Receipt,
  Percent,
  Globe,
  Download,
  Send,
  Mail,
} from "lucide-react";
import { PlanChangeCountryDialog } from "../../components/billing/PlanChangeCountryNotice";
import ContactSalesDialog from "../../components/billing/ContactSalesDialog";
import { usageText } from "../../hooks/usePlanLimits";
import { getCountryNameFromCode } from "../../utils/currency";
import {
  COMPLIANCE_COUNTRIES_ROUTE,
  COMPLIANCE_COUNTRIES_STATE,
  formatPlanFeature,
  getCountryPauseImpact,
  impactNeedsReview,
  impactPausesCountries,
  isCustomerVisibleFeature,
} from "../../utils/planLimits";

const styles = `
  @import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,500;0,9..144,600;0,9..144,700;1,9..144,500&family=Inter:wght@400;500;600;700;800&family=IBM+Plex+Mono:wght@400;500&display=swap');

  .sub-page{
    --bg:#F7F5F1;
    --glass: rgba(255,255,255,0.72);
    --glass-solid:#FFFFFF;
    --glass-border: rgba(28,24,40,0.08);
    --ink:#1C1826;
    --ink-soft:#635C72;
    --ink-faint:#9D96AB;
    --accent:#087CC1;
    --accent-deep:#0B3554;
    --accent-soft: rgba(8,124,193,0.10);
    --amber:#D9791E;
    --amber-deep:#B8600F;
    --amber-soft: rgba(217,121,30,0.12);
    --success:#178A50;
    --success-soft:rgba(23,138,80,0.11);
    --danger:#D6304C;
    --danger-soft:rgba(214,48,76,0.10);
    --muted:#635C72;
    --muted-soft:rgba(28,24,40,0.07);
    --muted-border:rgba(28,24,40,0.16);
    --radius:18px;

    position:relative;
    background:var(--bg);
    color:var(--ink);
    font-family:'Inter', sans-serif;
    -webkit-font-smoothing:antialiased;
    min-height:100vh;
    overflow-x:clip;
    isolation:isolate;
  }
  .sub-page *{ box-sizing:border-box; }

  .dark .sub-page{
    --bg:#1A1816;
    --glass: rgba(34,29,26,0.72);
    --glass-solid:#221D1A;
    --glass-border:#38312D;
    --ink:#F0EDE8;
    --ink-soft:#A69B93;
    --ink-faint:#756B64;
    --muted:#A69B93;
    --muted-soft:rgba(240,237,232,0.08);
    --muted-border:rgba(240,237,232,0.14);
  }
  .dark .sub-page .btn-ghost:hover{ background:var(--glass-solid); }
  .dark .sub-page .glass{
    box-shadow:0 1px 0 rgba(255,255,255,0.05) inset, 0 20px 40px -26px rgba(0,0,0,0.4);
  }
  .dark .sub-page .glass:hover{
    box-shadow:0 1px 0 rgba(255,255,255,0.05) inset, 0 24px 44px -24px rgba(0,0,0,0.5);
  }

  .sub-page .orb{ position:absolute; border-radius:50%; filter:blur(100px); z-index:0; pointer-events:none; }
  .sub-page .orb-1{ width:560px; height:560px; top:-220px; right:-160px; background:radial-gradient(circle, rgba(8,124,193,0.16), transparent 70%); }
  .sub-page .orb-2{ width:480px; height:480px; bottom:-200px; left:-160px; background:radial-gradient(circle, rgba(217,121,30,0.14), transparent 70%); }
  .sub-page .grain{
    position:absolute; inset:0; z-index:1; pointer-events:none; opacity:0.035; mix-blend-mode:multiply;
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
  }

  .sub-page .page{ position:relative; z-index:2; max-width:1180px; margin:0 auto; padding:44px 32px 90px; }

  @keyframes sub-rise{ from{ opacity:0; transform:translateY(14px);} to{ opacity:1; transform:translateY(0);} }
  .sub-page .rise{ animation:sub-rise .6s cubic-bezier(.2,.7,.3,1) both; }
  @media (prefers-reduced-motion: reduce){ .sub-page .rise{ animation:none; } }

  .sub-page .hero{
    display:flex; align-items:center; justify-content:space-between; gap:24px;
    margin-bottom:22px; flex-wrap:wrap;
  }
  .sub-page h1.title{
    font-family:'Fraunces', serif; font-weight:600; font-size:52px; line-height:1.2;
    margin:0 0 12px; letter-spacing:-0.015em;
    background:linear-gradient(100deg, var(--ink) 25%, var(--amber-deep) 62%, var(--accent-deep) 100%);
    -webkit-background-clip:text; background-clip:text; color:transparent;
  }
  @media (max-width:640px){ .sub-page h1.title{ font-size:38px; } }
  .sub-page .subtitle{ color:var(--ink-soft); font-size:15px; margin:0; max-width:520px; }
  .sub-page .head-actions{ display:flex; flex-wrap:wrap; gap:10px; flex:none; }
  @media (max-width:640px){ .sub-page .head-actions{ flex:1 1 100%; } }

  .sub-page .btn{
    font-family:'Inter', sans-serif; font-size:13.5px; font-weight:600;
    padding:12px 20px; border-radius:11px; cursor:pointer;
    display:inline-flex; align-items:center; gap:8px; border:1px solid transparent;
    transition:transform .18s ease, box-shadow .18s ease, background .18s ease, border-color .18s ease;
    white-space:nowrap;
  }
  .sub-page .btn:hover{ transform:translateY(-2px); }
  .sub-page .btn-primary{
    background:linear-gradient(120deg, var(--amber), var(--accent));
    color:#fff; box-shadow:0 10px 26px -10px rgba(8,124,193,0.5);
  }
  .sub-page .btn-primary:hover{ box-shadow:0 14px 32px -10px rgba(8,124,193,0.65); }
  .sub-page .btn-ghost{ background:var(--glass-solid); color:var(--ink); border-color:var(--glass-border); box-shadow:0 1px 2px rgba(28,24,40,0.04); }
  .sub-page .btn-ghost:hover{ border-color:rgba(28,24,40,0.18); background:#fff; }
  .sub-page .btn[disabled]{ opacity:0.5; cursor:not-allowed; transform:none; }
  .sub-page .btn-danger{
    background:var(--danger-soft); color:var(--danger); border-color:rgba(214,48,76,0.25);
  }
  .sub-page .btn-danger:hover{ background:rgba(214,48,76,0.18); }

  .sub-page .glass{
    background:var(--glass); border:1px solid var(--glass-border); border-radius:var(--radius);
    backdrop-filter:blur(18px); -webkit-backdrop-filter:blur(18px);
    box-shadow:0 1px 0 rgba(255,255,255,0.6) inset, 0 20px 40px -26px rgba(28,24,40,0.16);
    transition:border-color .2s ease, transform .2s ease, box-shadow .2s ease;
  }
  .sub-page .glass:hover{ border-color:rgba(28,24,40,0.14); box-shadow:0 1px 0 rgba(255,255,255,0.6) inset, 0 24px 44px -24px rgba(28,24,40,0.2); }

  .sub-page .panel-head{
    display:flex; align-items:center; gap:12px; padding:20px 24px; border-bottom:1px solid var(--glass-border);
  }
  .sub-page .panel-icon{
    width:34px; height:34px; border-radius:10px; flex:none;
    display:flex; align-items:center; justify-content:center;
  }
  .sub-page .icon-violet{ background:var(--accent-soft); color:var(--accent-deep); border:1px solid rgba(8,124,193,0.2); }
  .sub-page .icon-amber{ background:var(--amber-soft); color:var(--amber-deep); border:1px solid rgba(217,121,30,0.22); }
  .sub-page .icon-success{ background:var(--success-soft); color:var(--success); border:1px solid rgba(23,138,80,0.22); }
  .sub-page .icon-danger{ background:var(--danger-soft); color:var(--danger); border:1px solid rgba(214,48,76,0.25); }
  .sub-page .panel-title{ font-size:14.5px; font-weight:600; margin:0 0 2px; color:var(--ink); }
  .sub-page .panel-sub{ font-size:12px; color:var(--ink-faint); margin:0; }

  .sub-page .rows{ padding:6px 24px 18px; }
  .sub-page .row{
    display:flex; align-items:center; justify-content:space-between;
    padding:13px 0; border-bottom:1px solid rgba(28,24,40,0.055);
    font-size:13.5px;
  }
  .sub-page .row:last-child{ border-bottom:none; }
  .sub-page .row .label{ color:var(--ink-soft); }
  .sub-page .row .value{ font-weight:600; color:var(--ink); text-align:right; }
  .sub-page .row .value.mono{ font-family:'IBM Plex Mono', monospace; font-weight:500; font-size:13px; }
  .sub-page .row .value.faint{ color:var(--ink-faint); font-weight:500; }

  .sub-page .status-pill{
    display:inline-flex; align-items:center; gap:6px; font-size:12.5px; font-weight:600;
    padding:3px 10px 3px 8px; border-radius:100px; background:var(--success-soft); color:var(--success);
    border:1px solid rgba(23,138,80,0.22);
  }
  .sub-page .status-pill .dot{ width:6px; height:6px; border-radius:100px; background:currentColor; box-shadow:0 0 6px currentColor; }

  .sub-page .plan-card{
    padding:26px 30px; position:relative; overflow:hidden;
  }
  .sub-page .plan-badge{
    display:inline-flex; align-items:center; gap:6px; font-size:11px; font-weight:700;
    padding:4px 12px; border-radius:100px; background:linear-gradient(135deg, var(--accent), var(--accent-deep));
    color:#fff; margin-bottom:16px; letter-spacing:0.04em; text-transform:uppercase;
  }
  .sub-page .plan-name{
    font-family:'Fraunces', serif; font-weight:600; font-size:28px; margin:0 0 8px; color:var(--ink);
  }
  .sub-page .plan-price{
    font-family:'Fraunces', serif; font-size:36px; font-weight:700; color:var(--accent-deep); margin:0 0 4px;
  }
  .sub-page .plan-price span{ font-size:16px; font-weight:500; color:var(--ink-faint); }
  .sub-page .plan-period{ font-size:13px; color:var(--ink-faint); margin:0 0 20px; }

  .sub-page .feature-grid{
    display:grid; grid-template-columns:repeat(auto-fill, minmax(200px, 1fr)); gap:12px;
    padding:0 24px 24px;
  }
  .sub-page .feature-item{
    display:flex; align-items:center; gap:10px; padding:12px 14px;
    background:var(--glass-solid); border:1px solid var(--glass-border); border-radius:12px;
    font-size:13px; color:var(--ink);
  }
  .sub-page .feature-item .icon{
    width:28px; height:28px; border-radius:8px; flex:none;
    display:flex; align-items:center; justify-content:center;
    background:var(--success-soft); color:var(--success);
  }

  .sub-page .grid{ display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
  @media (max-width:860px){ .sub-page .grid{ grid-template-columns:1fr; } }

  .sub-page .stat-strip{ display:grid; grid-template-columns:repeat(3, 1fr); gap:16px; margin-bottom:20px; }
  @media (max-width:860px){ .sub-page .stat-strip{ grid-template-columns:repeat(2, 1fr); } }
  .sub-page .stat-tile{ padding:22px 22px 20px; position:relative; overflow:hidden; }
  .sub-page .stat-tile .glow{
    position:absolute; width:120px; height:120px; border-radius:50%; filter:blur(44px);
    top:-40px; right:-30px; opacity:0.28; pointer-events:none;
  }
  .sub-page .stat-label{ font-size:11.5px; letter-spacing:0.06em; text-transform:uppercase; color:var(--ink-faint); margin:0 0 12px; }
  .sub-page .stat-value{ font-family:'Fraunces', serif; font-size:32px; font-weight:600; margin:0; line-height:1; color:var(--ink); }
  .sub-page .stat-sub{ font-size:12px; color:var(--ink-faint); margin-top:8px; }

  .sub-page .plans-grid{
    display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:16px;
    padding:20px 24px 24px;
  }
  .sub-page .plan-option{
    padding:20px; border-radius:14px; border:2px solid var(--glass-border);
    background:var(--glass-solid); cursor:pointer; transition:all .2s ease;
    display:flex; flex-direction:column; gap:12px;
  }
  .sub-page .plan-option:hover{ border-color:var(--accent); transform:translateY(-2px); }
  .sub-page .plan-option.current{ border-color:var(--success); background:var(--success-soft); }
  .sub-page .plan-option .plan-opt-name{ font-weight:700; font-size:16px; color:var(--ink); }
  .sub-page .plan-option .plan-opt-price{ font-family:'Fraunces', serif; font-size:24px; font-weight:700; color:var(--accent-deep); }
  .sub-page .plan-option .plan-opt-price span{ font-size:13px; font-weight:500; color:var(--ink-faint); }
  .sub-page .plan-option .plan-opt-features{ font-size:12px; color:var(--ink-soft); line-height:1.6; }

  .sub-page .empty-state{
    padding:60px 24px; text-align:center;
  }
  .sub-page .empty-state .icon-wrap{
    width:64px; height:64px; border-radius:16px; margin:0 auto 20px;
    display:flex; align-items:center; justify-content:center;
    background:var(--accent-soft); color:var(--accent);
  }
  .sub-page .empty-state h3{ font-family:'Fraunces', serif; font-size:20px; font-weight:600; margin:0 0 8px; color:var(--ink); }
  .sub-page .empty-state p{ font-size:14px; color:var(--ink-soft); margin:0 0 24px; max-width:400px; margin-left:auto; margin-right:auto; }

  .sub-page .toast{
    position:fixed; bottom:26px; right:26px; z-index:70;
    display:flex; align-items:center; gap:10px; padding:14px 18px; border-radius:14px;
    font-size:13.5px; font-weight:600; color:#fff; box-shadow:0 18px 40px -14px rgba(28,24,40,0.4);
    animation:sub-rise .4s cubic-bezier(.2,.7,.3,1) both;
  }
  .sub-page .toast-success{ background:var(--success); }
  .sub-page .toast-danger{ background:var(--danger); }
  .sub-page .toast button{
    background:transparent; border:none; color:#fff; cursor:pointer; padding:2px; display:flex; align-items:center;
    border-radius:6px; margin-left:2px;
  }
  .sub-page .toast button:hover{ background:rgba(255,255,255,0.18); }

  .sub-page .banner{
    display:flex; align-items:flex-start; gap:14px; padding:17px 20px; margin-bottom:32px;
    border-radius:14px; background:var(--danger-soft); border:1px solid rgba(214,48,76,0.25);
  }
  .sub-page .banner-icon{
    width:30px; height:30px; border-radius:9px; background:rgba(214,48,76,0.12);
    border:1px solid rgba(214,48,76,0.3); display:flex; align-items:center; justify-content:center;
    flex:none; color:var(--danger); font-weight:700; font-size:15px;
  }
  .sub-page .banner-text{ font-size:13.5px; line-height:1.6; color:#7A1B2C; flex:1; }
  .sub-page .banner-text b{ color:var(--danger); }
`;

const STATUS_STYLES = {
  ACTIVE: { bg: "rgba(23,138,80,0.11)", color: "#178A50", border: "rgba(23,138,80,0.22)" },
  TRIALING: { bg: "rgba(8,124,193,0.10)", color: "#0B3554", border: "rgba(8,124,193,0.22)" },
  PAST_DUE: { bg: "rgba(217,121,30,0.12)", color: "#B8600F", border: "rgba(217,121,30,0.25)" },
  SUSPENDED: { bg: "rgba(214,48,76,0.10)", color: "#D6304C", border: "rgba(214,48,76,0.25)" },
  CANCELLED: { bg: "var(--muted-soft)", color: "var(--muted)", border: "var(--muted-border)" },
  // Invoice statuses (Step 3) — reuse this same pill for the Invoices tab.
  PAID: { bg: "rgba(23,138,80,0.11)", color: "#178A50", border: "rgba(23,138,80,0.22)" },
  FAILED: { bg: "rgba(214,48,76,0.10)", color: "#D6304C", border: "rgba(214,48,76,0.25)" },
  // Country entitlement status (my-subscription country_usage).
  OVER_LIMIT: { bg: "rgba(217,121,30,0.12)", color: "#B8600F", border: "rgba(217,121,30,0.25)" },
};

function StatusPill({ status }) {
  if (!status) return <span style={{ color: "var(--ink-faint)" }}>—</span>;
  const key = String(status).toUpperCase();
  const s = STATUS_STYLES[key] || STATUS_STYLES.CANCELLED;
  return (
    <span className="status-pill" style={{ background: s.bg, color: s.color, borderColor: s.border }}>
      <span className="dot" />
      {status.charAt(0).toUpperCase() + status.slice(1).toLowerCase()}
    </span>
  );
}

const DetailRow = ({ label, value, mono, faint }) => (
  <div className="row">
    <span className="label">{label}</span>
    <span className={`value ${mono ? "mono" : ""} ${faint ? "faint" : ""}`}>{value || "—"}</span>
  </div>
);

const StatTile = ({ glowColor, label, value, sub, valueColor }) => (
  <div className="glass stat-tile">
    <div className="glow" style={{ background: glowColor }} />
    <p className="stat-label">{label}</p>
    <p className="stat-value" style={valueColor ? { color: valueColor } : undefined}>{value}</p>
    <p className="stat-sub">{sub}</p>
  </div>
);

function formatDate(iso) {
  if (!iso) return "—";
  return formatBillingDate(iso);
}

// Calendar days in the billing time zone (utils/billingDates), so this page,
// the trial banner and the Super Admin registry always agree.
function daysUntil(iso) {
  return calendarDaysUntil(iso);
}

// The API serialises prices as decimal strings ("50.00"), so compare numbers.
function formatPrice(amount) {
  if (amount === null || amount === undefined || amount === "") return null;
  const n = Number(amount);
  if (!Number.isFinite(n)) return null;
  if (n === 0) return "Free";
  return `$${Number.isInteger(n) ? n : n.toFixed(2)}`;
}

function getPriceLabel(plan) {
  return formatPrice(plan.monthly_price_usd) || "Contact";
}

// Plans in ascending order — anything after the current one is an upgrade.
const PLAN_ORDER = ["CORE", "PROFESSIONAL", "BUSINESS", "ENTERPRISE"];

// How the subscription is paid for (billing_authority is a route, not an interval).
// A TRIALING subscription with a card on file is a paid plan whose first
// charge is deferred — not a free trial.
function billingLabel(subscription) {
  if (subscription.status === "TRIALING" && subscription.stripe_subscription_id) return "Card on file";
  if (subscription.status === "TRIALING") return "Free trial";
  if (subscription.status === "INCOMPLETE") return "Payment pending";
  if (subscription.billing_authority === "ENTERPRISE_ORDER_FORM") return "Per contract";
  if (subscription.billing_authority === "ZOIKO_ONE_BUNDLE") return "Zoiko One";
  return "Monthly";
}

const PLAN_ICONS = {
  CORE: Package,
  PROFESSIONAL: Zap,
  BUSINESS: ShieldCheck,
  ENTERPRISE: FileText,
};

// Countries the plan covers (my-subscription country_usage): "N of L" with
// each country's status. OVER_LIMIT countries were paused by a plan change —
// existing employees and history stay readable, new payroll there is blocked.
function CountryUsagePanel({ usage, onManageCountries, onViewPlans }) {
  const countries = usage.countries || [];
  const limitLabel = usage.limit == null ? `${usage.used} · unlimited` : `${usage.used} of ${usage.limit}`;
  return (
    <div className="glass rise" style={{ animationDelay: ".18s", marginBottom: 16 }}>
      <div className="panel-head">
        <div className="panel-icon icon-success">
          <Globe size={16} />
        </div>
        <div>
          <p className="panel-title">Countries: {limitLabel}</p>
          <p className="panel-sub">Countries you can pay employees in on this plan</p>
        </div>
      </div>
      <div className="rows">
        {countries.length === 0 ? (
          <DetailRow label="No countries yet" value="—" faint />
        ) : (
          countries.map((c) => {
            const paused = c.status === "OVER_LIMIT";
            const pill = paused ? STATUS_STYLES.OVER_LIMIT : STATUS_STYLES.ACTIVE;
            return (
              <div key={c.code} className="row">
                <span className="label" style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  {c.name || getCountryNameFromCode(c.code) || c.code}
                  {c.isPrimary && (
                    <span style={{ fontSize: 10, fontWeight: 700, color: "var(--accent-deep)", background: "var(--accent-soft)", borderRadius: 100, padding: "2px 8px", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                      Primary
                    </span>
                  )}
                </span>
                <span className="status-pill" style={{ background: pill.bg, color: pill.color, borderColor: pill.border }}>
                  <span className="dot" />
                  {paused ? "Paused (over plan limit)" : "Active"}
                </span>
              </div>
            );
          })
        )}
      </div>
      <div style={{ padding: "0 24px 20px", display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button className="btn btn-ghost" onClick={onManageCountries}>
          <Globe className="w-3.5 h-3.5" /> Manage countries
        </button>
        <button className="btn btn-ghost" onClick={onViewPlans}>
          <ExternalLink className="w-3.5 h-3.5" /> Compare plans
        </button>
      </div>
    </div>
  );
}

// Step 3 — Invoices tab. Kept self-contained (own loading/error/expand
// state) rather than threading it through the parent's state, since it's
// an independent data source (BillingInvoice) from the subscription/plan
// data the rest of this page already manages.
function InvoiceExplanationDetail({ invoiceId }) {
  const [explanation, setExplanation] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getMyInvoiceExplanation(invoiceId)
      .then((data) => { if (!cancelled) setExplanation(data); })
      .catch((err) => { if (!cancelled) setError(err.message || "Could not load invoice details."); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [invoiceId]);

  if (loading) return <p style={{ padding: "12px 24px", color: "var(--ink-faint)", fontSize: 13 }}>Loading breakdown…</p>;
  if (error) return <p style={{ padding: "12px 24px", color: "var(--danger)", fontSize: 13 }}>{error}</p>;
  if (!explanation) return null;

  return (
    <div style={{ padding: "0 24px 18px" }}>
      {/* Step 5 (blocker #8/#9) — Zoiko SUBSCRIPTION tax only, deliberately
          labeled and styled distinctly from any payroll-tax figure (TDS,
          Lohnsteuer, etc.) shown elsewhere in this app. Never combine this
          number with those. */}
      <div
        style={{
          display: "flex", alignItems: "center", gap: 8, margin: "8px 0 10px",
          padding: "8px 10px", borderRadius: 8, background: "rgba(124, 58, 237, 0.08)",
        }}
      >
        <Percent size={13} style={{ color: "#7C3AED", flexShrink: 0 }} />
        <span style={{ fontSize: 12, color: "var(--ink-soft)" }}>
          Sales tax/VAT on your Zoiko subscription:{" "}
          <strong style={{ color: "#7C3AED" }}>
            {explanation.currency} {Number(explanation.tax_amount || 0).toFixed(2)}
          </strong>
        </span>
      </div>

      {!explanation.bwm_data_available ? (
        <p style={{ fontSize: 13, color: "var(--ink-faint)" }}>
          No per-employee billable-worker-month data is available for this invoice&apos;s period yet.
        </p>
      ) : (
        <>
          <p style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-soft)", margin: "8px 0 6px" }}>
            Billed for {explanation.employees_counted.length} employee{explanation.employees_counted.length === 1 ? "" : "s"} in{" "}
            {explanation.billing_month ? formatDate(explanation.billing_month) : "this period"}
          </p>
          {explanation.employees_excluded.length > 0 && (
            <p style={{ fontSize: 12, color: "var(--ink-faint)", margin: "0 0 6px" }}>
              {explanation.employees_excluded.length} employee{explanation.employees_excluded.length === 1 ? "" : "s"} were NOT counted:{" "}
              {explanation.employees_excluded.map((e) => e.reason_code).filter(Boolean).join(", ") || "no reason recorded"}
            </p>
          )}
        </>
      )}
    </div>
  );
}

const EMAIL_EVENT_LABELS = {
  "billing.payment_succeeded": "Payment receipt",
  "billing.invoice_issued": "Invoice",
  "billing.payment_failed": "Payment failed",
  "billing.renewal_upcoming": "Renewal reminder",
  "commercial.organization_created": "Organization created",
  "commercial.evaluation_created": "Evaluation created",
};

const EMAIL_OUTCOME_STYLE = {
  sent: { label: "Sent", color: "var(--success, #15803d)" },
  failed: { label: "Failed", color: "var(--danger)" },
  not_delivered: { label: "Not delivered", color: "var(--warning, #b45309)" },
  pending: { label: "Pending", color: "var(--ink-faint)" },
  skipped_duplicate: { label: "Duplicate skipped", color: "var(--ink-faint)" },
};

function summarizeResend(results) {
  if (!results?.length) return { ok: false, text: "No billing contact to send to." };
  const sent = results.filter((r) => r.outcome === "sent").length;
  if (sent === results.length) {
    return { ok: true, text: `Sent to ${[...new Set(results.map((r) => r.recipient))].join(", ")}.` };
  }
  const problem = results.find((r) => r.outcome !== "sent");
  return { ok: false, text: `${sent} of ${results.length} sent. ${problem?.error || problem?.outcome || ""}`.trim() };
}

function InvoiceActions({ invoice, onResent }) {
  const [busy, setBusy] = useState(null);
  const [note, setNote] = useState(null);

  const download = async (e) => {
    e.stopPropagation();
    setBusy("download");
    setNote(null);
    try {
      if (invoice.document_id) {
        // A Zoiko-issued invoice (contract billing): the stored PDF.
        await downloadMyDocument({ id: invoice.document_id, number: invoice.number });
      } else {
        const links = await getMyInvoiceDownload(invoice.id);
        window.open(links.pdfUrl || links.hostedUrl, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      setNote({ ok: false, text: err.message || "The invoice PDF is not available." });
    } finally {
      setBusy(null);
    }
  };

  // "Pay now" opens Stripe's secure payment page for a card invoice that is still unpaid.
  const payNow = async (e) => {
    e.stopPropagation();
    setBusy("pay");
    setNote(null);
    try {
      const links = await getMyInvoiceDownload(invoice.id);
      if (!links.hostedUrl) throw new Error("The payment page is not available right now. Please try again shortly.");
      window.open(links.hostedUrl, "_blank", "noopener,noreferrer");
    } catch (err) {
      setNote({ ok: false, text: err.message || "Could not open the payment page." });
    } finally {
      setBusy(null);
    }
  };

  const resend = async (e, kind) => {
    e.stopPropagation();
    setBusy(kind);
    setNote(null);
    try {
      const { results } = await resendMyInvoice(invoice.id, kind);
      setNote(summarizeResend(results));
      onResent?.();
    } catch (err) {
      setNote({ ok: false, text: err.message || "Could not resend." });
    } finally {
      setBusy(null);
    }
  };

  const paid = invoice.status === "PAID";
  const spinner = <Loader2 size={14} className="animate-spin" />;
  return (
    <div style={{ padding: "4px 24px 12px", display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
      {invoice.payable && invoice.stripe_invoice_id && (
        <button className="btn btn-primary" onClick={payNow} disabled={!!busy} data-testid={`invoice-pay-${invoice.id}`}>
          {busy === "pay" ? spinner : <CreditCard size={14} />} Pay now
        </button>
      )}
      {invoice.payable && !invoice.stripe_invoice_id && (
        <span style={{ fontSize: 12, color: "var(--ink-faint)" }}>Payable per your order form (not a card invoice).</span>
      )}
      <button className="btn btn-ghost" onClick={download} disabled={!!busy} data-testid={`invoice-download-${invoice.id}`}>
        {busy === "download" ? spinner : <Download size={14} />} Download PDF
      </button>
      <button
        className="btn btn-ghost"
        onClick={(e) => resend(e, paid ? "invoice" : "both")}
        disabled={!!busy}
        data-testid={`invoice-resend-${invoice.id}`}
      >
        {busy === "invoice" || busy === "both" ? spinner : <Send size={14} />}
        {paid ? " Resend invoice" : " Resend payment notice"}
      </button>
      {paid && (
        <button className="btn btn-ghost" onClick={(e) => resend(e, "receipt")} disabled={!!busy}>
          {busy === "receipt" ? spinner : <Receipt size={14} />} Resend receipt
        </button>
      )}
      {note && (
        <span style={{ fontSize: 12, color: note.ok ? "var(--success, #15803d)" : "var(--danger)" }}>{note.text}</span>
      )}
    </div>
  );
}

function EmailLogPanel({ refreshKey }) {
  const [emails, setEmails] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    getMyBillingEmailLog(50)
      .then((data) => { setEmails(data.emails || []); setError(null); })
      .catch((err) => setError(err.message || "Could not load the email log."))
      .finally(() => setLoading(false));
  }, [refreshKey]);

  return (
    <div className="glass rise" style={{ animationDelay: ".24s", marginBottom: 16 }} data-testid="billing-email-log">
      <div className="panel-head">
        <div className="panel-icon icon-violet">
          <Mail size={16} />
        </div>
        <div>
          <p className="panel-title">Email log</p>
          <p className="panel-sub">Welcome, receipt, invoice and payment emails sent for this organization</p>
        </div>
      </div>
      {loading ? (
        <p style={{ padding: "0 24px 20px", color: "var(--ink-faint)", fontSize: 13 }}>Loading email log…</p>
      ) : error ? (
        <p style={{ padding: "0 24px 20px", color: "var(--danger)", fontSize: 13 }}>{error}</p>
      ) : emails.length === 0 ? (
        <p style={{ padding: "0 24px 20px", color: "var(--ink-faint)", fontSize: 13 }}>No billing emails have been sent yet.</p>
      ) : (
        <div className="rows">
          {emails.map((e) => {
            const style = EMAIL_OUTCOME_STYLE[e.outcome] || { label: e.outcome, color: "var(--ink-faint)" };
            return (
              <div className="row" key={e.id} title={e.error || ""}>
                <span className="label">
                  {EMAIL_EVENT_LABELS[e.eventType] || e.eventType} · {e.recipient}
                  {e.error && <span style={{ display: "block", fontSize: 11, color: "var(--ink-faint)" }}>{e.error}</span>}
                </span>
                <span className="value" style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  <span style={{ color: style.color, fontWeight: 600 }}>{style.label}</span>
                  {e.attempts > 1 && <span style={{ fontSize: 11, color: "var(--ink-faint)" }}>{e.attempts} attempts</span>}
                  <span className="mono" style={{ fontSize: 12, color: "var(--ink-faint)" }}>{formatDate(e.createdAt)}</span>
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function InvoicesPanel({ canManage = false, onEmailSent }) {
  const [invoices, setInvoices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedId, setExpandedId] = useState(null);

  useEffect(() => {
    listMyInvoices()
      .then((data) => setInvoices(data.invoices || []))
      .catch((err) => setError(err.message || "Could not load invoices."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="glass rise" style={{ animationDelay: ".22s", marginBottom: 16 }}>
      <div className="panel-head">
        <div className="panel-icon icon-violet">
          <Receipt size={16} />
        </div>
        <div>
          <p className="panel-title">Invoices</p>
          <p className="panel-sub">Past billing history for this organization</p>
        </div>
      </div>

      {loading ? (
        <p style={{ padding: "0 24px 20px", color: "var(--ink-faint)", fontSize: 13 }}>Loading invoices…</p>
      ) : error ? (
        <p style={{ padding: "0 24px 20px", color: "var(--danger)", fontSize: 13 }}>{error}</p>
      ) : invoices.length === 0 ? (
        <p style={{ padding: "0 24px 20px", color: "var(--ink-faint)", fontSize: 13 }}>No invoices yet.</p>
      ) : (
        <div className="rows">
          {invoices.map((inv) => {
            const isOpen = expandedId === inv.id;
            return (
              <div key={inv.id}>
                <div
                  className="row"
                  style={{ cursor: "pointer" }}
                  onClick={() => setExpandedId(isOpen ? null : inv.id)}
                >
                  <span className="label">
                    {inv.number ? `${inv.number} · ` : ""}{formatDate(inv.issued_at)} · <StatusPill status={inv.status} />
                    {inv.due_date && !inv.paid_at ? ` · due ${formatDate(inv.due_date)}` : ""}
                    {inv.paid_at ? ` · paid ${formatDate(inv.paid_at)}` : ""}
                  </span>
                  <span className="value" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    {inv.currency} {Number(inv.total).toFixed(2)}
                    {isOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </span>
                </div>
                {canManage && <InvoiceActions invoice={inv} onResent={onEmailSent} />}
                {isOpen && <InvoiceExplanationDetail invoiceId={inv.id} />}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function DocumentsPanel({ canManage = false }) {
  const [docs, setDocs] = useState([]);
  const [loading, setLoading] = useState(canManage);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!canManage) return;
    listMyDocuments()
      .then((data) => setDocs(data.documents || []))
      .catch((err) => setError(err.message || "Could not load documents."))
      .finally(() => setLoading(false));
  }, [canManage]);

  if (!canManage) return null;
  return (
    <div className="glass rise" style={{ animationDelay: ".24s", marginBottom: 16 }}>
      <div className="panel-head">
        <div className="panel-icon icon-violet"><Receipt size={16} /></div>
        <div>
          <p className="panel-title">Documents</p>
          <p className="panel-sub">Invoices, receipts, credit notes and order forms for this organization</p>
        </div>
      </div>
      {loading ? (
        <p style={{ padding: "0 24px 20px", color: "var(--ink-faint)", fontSize: 13 }}>Loading documents…</p>
      ) : error ? (
        <p style={{ padding: "0 24px 20px", color: "var(--danger)", fontSize: 13 }}>{error}</p>
      ) : docs.length === 0 ? (
        <p style={{ padding: "0 24px 20px", color: "var(--ink-faint)", fontSize: 13 }}>No documents yet.</p>
      ) : (
        <div className="rows">
          {docs.map((d) => (
            <div className="row" key={d.id}>
              <span className="label">{d.kindLabel} {d.number ? `· ${d.number}` : ""} · {formatDate(d.issuedAt)}</span>
              <span className="value" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                {d.total != null ? `${d.currency} ${Number(d.total).toFixed(2)}` : ""}
                {d.hasPdf && (
                  <button className="btn btn-ghost" onClick={() => downloadMyDocument(d).catch((e) => setError(e.message))}>
                    <Download size={14} /> Download
                  </button>
                )}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function SubscriptionPage() {
  const navigate = useNavigate();
  const { role } = useAuth();
  const canManage = role === ROLES.ORG_ADMIN;
  const [emailLogKey, setEmailLogKey] = useState(0);
  const [contactSalesOpen, setContactSalesOpen] = useState(false);
  const [subscription, setSubscription] = useState(null);
  const [entitlements, setEntitlements] = useState({});
  const [countryUsage, setCountryUsage] = useState(null);
  // Plan facts resolved by the server (plan_code, plan_name, monthly_price_usd,
  // is_trial, has_payment_method, intended_plan_code).
  const [planInfo, setPlanInfo] = useState({});
  const [plans, setPlans] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [checkoutLoading, setCheckoutLoading] = useState(null);
  const location = useLocation();
  // The plan pages land here after an in-place plan change (no Stripe
  // redirect) and pass the confirmation along.
  const [toast, setToast] = useState(() => (
    location.state?.planChangedMessage
      ? { msg: location.state.planChangedMessage, type: "success" }
      : { msg: null, type: "success" }
  ));
  const [billingActionLoading, setBillingActionLoading] = useState(false);
  // { planCode, planName, impact } while the country-impact dialog is open.
  const [pendingChange, setPendingChange] = useState(null);
  const [notice, setNotice] = useState(null);       // { kind: "payment" | "card", message, url } after an upgrade that still needs money
  const [acknowledged, setAcknowledged] = useState(false);

  const fetchAll = () => {
    setLoading(true);
    setError(null);
    Promise.all([
      getMySubscription()
        .then((d) => d, (e) => (e.status === 404 ? null : Promise.reject(e))),
      listPublishedPlans()
        .then((d) => d, (e) => (e.status === 404 ? [] : Promise.reject(e))),
    ])
      .then(([subData, plansData]) => {
        if (subData?.subscription) {
          setSubscription(subData.subscription);
          setEntitlements(subData.entitlement_flags || {});
          setPlanInfo({
            planCode: subData.plan_code || null,
            planName: subData.plan_name || null,
            monthlyPrice: subData.monthly_price_usd ?? null,
            intendedPlanCode: subData.intended_plan_code || null,
            // billing/plan_resolver.py: effective vs scheduled plan, status,
            // trial end, next charge, sign-up path. The page reads these
            // instead of deriving plan/price/status itself.
            commercial: subData.commercial_state || null,
          });
        }
        setCountryUsage(subData?.country_usage || null);
        setPlans(plansData || []);
      })
      .catch((err) => setError(err.message || "Failed to load subscription data."))
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchAll(); }, []);

  const reviewCountryImpact = (planCode, planName, impact) => {
    setAcknowledged(false);
    setPendingChange({ planCode, planName, impact });
    setCheckoutLoading(null);
  };

  const startCheckout = async (planCode, planName, acknowledgeCountryPause) => {
    setCheckoutLoading(planCode);
    try {
      const result = await createCheckoutSession(planCode, { acknowledgeCountryPause });
      if (result?.payment_required || result?.needs_card) {
        // The plan has NOT changed: the server only applies an upgrade after the payment succeeds.
        setPendingChange(null);
        setCheckoutLoading(null);
        setNotice({ kind: result.needs_card ? "card" : "payment", message: result.message, url: result.payment_url });
        fetchAll();
        return;
      }
      if (result?.scheduled) {
        setPendingChange(null);
        setCheckoutLoading(null);
        setToast({ msg: result.message, type: "success" });
        fetchAll();
        return;
      }
      if (result?.plan_changed) {
        // An active Stripe subscription was moved to the new plan in place
        // (prorated) — nothing to pay here, just show the new plan.
        setPendingChange(null);
        setCheckoutLoading(null);
        setToast({ msg: result.message || `You're now on the ${planName} plan.`, type: "success" });
        fetchAll();
        return;
      }
      window.location.href = result.checkout_url;
    } catch (err) {
      // An unacknowledged change that pauses countries comes back as a 409 —
      // show the confirmation instead of a raw error toast.
      const impact = getCountryPauseImpact(err);
      if (impact) {
        reviewCountryImpact(planCode, planName, impact);
        return;
      }
      setPendingChange(null);
      setToast({
        msg: err.response?.data?.detail || err.message || "Could not start checkout.",
        type: "error",
      });
      setCheckoutLoading(null);
    }
  };

  const handleUpgrade = async (plan) => {
    const planName = plan.name || plan.code;
    setCheckoutLoading(plan.code);
    // Best effort: if the impact lookup fails, checkout's own 409 still
    // catches a change that would pause countries.
    const impact = await getPlanChangeImpact(plan.code).catch(() => null);
    if (impactNeedsReview(impact)) {
      reviewCountryImpact(plan.code, planName, impact);
      return;
    }
    await startCheckout(plan.code, planName, false);
  };

  const handleBillingPortal = async () => {
    setBillingActionLoading(true);
    try {
      const { portal_url } = await createBillingPortalSession();
      window.location.href = portal_url;
    } catch (err) {
      setToast({ msg: err.message || "Could not open the billing portal.", type: "error" });
      setBillingActionLoading(false);
    }
  };

  const handleCancelScheduledChange = async () => {
    setBillingActionLoading(true);
    try {
      const result = await cancelScheduledPlanChange();
      setToast({ msg: result.message || "The scheduled plan change was cancelled.", type: "success" });
      fetchAll();
    } catch (err) {
      setToast({ msg: err.response?.data?.detail || err.message || "Could not cancel the scheduled change.", type: "error" });
    } finally {
      setBillingActionLoading(false);
    }
  };

  const handleCancel = async () => {
    if (!window.confirm("Cancel this subscription at the end of the current billing period?")) return;
    setBillingActionLoading(true);
    try {
      const result = await cancelMySubscription();
      setToast({ msg: result.message || "Cancellation scheduled.", type: "success" });
      fetchAll();
    } catch (err) {
      setToast({ msg: err.message || "Could not schedule cancellation.", type: "error" });
    } finally {
      setBillingActionLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="sub-page">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="grain" />
        <div className="page">
          <div className="glass" style={{ padding: 60, textAlign: "center" }}>
            <div style={{ color: "var(--ink-faint)" }}>Loading subscription details...</div>
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="sub-page">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="grain" />
        <div className="page">
          <div className="banner">
            <div className="banner-icon">!</div>
            <div className="banner-text">
              <b>Unable to load subscription details. Please try again.</b>
            </div>
            <button className="btn btn-ghost" onClick={fetchAll}>
              <RefreshCw className="w-3.5 h-3.5" /> Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const hasSubscription = !!subscription;
  const isCancelled = subscription?.status === "CANCELLED";

  // The server resolves the plan (by code, not by joining on plan_version_id,
  // which stopped matching after the plan-version migration).
  const currentPlan = hasSubscription
    ? plans.find((p) => p.code === planInfo.planCode)
      || plans.find((p) => p.plan_version_id === subscription.plan_version_id)
      || null
    : null;
  // Enterprise has no published plan version — its signed contract is the plan.
  const isEnterprise = subscription?.billing_authority === "ENTERPRISE_ORDER_FORM";
  const currentPlanCode = planInfo.planCode || currentPlan?.code || (isEnterprise ? "ENTERPRISE" : null);
  const currentPlanName = planInfo.planName || currentPlan?.name || (isEnterprise ? "Enterprise" : currentPlanCode);
  const currentPrice = formatPrice(planInfo.monthlyPrice ?? currentPlan?.monthly_price_usd);
  const daysLeft = daysUntil(subscription?.current_period_end);
  const isTrial = subscription?.status === "TRIALING";
  const cancelScheduled = !!subscription?.cancel_requested_at;
  const periodEnd = formatDate(subscription?.current_period_end);
  // Only a Stripe-billed subscription has a card to manage or a Stripe
  // subscription to cancel (the cancel endpoint 404s without one).
  const hasStripe = !!subscription?.stripe_subscription_id;
  // No-card evaluation vs. a chosen paid plan whose first charge is deferred.
  const isEvaluation = isTrial && !hasStripe;
  const isDeferredStart = isTrial && hasStripe;
  // Effective plan = what the org has now (Core during a trial or an unpaid
  // sign-up); scheduled plan = what starts at the first successful charge.
  const commercial = planInfo.commercial || null;
  const scheduledPlan = commercial?.scheduled_plan || null;
  // Server-decided (billing/plan_change.py): the page only shows what it says; the API enforces it again on every call.
  const planChange = commercial?.plan_change || {};
  const planChangeBlocked = planChange.allowed === false;
  const scheduledChange = planChange.scheduled_change || null;       // a downgrade waiting for the period end (paying orgs)
  const pendingUpgrade = planChange.pending_upgrade || null;         // an upgrade invoiced but not paid yet
  // Usage vs plan limits (billing/plan_limits.py). Over a limit while the mode is Warn: a notice, nothing is blocked.
  const planLimits = commercial?.plan_limits || [];
  const usageRows = planLimits.filter((l) => l.kind === "limit" && (l.key === "max_schedules" || l.key === "payroll_runs" || l.key === "max_entities" || l.key === "max_billable_worker_months"));
  const overWarn = planLimits.filter((l) => l.over_limit && l.mode === "warn");
  const isIncomplete = subscription?.status === "INCOMPLETE";
  const preCharge = isTrial || isIncomplete;
  const scheduledStarts = formatDate(commercial?.next_charge_date || commercial?.trial_end);
  const scheduledPrice = formatPrice(commercial?.scheduled_price ?? scheduledPlan?.monthly_price);
  const currentRank = PLAN_ORDER.indexOf(currentPlanCode);
  const hasHigherPlan = plans.some((p) => PLAN_ORDER.indexOf(p.code) > currentRank);
  const showPlanActions = isEvaluation || hasHigherPlan || hasStripe;
  // A null country limit means unlimited, so it stays in the list.
  // null is "on" for a feature and "unlimited" for a limit, so it is listed.
  const entitlementList = Object.entries(entitlements).filter(
    ([key, val]) => isCustomerVisibleFeature(key) && val !== undefined && val !== 0
  );

  return (
    <div className="sub-page">
      <style>{styles}</style>
      <div className="orb orb-1" />
      <div className="orb orb-2" />
      <div className="grain" />

      <div className="page">
        {/* Hero */}
        <div className="hero rise" style={{ animationDelay: ".05s" }}>
          <div>
            <h1 className="title">Subscription</h1>
            <p className="subtitle">
              {hasSubscription
                ? "Manage your plan, billing, and Stripe subscription."
                : "No active subscription. Choose a plan to get started."}
            </p>
          </div>
          <div className="head-actions">
            {canManage && (
              <>
                <button className="btn btn-ghost" onClick={handleBillingPortal} disabled={billingActionLoading || !hasStripe}
                  title={hasStripe ? undefined : "Available once a plan is paid for by card"}>
                  <CreditCard className="w-3.5 h-3.5" /> Manage Payment Method
                </button>
                <button className="btn btn-ghost" onClick={() => navigate("/billing/plans")}>
                  <ExternalLink className="w-3.5 h-3.5" /> View All Plans
                </button>
              </>
          )}
          </div>
        </div>

        {canManage && pendingUpgrade && (
          <div className="banner" data-testid="pending-upgrade-banner">
            <div className="banner-icon">!</div>
            <div className="banner-text">
              <b>Payment needed to complete upgrade</b>
              <span> to {pendingUpgrade.plan_name || pendingUpgrade.plan_code}. You stay on your current plan until the payment succeeds.</span>
            </div>
            {pendingUpgrade.payment_url && (
              <a className="btn btn-primary" href={pendingUpgrade.payment_url} target="_blank" rel="noopener noreferrer">
                <CreditCard className="w-3.5 h-3.5" /> Pay now
              </a>
            )}
            <button className="btn btn-ghost" onClick={handleBillingPortal} disabled={billingActionLoading}>Update card</button>
          </div>
        )}
        {canManage && notice && !pendingUpgrade && (
          <div className="banner" data-testid="plan-change-notice">
            <div className="banner-icon">!</div>
            <div className="banner-text"><b>{notice.kind === "card" ? "Add a card first" : "Payment needed to complete upgrade"}</b><span> {notice.message}</span></div>
            {notice.url && (
              <a className="btn btn-primary" href={notice.url} target="_blank" rel="noopener noreferrer">
                <CreditCard className="w-3.5 h-3.5" /> {notice.kind === "card" ? "Add card" : "Pay now"}
              </a>
            )}
            <button className="btn btn-ghost" onClick={() => setNotice(null)}>Dismiss</button>
          </div>
        )}
        {scheduledChange && (
          <div className="banner" data-testid="scheduled-change-banner">
            <div className="banner-icon"><Calendar size={14} /></div>
            <div className="banner-text">
              <b>Changes to {scheduledChange.plan_name || scheduledChange.plan_code} on {formatDate(scheduledChange.effective_on)}</b>
              <span> Your current plan and features stay until then.</span>
            </div>
            {canManage && (
              <button className="btn btn-ghost" onClick={handleCancelScheduledChange} disabled={billingActionLoading}>
                Cancel scheduled change
              </button>
            )}
          </div>
        )}
        {overWarn.length > 0 && (
          <div className="banner" data-testid="plan-limit-warning">
            <div className="banner-icon">!</div>
            <div className="banner-text">
              <b>You are over your plan&apos;s limit for {overWarn.map((l) => l.label.toLowerCase()).join(", ")}.</b>
              <span> Nothing is blocked right now, but this will need an upgrade{overWarn.some((l) => l.contract) ? " (contact us to change your contract)" : ""}.</span>
            </div>
          </div>
        )}
        {usageRows.length > 0 && (
          <div className="banner" data-testid="plan-usage">
            <div className="banner-icon">i</div>
            <div className="banner-text">
              <b>Plan usage</b>
              <ul style={{ margin: "4px 0 0 16px", listStyle: "disc" }}>
                {usageRows.map((l) => (<li key={l.key} style={l.over_limit ? { color: "var(--error)", fontWeight: 600 } : undefined}>{usageText(l)}{l.over_limit ? " ⚠" : ""}</li>))}
              </ul>
            </div>
          </div>
        )}
        {planChangeBlocked && (
          <div className="banner" data-testid="plan-change-blocked">
            <div className="banner-icon">i</div>
            <div className="banner-text"><b>{planChange.reason}</b></div>
          </div>
        )}

        {/* Current Subscription Status */}
        {hasSubscription ? (
          <>
            {/* Status + Period Stats */}
            <div className="stat-strip rise" style={{ animationDelay: ".1s" }}>
              <StatTile
                glowColor="var(--accent)"
                label="Status"
                value={<StatusPill status={subscription.status} />}
                sub="Current subscription status"
              />
              <StatTile
                glowColor="var(--success)"
                label={isEvaluation ? "Trial Days Left" : isDeferredStart ? "Days Until First Charge" : "Days Remaining"}
                value={daysLeft !== null ? Math.max(0, daysLeft) : "—"}
                sub={
                  !subscription.current_period_end ? "No end date"
                    : isEvaluation ? `Trial ends ${periodEnd}`
                    : isDeferredStart ? `First charge on ${periodEnd}`
                    : cancelScheduled ? `Plan ends ${periodEnd}`
                    : hasStripe ? `Renews ${periodEnd}`
                    : `Until ${periodEnd}`
                }
              />
              <StatTile
                glowColor="var(--amber)"
                label="Billing"
                value={billingLabel(subscription)}
                sub={isEvaluation ? "No card needed during the evaluation"
                  : isDeferredStart ? `Nothing is charged until ${periodEnd}`
                  : hasStripe ? "Charged to your card" : "How this plan is billed"}
              />
            </div>

            {/* Plan Details Card */}
            <div className="glass plan-card rise" style={{ animationDelay: ".15s", marginBottom: 16 }}>
              <div className="panel-head" style={{ borderBottom: "none", paddingBottom: 0 }}>
                <div className="panel-icon icon-violet">
                  <CreditCard size={16} />
                </div>
                <div>
                  <p className="panel-title">Current Plan</p>
                  <p className="panel-sub">
                    {isTrial ? "What you have during your free trial"
                      : isIncomplete ? "What you have until your first payment goes through"
                      : "Your active subscription details"}
                  </p>
                </div>
              </div>

              <div style={{ padding: "0 24px 24px" }}>
                <div className="plan-badge">
                  <Zap size={12} />
                  {isTrial ? `Free trial · ${currentPlanCode || "Core"}`
                    : isIncomplete ? "Payment pending"
                    : `${currentPlanCode || "Unknown"} Plan`}
                </div>
                <h2 className="plan-name">{currentPlanName || "No Plan"}</h2>
                <p className="plan-price">
                  {isEnterprise ? "Per contract" : preCharge ? (
                    <>
                      $0<span>{isTrial ? " during your trial" : " until your first payment"}</span>
                    </>
                  ) : (
                    <>
                      {currentPrice || "—"}
                      {currentPrice && currentPrice !== "Free" ? <span>/month</span> : null}
                    </>
                  )}
                </p>
                <p className="plan-period">
                  {subscription.current_period_start && subscription.current_period_end
                    ? `${isTrial ? "Trial period" : "Billing period"}: ${formatDate(subscription.current_period_start)} — ${
                      formatDate(subscription.current_period_end)}`
                    : "Billing period details unavailable"}
                </p>
                {isEvaluation && !scheduledPlan && (
                  <p className="plan-period">No card needed. Choose a plan before {periodEnd} to keep running payroll.</p>
                )}
                {isIncomplete && (
                  <p className="plan-period">
                    Your first payment has not gone through yet, so you have Core features for now. Update your
                    payment method to start your plan.
                  </p>
                )}
                {cancelScheduled && (
                  <p className="plan-period">Cancellation scheduled: this plan ends on {periodEnd}.</p>
                )}
              </div>

              {/* Feature Grid */}
              {entitlementList.length > 0 && (
                <div className="feature-grid">
                  {entitlementList.slice(0, 8).map(([key, val]) => (
                    <div key={key} className="feature-item">
                      <div className="icon">
                        <CheckCircle size={14} />
                      </div>
                      <span>{formatPlanFeature(key, val)}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {scheduledPlan && (
              <div className="glass plan-card rise" style={{ animationDelay: ".17s", marginBottom: 16 }}>
                <div className="panel-head" style={{ borderBottom: "none", paddingBottom: 0 }}>
                  <div className="panel-icon icon-amber">
                    <Calendar size={16} />
                  </div>
                  <div>
                    <p className="panel-title">Scheduled Plan</p>
                    <p className="panel-sub" data-testid="scheduled-label">
                      {`Scheduled: ${scheduledPlan.name || scheduledPlan.code} – starts after payment`}
                    </p>
                  </div>
                </div>
                <div style={{ padding: "0 24px 24px" }}>
                  <div className="plan-badge">
                    <Zap size={12} />
                    {`${scheduledPlan.code} Plan`}
                  </div>
                  <h2 className="plan-name">{scheduledPlan.name || scheduledPlan.code}</h2>
                  <p className="plan-price">
                    {scheduledPrice || "—"}
                    {scheduledPrice && scheduledPrice !== "Free"
                      ? <span>/month{commercial?.currency ? ` · ${commercial.currency}` : ""}</span>
                      : null}
                  </p>
                  <p className="plan-period">
                    {hasStripe
                      ? `Your card is on file. ${scheduledPlan.name || scheduledPlan.code} starts on ${scheduledStarts}, when the first charge of ${scheduledPrice || "the plan price"} is taken.`
                      : isIncomplete
                        ? `${scheduledPlan.name || scheduledPlan.code} starts as soon as your first payment succeeds.`
                        : `Add a card before ${scheduledStarts} to start ${scheduledPlan.name || scheduledPlan.code} when your trial ends.`}
                  </p>
                  {commercial?.scheduled_plan_inferred && (
                    <p className="plan-period">Based on the plan you chose when you signed up.</p>
                  )}
                </div>
              </div>
            )}

            {countryUsage && (
              <CountryUsagePanel
                usage={countryUsage}
                onManageCountries={() => navigate(COMPLIANCE_COUNTRIES_ROUTE, { state: COMPLIANCE_COUNTRIES_STATE })}
                onViewPlans={() => navigate("/billing/plans")}
              />
            )}

            {/* Subscription Details Grid */}
            <div className="grid rise" style={{ animationDelay: ".2s" }}>
              <div className="glass">
                <div className="panel-head">
                  <div className="panel-icon icon-amber">
                    <Calendar size={16} />
                  </div>
                  <div>
                    <p className="panel-title">Billing Details</p>
                    <p className="panel-sub">Subscription timeline and identifiers</p>
                  </div>
                </div>
                <div className="rows">
                  <DetailRow label="Subscription ID" value={`#${subscription.id}`} mono />
                  <DetailRow label="Organization ID" value={subscription.organization_id} mono />
                  <DetailRow label="Status" value={subscription.status} />
                  <DetailRow label="Billing Authority" value={subscription.billing_authority} />
                  <DetailRow label="Period Start" value={formatDate(subscription.current_period_start)} mono />
                  <DetailRow label="Period End" value={formatDate(subscription.current_period_end)} mono />
                </div>
              </div>

              <div className="glass">
                <div className="panel-head">
                  <div className="panel-icon icon-success">
                    <ShieldCheck size={16} />
                  </div>
                  <div>
                    <p className="panel-title">Stripe Integration</p>
                    <p className="panel-sub">Payment processor details</p>
                  </div>
                </div>
                <div className="rows">
                  <DetailRow
                    label="Stripe Subscription"
                    value={subscription.stripe_subscription_id || "—"}
                    mono
                  />
                  <DetailRow label="Plan Version ID" value={subscription.plan_version_id} mono />
                  <DetailRow label="Created" value={formatDate(subscription.created_at)} mono />
                  <DetailRow label="Last Updated" value={formatDate(subscription.updated_at)} mono />
                </div>
              </div>
            </div>

            {/* Invoices — Step 3 (download / resend for org admins) */}
            <InvoicesPanel canManage={canManage} onEmailSent={() => setEmailLogKey((k) => k + 1)} />
            <DocumentsPanel canManage={canManage} />
            {canManage && <EmailLogPanel refreshKey={emailLogKey} />}

            {/* Upgrade CTA — org_admin only */}
            {canManage && !isCancelled && showPlanActions && (
              <div className="glass rise" style={{ animationDelay: ".25s", marginBottom: 16 }}>
                <div className="panel-head">
                  <div className="panel-icon icon-amber">
                    <ArrowRight size={16} />
                  </div>
                  <div>
                    <p className="panel-title">{isEvaluation ? "Keep payroll running" : hasHigherPlan ? "Need more power?" : "Manage your plan"}</p>
                    <p className="panel-sub">
                      {isEvaluation
                        ? "Choose a plan before your evaluation ends"
                        : hasHigherPlan
                          ? "Upgrade your plan for more countries, entities and features"
                          : "You're on our highest self-service plan"}
                    </p>
                  </div>
                </div>
                <div style={{ padding: "16px 24px 20px" }}>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                    {(isEvaluation || hasHigherPlan) && (
                      <button className="btn btn-primary" onClick={() => navigate("/billing/plans")}>
                        <Zap className="w-3.5 h-3.5" /> {isEvaluation ? "Choose a Plan" : "Upgrade Plan"}
                      </button>
                    )}
                    {hasStripe && (
                      <button className="btn btn-danger" onClick={handleCancel} disabled={billingActionLoading || cancelScheduled}>
                        <X className="w-3.5 h-3.5" />
                        {cancelScheduled ? "Cancellation Scheduled" : "Cancel Subscription"}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Read-only note for non-org-admins */}
            {!canManage && !isCancelled && (
              <div className="glass rise" style={{ animationDelay: ".25s", marginBottom: 16 }}>
                <div className="panel-head">
                  <div className="panel-icon icon-amber">
                    <ArrowRight size={16} />
                  </div>
                  <div>
                    <p className="panel-title">View only</p>
                    <p className="panel-sub">Only your organization admin can change plans</p>
                  </div>
                </div>
              </div>
            )}
          </>
        ) : (
          /* No Subscription — Empty State */
          <div className="glass rise" style={{ animationDelay: ".1s", marginBottom: 16 }}>
            <div className="empty-state">
              <div className="icon-wrap">
                <CreditCard size={28} />
              </div>
              <h3>No Active Subscription</h3>
              <p>
                You don&apos;t have an active subscription yet. Choose a plan to unlock
                full payroll features for your organization.
              </p>
              {canManage ? (
                <button className="btn btn-primary" onClick={() => navigate("/billing/plans")}>
                  <Zap className="w-3.5 h-3.5" /> Choose a Plan
                </button>
              ) : (
                <p style={{ fontSize: 13, color: "var(--ink-faint)" }}>
                  Your organization admin can set up a plan for you.
                </p>
              )}
            </div>
          </div>
        )}

        {/* Available Plans Preview */}
        {plans.length > 0 && (
          <div className="glass rise" style={{ animationDelay: ".3s" }}>
            <div className="panel-head">
              <div className="panel-icon icon-violet">
                <Package size={16} />
              </div>
              <div>
                <p className="panel-title">Available Plans</p>
                <p className="panel-sub">{plans.length} plan{plans.length === 1 ? "" : "s"} available</p>
              </div>
            </div>
            <div className="plans-grid">
              {plans.map((plan) => {
                // During a no-card evaluation nothing is "current" yet: the
                // evaluated plan stays choosable (it used to be marked
                // "Current Plan" with no button, so it couldn't be bought).
                const isCurrent = !isEvaluation && plan.code === currentPlanCode;
                const isEvaluated = isEvaluation && plan.code === currentPlanCode;
                const isSelected = (preCharge && plan.code === scheduledPlan?.code)
                  || (!!scheduledChange && plan.code === scheduledChange.plan_code);
                const Icon = PLAN_ICONS[plan.code] || Package;
                const isLoading = checkoutLoading === plan.code;

                return (
                  <div
                    key={plan.plan_id}
                    className={`plan-option ${isCurrent ? "current" : ""}`}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div
                        style={{
                          width: 32,
                          height: 32,
                          borderRadius: 8,
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                          background: isCurrent ? "var(--success-soft)" : "var(--accent-soft)",
                          color: isCurrent ? "var(--success)" : "var(--accent)",
                        }}
                      >
                        <Icon size={16} />
                      </div>
                      <div>
                        <div className="plan-opt-name">{plan.name || plan.code}</div>
                        {(isCurrent || isEvaluated || isSelected) && (
                          <span style={{ fontSize: 10, fontWeight: 700, color: "var(--success)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
                            {isCurrent ? "Current Plan" : isSelected ? "Scheduled" : "In trial"}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="plan-opt-price">
                      {getPriceLabel(plan)}
                      {getPriceLabel(plan).startsWith("$") ? <span>/mo{isEvaluation ? " after trial" : ""}</span> : null}
                    </div>
                    <div className="plan-opt-features">
                      {(() => {
                        const flags = plan.entitlement_flags || {};
                        const list = Array.isArray(flags)
                          ? flags
                          : Object.entries(flags).map(([feature_key, limit_value]) => ({ feature_key, limit_value }));
                        return list
                          .filter((f) => f.limit_value !== 0 && isCustomerVisibleFeature(f.feature_key))
                          .slice(0, 3)
                          .map((f) => formatPlanFeature(f.feature_key, f.limit_value))
                          .join(" · ") || "Contact us for details";
                      })()}
                    </div>
                    {canManage && !isCurrent && planChangeBlocked && (
                      <p style={{ fontSize: 12, color: "var(--ink-faint)", marginTop: 8 }}>{planChange.reason}</p>
                    )}
                    {canManage && !isCurrent && !planChangeBlocked && (
                      <button
                        className="btn btn-primary"
                        style={{ width: "100%", marginTop: 8, padding: "10px 16px" }}
                        onClick={() => handleUpgrade(plan)}
                        disabled={checkoutLoading !== null}
                      >
                        {isLoading ? (
                          <>
                            <Loader2 size={14} className="animate-spin" />
                            Redirecting...
                          </>
                        ) : (
                          <>
                            Choose {plan.name || plan.code}
                            <ArrowRight size={14} />
                          </>
                        )}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
            {!plans.some((p) => p.code === "ENTERPRISE") && (
              <p style={{ padding: "0 24px 20px", fontSize: 13, color: "var(--ink-faint)" }}>
                Need more than 10 countries or a custom contract? Enterprise is priced per contract —{" "}
                <button
                  type="button"
                  onClick={() => setContactSalesOpen(true)}
                  style={{ color: "var(--accent)", fontWeight: 600, background: "none", border: "none", padding: 0, cursor: "pointer", textDecoration: "underline", font: "inherit" }}
                >
                  contact sales
                </button>
                .
              </p>
            )}
          </div>
        )}
      </div>

      {contactSalesOpen && <ContactSalesDialog onClose={() => setContactSalesOpen(false)} />}

      {pendingChange && (
        <PlanChangeCountryDialog
          impact={pendingChange.impact}
          planName={pendingChange.planName}
          acknowledged={acknowledged}
          onAcknowledgedChange={setAcknowledged}
          busy={checkoutLoading === pendingChange.planCode}
          onClose={() => setPendingChange(null)}
          onConfirm={() =>
            startCheckout(pendingChange.planCode, pendingChange.planName, impactPausesCountries(pendingChange.impact))
          }
        />
      )}

      {toast.msg && (
        <div className={`toast ${toast.type === "success" ? "toast-success" : "toast-danger"}`}>
          {toast.type === "success" ? <CheckCircle className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
          {toast.msg}
          <button onClick={() => setToast({ msg: null })}><X className="w-3.5 h-3.5" /></button>
        </div>
      )}
    </div>
  );
}
