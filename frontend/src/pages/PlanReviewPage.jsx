import { useEffect, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Loader2, Sparkles } from "lucide-react";
import { apiFetch } from "../api/client";
import LandingHeader from "../landing/LandingHeader";
import Footer from "../landing/Footer";
import { PlanCapabilityRow, planCardStyle, badgeStyle } from "../components/billing/PlanCard";
import { getPlanChangeImpact } from "../service/billingService";
import PlanChangeCountryNotice from "../components/billing/PlanChangeCountryNotice";
import { getCountryPauseImpact, impactPausesCountries } from "../utils/planLimits";

// Reached immediately after registration succeeds (RegisterPage.jsx has
// already created the account and logged the browser in by the time it
// navigates here). Two explicit paths, never mixed:
//   "Continue to Payment" -> POST /billing/checkout: a paid sign-up, charged
//                            now, on the chosen plan from day one.
//   "Start free trial"    -> POST /billing/start-trial: 30 days on Core, the
//                            chosen plan scheduled for when a card is added.
export default function PlanReviewPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const { planCode, plan } = location.state || {};

  // Which button is in flight, if any — kept separate per-action so the two
  // buttons don't fight over one shared "submitting" flag.
  const [submittingAction, setSubmittingAction] = useState(null); // null | "pay" | "trial"
  const [error, setError] = useState(null);
  // What this plan does to the org's countries (the account is already
  // logged in here). Usually nothing for a brand-new org, but a plan below
  // the countries already set up must be acknowledged before checkout.
  const [countryImpact, setCountryImpact] = useState(null);
  const [countryPauseAcknowledged, setCountryPauseAcknowledged] = useState(false);

  useEffect(() => {
    if (!planCode) return undefined;
    let cancelled = false;
    getPlanChangeImpact(planCode)
      .then((impact) => { if (!cancelled) setCountryImpact(impact); })
      .catch(() => {}); // best effort — checkout's own 409 still guards a pause
    return () => { cancelled = true; };
  }, [planCode]);

  // A direct URL visit or a refresh that lost route state has no plan to
  // review — bounce back to plan selection rather than rendering a broken
  // page against undefined plan data.
  if (!planCode || !plan) {
    return <Navigate to="/register" replace />;
  }

  const isPaidPlan = plan.priceLabel !== "Free";

  // Trial is offered on Core and Professional, not Business — Business
  // buyers pay directly. Every trial runs on Core; the plan reviewed here
  // becomes the scheduled plan.
  const trialAvailable = planCode === "PROFESSIONAL" || planCode === "CORE";

  const busy = submittingAction !== null;
  const pausesCountries = impactPausesCountries(countryImpact);
  const payBlocked = pausesCountries && !countryPauseAcknowledged;

  async function handlePay() {
    setError(null);
    setSubmittingAction("pay");
    try {
      const body = { plan_code: planCode, acknowledge_country_pause: pausesCountries && countryPauseAcknowledged };
      const result = await apiFetch("/api/billing/checkout", {
        method: "POST",
        body,
      });
      if (result?.plan_changed) {
        navigate("/organization-admin/subscription", {
          replace: true,
          state: { planChangedMessage: result.message },
        });
        return;
      }
      window.location.href = result.checkout_url;
    } catch (err) {
      // An unacknowledged plan that pauses countries — show the warning and
      // confirmation checkbox rather than the raw 409 message.
      const impact = getCountryPauseImpact(err);
      if (impact) {
        setCountryImpact(impact);
        setCountryPauseAcknowledged(false);
      } else {
        setError(err.message || "Could not start checkout. Please try again.");
      }
      setSubmittingAction(null);
    }
  }

  async function handleStartTrial() {
    setError(null);
    setSubmittingAction("trial");
    try {
      // The trial runs on Core; the plan being reviewed is scheduled.
      await apiFetch("/api/billing/start-trial", { method: "POST", body: { plan_code: planCode } });
      navigate("/payroll");
    } catch (err) {
      setError(err.message || "Could not start your trial. Please try again.");
      setSubmittingAction(null);
    }
  }

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        flexDirection: "column",
        background: "linear-gradient(135deg, #eef6fb 0%, #ffffff 50%, #eef6fb 100%)",
        fontFamily: "'Inter', -apple-system, BlinkMacSystemFont, sans-serif",
      }}
    >
      <LandingHeader />
      <div
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          padding: "40px 24px",
        }}
      >
        <div style={{ width: "100%", maxWidth: "480px" }}>
          <div style={{ textAlign: "center", marginBottom: "24px" }}>
            <h1 style={{ fontSize: "26px", fontWeight: "800", color: "#111827", margin: "0 0 8px 0", letterSpacing: "-0.5px" }}>
              Review your plan
            </h1>
            <p style={{ fontSize: "14px", color: "#6B7280", margin: 0 }}>
              Confirm what you&apos;re signing up for before we take you to secure checkout.
            </p>
          </div>

          <div style={planCardStyle(plan.recommended)}>
            {plan.recommended && (
              <div style={badgeStyle}>
                <Sparkles size={11} style={{ display: "inline", marginRight: 4, marginBottom: -1 }} />
                Recommended plan
              </div>
            )}
            <div>
              <div style={{ fontSize: "18px", fontWeight: "700", color: "#111827" }}>{plan.name}</div>
              <div style={{ fontSize: "22px", fontWeight: "800", color: "#087CC1", marginTop: 2 }}>{plan.priceLabel}</div>
              {plan.tagline && (
                <p style={{ fontSize: "12px", color: "#6B7280", marginTop: 6 }}>{plan.tagline}</p>
              )}
            </div>
            <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: "6px" }}>
              {plan.capabilities.map(([label, on]) => (
                <PlanCapabilityRow key={label} label={label} on={on} />
              ))}
            </ul>
            {plan.scale.length > 0 && (
              <ul
                style={{
                  listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: "4px",
                  borderTop: "1px solid #F3F4F6", paddingTop: "10px",
                }}
              >
                {plan.scale.map((s) => (
                  <li key={s} style={{ fontSize: "12px", color: "#4B5563", fontWeight: 500 }}>{s}</li>
                ))}
              </ul>
            )}
          </div>

          <div style={{ marginTop: 16, padding: "12px 14px", borderRadius: 10, background: "#F0F7FC",
            border: "1px solid #CFE6F5", fontSize: "12.5px", color: "#374151", lineHeight: 1.55 }}>
            <p style={{ margin: 0 }}>
              <b>Continue to Payment:</b>{" "}
              {isPaidPlan
                ? `you're charged ${plan.priceLabel} today and the ${plan.name} plan starts right away.`
                : `the ${plan.name} plan starts right away.`}
            </p>
            {trialAvailable && (
              <p style={{ margin: "6px 0 0 0" }}>
                <b>Free trial:</b> 30 days on Core features, no card needed. {plan.name} starts when you add a
                card and the trial ends — that is your first charge.
              </p>
            )}
          </div>

          <PlanChangeCountryNotice
            impact={countryImpact}
            planName={plan.name}
            acknowledged={countryPauseAcknowledged}
            onAcknowledgedChange={setCountryPauseAcknowledged}
            className="mt-4"
          />

          {error && (
            <p style={{ fontSize: "13px", color: "#DC2626", margin: "16px 0 0 0", textAlign: "center" }}>{error}</p>
          )}

          <div style={{ marginTop: 20, display: "flex", flexDirection: "column", gap: "10px" }}>
            <button
              type="button"
              disabled={busy || payBlocked}
              onClick={handlePay}
              style={{
                padding: "13px", borderRadius: "10px", border: "none", fontSize: "15px", fontWeight: "700",
                color: "white", cursor: busy || payBlocked ? "not-allowed" : "pointer",
                background: busy || payBlocked ? "#7EC1E0" : "linear-gradient(135deg, #087CC1, #1596D1)",
                display: "flex", alignItems: "center", justifyContent: "center", gap: 8,
              }}
            >
              {submittingAction === "pay" && <Loader2 size={16} style={{ animation: "spin 1s linear infinite" }} />}
              {submittingAction === "pay" ? "Starting checkout…" : "Continue to Payment"}
            </button>

            {trialAvailable && (
              <button
                type="button"
                disabled={busy}
                onClick={handleStartTrial}
                style={{
                  padding: "13px", borderRadius: "10px", border: "1.5px solid #087CC1", fontSize: "15px", fontWeight: "700",
                  color: busy ? "#7EC1E0" : "#087CC1", background: "white", cursor: busy ? "not-allowed" : "pointer",
                  display: "flex", alignItems: "center", justifyContent: "center", gap: 8,
                }}
              >
                {submittingAction === "trial" && <Loader2 size={16} style={{ animation: "spin 1s linear infinite" }} />}
                {submittingAction === "trial" ? "Starting your trial…" : "Start 30-day free trial — no card required"}
              </button>
            )}

            <button
              type="button"
              disabled={busy}
              onClick={() => navigate("/billing/plans")}
              style={{
                padding: "8px", borderRadius: "10px", border: "none", fontSize: "13px",
                fontWeight: "600", color: "#6B7280", background: "transparent", cursor: busy ? "not-allowed" : "pointer",
              }}
            >
              Go to plan selection instead
            </button>
          </div>
        </div>
      </div>
      <Footer />
    </div>
  );
}
