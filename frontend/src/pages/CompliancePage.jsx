import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { Globe2, ChevronRight, Eye, FileText, ShieldCheck, Zap, Palmtree, Activity, PauseCircle } from "lucide-react";
import { getComplianceJurisdictions, getCompliancePolicies, getPackWindows } from "../service/superAdminService";
import { COUNTRY_CODE_TO_ROUTE } from "./JurisdictionCompliance";
import CountryFlag from "../components/jurisdiction/CountryFlag";

// Super Admin > Compliance — Jurisdiction Compliance entry point
// -----------------------------------------------------------------
// This used to be a single ~1300-line file managing every country's tax/
// policy packs directly. That pack-management UI now lives in
// components/jurisdiction/JurisdictionLayout.jsx, reused by six per-country
// pages under pages/JurisdictionCompliance/ (INCompliancePage.jsx, etc.).
// This file is now just the landing/router layer: pick a country, go to
// its dedicated page. The country list itself stays real and
// backend-driven (getComplianceJurisdictions — same call every one of
// those pages already makes for its own state picker) — nothing here is a
// hardcoded jurisdiction list.
export default function CompliancePage() {
  const [jurisdictions, setJurisdictions] = useState([]);
  const [taxPacks, setTaxPacks] = useState(null);
  const [loading, setLoading] = useState(true);
  // Countries whose pack window needs action (blocked, successor needed, gap, ...), shown on the Pack Health button.
  const [packAlerts, setPackAlerts] = useState(null);

  useEffect(() => {
    getComplianceJurisdictions()
      .then(setJurisdictions)
      .finally(() => setLoading(false));
    // Country-level tax packs of every jurisdiction (the list returns each
    // pack's Active version when it has one) - drives the status badges.
    getCompliancePolicies({ packType: "tax" })
      .then((rows) => setTaxPacks((rows || []).filter((p) => !p.jurisdictionState)))
      .catch(() => setTaxPacks(null));
    getPackWindows()
      .then((d) => setPackAlerts((d?.packs || []).filter((w) => w.status !== "OK" && w.status !== "NO_END_DATE").length))
      .catch(() => setPackAlerts(null));
  }, []);

  function packStatus(code) {
    if (!taxPacks) return null;
    const own = taxPacks.filter((p) => p.jurisdictionCountry === code);
    if (own.some((p) => p.status === "Active")) return { tone: "bg-success/10 text-success", text: "Active tax pack" };
    if (own.length) return { tone: "bg-warning/10 text-warning", text: `No Active pack (${own.map((p) => p.status).join(", ")})` };
    return { tone: "bg-surface-muted text-foreground-muted", text: "No tax pack" };
  }

  const unmapped = jurisdictions.filter((j) => !COUNTRY_CODE_TO_ROUTE[j.code]);

  return (
    <div>
      <div className="mb-6 flex items-start justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold text-foreground">Compliance</h1>
          <p className="text-sm text-foreground-muted mt-0.5">
            Select a jurisdiction to manage its tax and policy packs — versions, canonical rates/slabs, organization assignment, and audit history.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/super-admin/compliance/caribbean"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
          >
            <Palmtree size={14} /> Caribbean
          </Link>
          <Link
            to="/super-admin/compliance/engine-defaults"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
          >
            <Eye size={14} /> View Engine Fallback Defaults
          </Link>
          <Link
            to="/super-admin/compliance/rti-forms"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
          >
            <FileText size={14} /> RTI & Statutory Forms
          </Link>
          <Link
            to="/super-admin/compliance/test-certification"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
          >
            <ShieldCheck size={14} /> Test Certification
          </Link>
          <Link
            to="/super-admin/compliance/hotfix-activations"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
          >
            <Zap size={14} /> Hotfix Activations
          </Link>
          <Link
            to="/super-admin/compliance/pack-health"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
            aria-label={packAlerts ? `Pack Health: ${packAlerts} countries need action` : "Pack Health"}
          >
            <Activity size={14} aria-hidden="true" /> Pack Health
            {packAlerts > 0 && (
              <span className="rounded-full bg-warning/15 px-1.5 text-[11px] font-bold text-warning">{packAlerts}</span>
            )}
          </Link>
          <Link
            to="/super-admin/compliance/jurisdiction-status"
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-2 text-xs font-semibold text-foreground-secondary hover:border-primary/40 hover:text-primary transition-colors"
          >
            <PauseCircle size={14} aria-hidden="true" /> Jurisdiction Status
          </Link>
        </div>
      </div>


      {loading ? (
        <p className="py-12 text-center text-sm text-foreground-disabled">Loading…</p>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {unmapped.map((j) => (
            <div
              key={j.code}
              className="flex items-center gap-3 rounded-xl border border-dashed border-border bg-surface-muted p-5"
            >
              <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-surface">
                <CountryFlag code={j.code} name={j.name} size="lg" fallback={<Globe2 size={18} className="text-foreground-disabled" />} />
              </div>
              <div>
                <p className="text-sm font-bold text-foreground-muted">{j.name}</p>
                <p className="text-xs text-foreground-disabled">No Compliance workspace yet</p>
              </div>
            </div>
          ))}
          {jurisdictions.map((j) => {
            const slug = COUNTRY_CODE_TO_ROUTE[j.code];
            if (!slug) return null;
            return (
              <Link
                key={j.code}
                to={`/super-admin/compliance/${slug}`}
                className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface p-5 hover:border-primary/40 hover:bg-primary/5 transition-colors"
              >
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10">
                    <CountryFlag code={j.code} name={j.name} size="lg" fallback={<Globe2 size={18} className="text-primary" />} />
                  </div>
                  <div>
                    <p className="text-sm font-bold text-foreground">{j.name}</p>
                    <p className="text-xs text-foreground-muted">
                      {j.states?.length ? `${j.states.length} jurisdiction${j.states.length === 1 ? "" : "s"} configured` : "Country-level only"}
                    </p>
                    {packStatus(j.code) && (
                      <span className={`mt-1 inline-block rounded-full px-2 py-0.5 text-[11px] font-semibold ${packStatus(j.code).tone}`}>
                        {packStatus(j.code).text}
                      </span>
                    )}
                  </div>
                </div>
                <ChevronRight size={16} className="text-foreground-disabled" />
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
