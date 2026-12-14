import { useState, useEffect } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { Shield, Lock, Info } from "lucide-react";
import { useToast } from "../ToastContext";
import ComplianceForm from "./ComplianceForm";
import PackMetadataPanel from "./PackMetadataPanel";
import ContributionRatesTable from "./ContributionRatesTable";
import TaxConfigurationTab from "./TaxConfigurationTab";
import ComplianceDocumentUpload from "./ComplianceDocuments";
import CountriesTab from "./CountriesTab";
import SGComplianceCentreTab from "./SGComplianceCentreTab";
import ITEmployerProfileTab from "./ITEmployerProfileTab";
import HKComplianceCentreTab from "./HKComplianceCentreTab";
import CHEmployerProfileTab from "./CHEmployerProfileTab";
import SAComplianceCentreTab from "./SAComplianceCentreTab";
import NLComplianceCentreTab from "./NLComplianceCentreTab";
import MXComplianceCentreTab from "./MXComplianceCentreTab";
import MXSocialSecurityCenter from "../../../components/jurisdiction/mexico/authorities/MXSocialSecurityCenter";
import BRComplianceCentreTab from "./BRComplianceCentreTab";
import ZAComplianceCentreTab from "./ZAComplianceCentreTab";
import JPComplianceCentreTab from "./JPComplianceCentreTab";
import NZComplianceCentreTab from "./NZComplianceCentreTab";
import PLComplianceCentreTab from "./PLComplianceCentreTab";
import MYComplianceCentreTab from "./MYComplianceCentreTab";
import BEComplianceCentreTab from "./BEComplianceCentreTab";
import { normalizeCountryCode } from "../../../utils/currency";
import {
  fetchComplianceData,
  updateCompanyDetails,
  getCountryMeta,
  getActivePolicy,
  getPayslips,
} from "../../../service/payrollService";
import { getJurisdictionTaxFields } from "../../../utils/jurisdictionTax";
import { usePayrollSetup } from "../PayrollSetupContext";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import { usePausedCountries } from "../../../utils/pausedCountries";

const BASE_TABS = ["Overview", "Company Details", "Contribution Rates", "Tax Configuration", "Documents"];
// Tabs whose content is per country: a multi-country org picks which of its
// countries to view (each employee is calculated with their own country's
// rates and slabs). Company Details stays the organization's own record.
const PER_COUNTRY_TABS = ["Overview", "Contribution Rates", "Tax Configuration", "Documents"];

const defaultCompany = {
  name: "",
  type: "",
  taxNo: "",
  taxIdentifiers: {},
  employerId: "",
  address: "",
  industry: "",
  jurisdictionCountry: "",             // never India by default: shown as "Not set" until the server answers
  jurisdictionState: "",
  compliancePack: "",
  settlementBank: "",
  settlementAcc: "",
};

// Readiness "Fill in" links open a country tab with ?tab=<key> (keys are checked by tests/test_readiness_links_resolve.py).
const COMPLIANCE_TAB_KEYS = {
  jp: "Japan Compliance Centre",
  hk: "Hong Kong Compliance Centre",
  nz: "New Zealand Compliance Centre",
  mx: "Mexico Compliance Centre",
  za: "South Africa Compliance Centre",
  it: "Italy Employer Profile",
  nl: "Netherlands Compliance Centre",
  ch: "Swiss Employer Profile",
};

function regionsLabel(regions = []) {
  if (regions.length === 0) return "—";
  if (regions.length === 1) return regions[0];
  return `${regions.length} regions (${regions.join(", ")})`;
}

export default function CompliancePage() {
  const { addToast } = useToast();
  const { refresh: refreshPayrollSetup } = usePayrollSetup();
  const location = useLocation();
  const [urlParams] = useSearchParams();
  const [userPickedTab, setUserPickedTab] = useState(false);
  const [companyDetails, setCompanyDetails] = useState(defaultCompany);
  const [activeTab, setActiveTab] = useState(0);
  // Billing pages link straight to Compliance > Countries
  // (navigate(..., { state: { tab: "Countries" } })); that tab stays selected
  // until another tab is clicked. Tracked by name, since its index shifts
  // once the country-specific tabs load.
  const [countriesRequested, setCountriesRequested] = useState(() => location.state?.tab === "Countries");
  const [documents, setDocuments] = useState([]);
  const [calcMode, setCalcMode] = useState("standard");
  // Latest payroll run's resolved regions, per country (each payslip carries
  // its own country) — so a US employee's state never shows under India.
  const [resolvedRegionsByCountry, setResolvedRegionsByCountry] = useState({});
  const { countries: entitledCountries } = useEntitledCountries();
  // Italy paused (italy_dormancy, 2026-12-08): no Italy Employer Profile tab while the server says so.
  const pausedCountries = usePausedCountries();
  const italyPaused = pausedCountries.includes("Italy");
  // Mexico paused (mexico_dormancy, 2026-12-10): no Mexico tabs while the server says so.
  const mexicoPaused = pausedCountries.includes("Mexico");
  // Brazil paused (brazil_dormancy, 2026-12-10): no Brazil tab either.
  const brazilPaused = pausedCountries.includes("Brazil");
  // Every non-removed country the org pays in (paused ones included —
  // their rates and filings still apply to payroll already run).
  const orgCountries = (entitledCountries || []).map((c) => ({ ...c, code: toEmployeeCountryCode(c.code) }));
  const isMultiCountry = orgCountries.length > 1;
  // The organisation's default country: its recorded jurisdiction, else the single country it is entitled to (a
  // South-Africa-only organisation is South African even before a jurisdiction is saved). Never India by default.
  const defaultCountry = toEmployeeCountryCode(normalizeCountryCode(companyDetails.jurisdictionCountry) || companyDetails.jurisdictionCountry)
    || (orgCountries.length === 1 ? orgCountries[0].code : "");
  const [viewCountry, setViewCountry] = useState(null);
  const viewedCountry = (isMultiCountry && viewCountry) || defaultCountry;
  const viewingDefault = viewedCountry === defaultCountry;
  const viewedMeta = getCountryMeta(viewedCountry);
  const countryMeta = getCountryMeta(companyDetails.jurisdictionCountry || defaultCountry);
  const taxIdsDisplay = getJurisdictionTaxFields(companyDetails.jurisdictionCountry)
    .map((f) => (companyDetails.taxIdentifiers?.[f.key] ? `${f.label}: ${companyDetails.taxIdentifiers[f.key]}` : null))
    .filter(Boolean)
    .join(" · ");

  useEffect(() => {
    getActivePolicy()
      .then((p) => { if (p?.calculationMode) setCalcMode(p.calculationMode); })
      .catch(() => {});
    fetchComplianceData().then((data) => {
      if (data && data.company) {
        setCompanyDetails(data.company);
      } else {
        addToast?.("Company details could not be loaded, so the jurisdiction is not shown. Reload the page.", "error");
      }
    }).catch(() => {});
    // Which region/locality actually resolved for this org's most recent
    // payroll run — sourced from each payslip's own snapshot, not just the
    // company's configured jurisdiction, so a state/locality-specific rate
    // (e.g. Maharashtra Professional Tax) is visibly reflected here.
    getPayslips().then((rows) => {
      if (!rows?.length) { setResolvedRegionsByCountry({}); return; }
      const latestPeriod = rows[0].period;
      const byCountry = {};
      rows.filter((r) => r.period === latestPeriod).forEach((r) => {
        const label = [r.workState, r.workLocality].filter(Boolean).join(" · ");
        const code = toEmployeeCountryCode(r.country) || "";
        const regions = (byCountry[code] = byCountry[code] || []);
        if (label && !regions.includes(label)) regions.push(label);
      });
      setResolvedRegionsByCountry(byCountry);
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once on mount; addToast is stable enough for one toast
  }, []);

  // Singapore-only tab (Compliance Centre, with IR21 inside), appended after every positional tab above.
  const IR21_TAB = "Singapore Compliance Centre";
// Italy-only tab (§17 employer profile), appended the same way.
  const IT_EMPLOYER_TAB = "Italy Employer Profile";
  // Hong Kong-only tab (Compliance Centre, with IRD inside), same pattern.
  const HK_TAB = "Hong Kong Compliance Centre";
  // Switzerland's org-level statutory facts live in one CH-only tab (QST daily
  // rate cards/tariff files are platform data managed by Super Admin, not per
  // organization), so the US-centric "Tax Configuration" and generic "Documents"
  // base tabs are omitted for CH rather than left hitting the US fallback.
  const CH_EMPLOYER_TAB = "Swiss Employer Profile";
  // Saudi Arabia-only tab (Compliance Centre, with GOSI inside), same pattern.
  const SA_TAB = "Saudi Arabia Compliance Centre";
  // stored as a code or a name ("CH" / "Switzerland") — normalized either way
  const isSwitzerland = normalizeCountryCode(companyDetails.jurisdictionCountry) === "CH";
  // Netherlands (ZP-NL-ENG-001): wage-tax tables, premium rates and Whk/Aof
  // decisions are platform data, so the generic Tax Configuration tab (US
  // fallback) is omitted; the org's own set-up lives in the NL Compliance
  // Centre. Checked by COUNTRY code — "NL" as a Canadian province never
  // reaches jurisdictionCountry.
  const NL_TAB = "Netherlands Compliance Centre";
  const isNetherlands = normalizeCountryCode(companyDetails.jurisdictionCountry) === "NL";
  // Mexico (ZP-MX-ENG-001 §11): employer onboarding lives in the MX Compliance
  // Centre; the generic Tax Configuration tab (US fallback) shows nothing true
  // for Mexico, so it is omitted for MX organisations only (Phase 3 Q6).
  const MX_TAB = "Mexico Compliance Centre";
  // Mexico Phase 8 (spec §14 "Compliance → Mexico → Social Security"): MX organisations only.
  const MX_SS_TAB = "Mexico Social Security";
  const isMexico = normalizeCountryCode(companyDetails.jurisdictionCountry) === "MX";
  // Brazil (ZP-BR-ENG-001 Phase 3): employer onboarding lives in the BR
  // Compliance Centre. No base tab is removed for Brazil (Phase 3 plan §2).
  const BR_TAB = "Brazil Compliance Centre";
  const isBrazil = normalizeCountryCode(companyDetails.jurisdictionCountry) === "BR";
  // South Africa (ZP-ZA-ENG-001 Phase 7; "ZA" — "SA" is Saudi Arabia): employer
  // registrations, tax directives and the ETI ledger live in the ZA Compliance
  // Centre; PAYE / UIF / SDL are platform pack data, so the generic Tax
  // Configuration tab (US fallback) is omitted for ZA organisations.
  const ZA_TAB = "South Africa Compliance Centre";
  const isSouthAfrica = normalizeCountryCode(companyDetails.jurisdictionCountry) === "ZA";
  // Japan (ZP-JP-ENG-001): multi-system (NTA/municipal/JPS/insurers) with
  // separate bases; generic Tax Configuration tab omitted like ZA/NL/MX.
  const JP_TAB = "Japan Compliance Centre";
  const isJapan = normalizeCountryCode(companyDetails.jurisdictionCountry) === "JP";
  // New Zealand (ZP-NZ-ENG-001): separate bases per obligation, Holidays Act
  // records; generic Tax Configuration tab omitted like JP/ZA/NL/MX.
  const NZ_TAB = "New Zealand Compliance Centre";
  const isNewZealand = normalizeCountryCode(companyDetails.jurisdictionCountry) === "NZ";
  // Poland (ZP-PL-ENG-001): separate bases per obligation, versioned statements
  // and PPK; generic Tax Configuration tab omitted like NZ/JP/ZA/NL/MX.
  const PL_TAB = "Poland Compliance Centre";
  const isPoland = normalizeCountryCode(companyDetails.jurisdictionCountry) === "PL";
  // Malaysia (ZP-MY-ENG-001): national obligations + territorial labour law,
  // versioned records; generic Tax Configuration tab omitted like PL/NZ/JP.
  const MY_TAB = "Malaysia Compliance Centre";
  const isMalaysia = normalizeCountryCode(companyDetails.jurisdictionCountry) === "MY";
  // Belgium (ZP-BE-ENG-001 Block A4): versioned employer / worker records and
  // the applicability resolver; generic Tax Configuration tab omitted like PL.
  const BE_TAB = "Belgium Compliance Centre";
  const isBelgium = normalizeCountryCode(companyDetails.jurisdictionCountry) === "BE";
  const baseTabs = isSwitzerland
    ? BASE_TABS.filter((t) => t !== "Tax Configuration" && t !== "Documents")
    : isNetherlands || isMexico || isSouthAfrica || isJapan || isNewZealand || isPoland || isMalaysia || isBelgium
      ? BASE_TABS.filter((t) => t !== "Tax Configuration")
      : BASE_TABS;
  // Plan country entitlements — every org, every calculation mode.
  const COUNTRIES_TAB = "Countries";
  const tabs = [
    ...baseTabs,
    COUNTRIES_TAB,
    ...(companyDetails.jurisdictionCountry === "SG" ? [IR21_TAB] : []),
    ...(normalizeCountryCode(companyDetails.jurisdictionCountry) === "IT" && !italyPaused ? [IT_EMPLOYER_TAB] : []),
    ...(companyDetails.jurisdictionCountry === "HK" ? [HK_TAB] : []),
    ...(companyDetails.jurisdictionCountry === "SA" ? [SA_TAB] : []),
    ...(isSwitzerland ? [CH_EMPLOYER_TAB] : []),
    ...(isNetherlands ? [NL_TAB] : []),
    ...(isMexico && !mexicoPaused ? [MX_TAB, MX_SS_TAB] : []),
    ...(isBrazil && !brazilPaused ? [BR_TAB] : []),
    ...(isSouthAfrica ? [ZA_TAB] : []),
    ...(isJapan ? [JP_TAB] : []),
    ...(isNewZealand ? [NZ_TAB] : []),
    ...(isPoland ? [PL_TAB] : []),
    ...(isMalaysia ? [MY_TAB] : []),
    ...(isBelgium ? [BE_TAB] : []),
  ];
  const linkedTab = COMPLIANCE_TAB_KEYS[urlParams.get("tab")];
  const linkedIndex = !userPickedTab && linkedTab ? tabs.indexOf(linkedTab) : -1;
  const selectedTab = countriesRequested ? tabs.indexOf(COUNTRIES_TAB) : (linkedIndex >= 0 ? linkedIndex : activeTab);
  const currentTab = tabs[selectedTab];

  const handleUpdate = (field, value) => {
    setCompanyDetails((prev) => {
      const next = { ...prev, [field]: value };
      return next;
    });
  };

  // Edit / Override mode for the jurisdiction tax/registration IDs. Merges the
  // new value into taxIdentifiers and mirrors the primary field into the
  // legacy tax_no so the overview/footers keep reading a single value.
  const handleTaxIdentifierChange = (key, value) => {
    setCompanyDetails((prev) => {
      const taxIdentifiers = { ...(prev.taxIdentifiers || {}), [key]: value };
      const next = { ...prev, taxIdentifiers };
      const primaryField = getJurisdictionTaxFields(prev.jurisdictionCountry).find((f) => f.primary);
      if (primaryField && key === primaryField.key) {
        next.taxNo = value;
      }
      if (key === "paye_reference") {
        next.payeReference = value;
      } else if (key === "accounts_office_reference") {
        next.accountsOfficeReference = value;
      }
      return next;
    });
  };

  const handleSaveCompany = async () => {
    try {
      await updateCompanyDetails(companyDetails);
      // Refresh the shared module-wide context so the onboarding gate (and
      // every other sub-module reading currency/jurisdiction from it) picks
      // up "configured" immediately, without a reload.
      refreshPayrollSetup();
      addToast?.("Company details saved successfully.", "success");
    } catch (err) {
      addToast?.(err?.status === 423 ? err.message : "Failed to save company details.", "error");
    }
  };

  return (
    <div className="bg-background min-h-screen p-6 lg:p-8 space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-[12px] bg-primary flex items-center justify-center shadow-[0_2px_8px_rgba(25,197,138,0.3)]">
            <Shield size={20} className="text-white" />
          </div>
          <div>
            <h1 className="text-[28px] font-extrabold tracking-tight text-foreground">Audit & Compliance</h1>
            <p className="text-[13px] font-medium text-foreground-muted">Manage your statutory compliance</p>
          </div>
        </div>
        <span className="rounded-full bg-primary/10 border border-primary/20 px-3.5 py-1.5 text-[11px] font-bold text-primary">
          {isMultiCountry ? `${orgCountries.length} countries · ${countryMeta.name} default` : (defaultCountry ? `${countryMeta.name} compliance pack` : "Jurisdiction not set")}
        </span>
      </div>

      {calcMode === "simple" && (
        <div className="bg-warning/5 border border-warning/15 rounded-[14px] px-4 py-3 text-[13px] text-foreground-muted flex items-center gap-2">
          <Lock size={14} className="text-warning" />
          <span>Statutory compliance tabs are locked in <strong>Simple Payroll</strong> mode. Switch to <strong>Standard</strong> in Payroll Policy to enable Contribution Rates, Tax Slabs and Documents.</span>
        </div>
      )}

      <div className="flex gap-1 bg-surface-muted rounded-[14px] p-1 w-fit flex-wrap">
        {tabs.map((t, i) => {
          const disabled = (calcMode === "simple" && (t === "Contribution Rates" || t === "Tax Configuration" || t === "Documents" || t === "Jurisdiction Hierarchy"));
          return (
            <button
              key={t}
              onClick={() => { if (!disabled) { setUserPickedTab(true); setActiveTab(i); setCountriesRequested(false); } }}
              className={`px-4 py-2 rounded-[12px] text-[13px] font-semibold transition-all duration-200 ${
                disabled ? "text-foreground-muted opacity-40 cursor-not-allowed" : selectedTab === i ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"
              }`}
            >
              <span className="flex items-center gap-1.5">{disabled && <Lock size={12} />}{t}</span>
            </button>
          );
        })}
      </div>

      {isMultiCountry && PER_COUNTRY_TABS.includes(currentTab) && (
        <div className="flex items-center gap-3 flex-wrap">
          <span className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Viewing country</span>
          <div className="flex gap-1 bg-surface-muted rounded-[12px] p-1 flex-wrap">
            {orgCountries.map((c) => (
              <button
                key={c.code}
                onClick={() => setViewCountry(c.code)}
                className={`px-3 py-1.5 rounded-[10px] text-[12px] font-semibold transition-all duration-200 ${
                  viewedCountry === c.code ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"
                }`}
              >
                {c.name}{c.isPrimary ? " (default)" : ""}{c.status === "OVER_LIMIT" ? " · paused" : ""}
              </button>
            ))}
          </div>
          <span className="text-[12px] text-foreground-muted">Each employee is calculated with their own country&apos;s rates and tax slabs.</span>
        </div>
      )}

      {currentTab === "Overview" && (
        <div className="bg-surface border border-border rounded-[18px] p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
          <div className="flex items-center justify-between mb-5">
            <h3 className="text-[15px] font-bold text-foreground">Compliance Overview</h3>
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-foreground-muted rounded-full bg-info/10 px-2.5 py-1">
              <Info size={12} /> Inherited from Super Admin
            </span>
          </div>
          <div className="grid md:grid-cols-2 gap-6">
            <div className="space-y-3">
              <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Company</p>
              <p className="text-[13px] font-bold text-foreground">{companyDetails.name || "—"}</p>
              {[companyDetails.type, companyDetails.industry].filter(Boolean).length > 0 && (
                <p className="text-[13px] text-foreground-muted">{[companyDetails.type, companyDetails.industry].filter(Boolean).join(" · ")}</p>
              )}
              <p className="text-[13px] text-foreground-muted">
                {taxIdsDisplay || (companyDetails.taxNo ? `Tax ID: ${companyDetails.taxNo}` : "Tax ID: not set — add it under Company Details")}
              </p>
              {companyDetails.email && <p className="text-[13px] text-foreground-muted">Email: {companyDetails.email}</p>}
              {companyDetails.phone && <p className="text-[13px] text-foreground-muted">Phone: {companyDetails.phone}</p>}
            </div>
            <div className="space-y-3">
              <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">Jurisdiction</p>
              <p className="text-[13px] font-bold text-foreground">
                {viewedMeta.name}{isMultiCountry && viewingDefault ? " (default country)" : ""}
              </p>
              {/* The org's state and compliance pack belong to its default
                  country; another country's state comes from each employee. */}
              <p className="text-[13px] text-foreground-muted">
                {viewingDefault ? companyDetails.jurisdictionState || "All states" : "State / region set per employee"}
              </p>
              {viewingDefault && (
                <p className="text-[13px] text-foreground-muted">Pack: {companyDetails.compliancePack || "Not assigned yet"}</p>
              )}
              <p className="text-[13px] text-foreground-muted">
                Resolved region (latest payroll run):{" "}
                <span className="font-semibold text-foreground">{regionsLabel(resolvedRegionsByCountry[viewedCountry])}</span>
              </p>
              {isMultiCountry && (
                <div className="pt-2">
                  <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted mb-1.5">All payroll countries</p>
                  <div className="flex flex-wrap gap-1.5">
                    {orgCountries.map((c) => (
                      <span
                        key={c.code}
                        className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                          c.status === "OVER_LIMIT" ? "bg-warning/10 text-warning" : "bg-primary/10 text-primary"
                        }`}
                      >
                        {c.name}{c.isPrimary ? " · default" : ""}{c.status === "OVER_LIMIT" ? " · paused" : ""}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {currentTab === "Company Details" && (
        <div className="space-y-4">
          <ComplianceForm
            companyDetails={companyDetails}
            onUpdate={handleUpdate}
            onTaxIdentifierChange={handleTaxIdentifierChange}
            addToast={addToast}
          />
          <div className="flex justify-end">
            <button
              onClick={handleSaveCompany}
              className="rounded-[12px] bg-primary px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover shadow-[0_2px_8px_rgba(25,197,138,0.3)]"
            >
              Save Company Details
            </button>
          </div>
          <PackMetadataPanel
            country={companyDetails.jurisdictionCountry}
            state={companyDetails.jurisdictionState}
          />
        </div>
      )}

      {currentTab === "Contribution Rates" && calcMode !== "simple" && (
        <ContributionRatesTable documents={documents} country={viewedCountry} />
      )}
      {currentTab === "Contribution Rates" && calcMode === "simple" && (
        <div className="bg-surface border border-border rounded-[18px] p-12 shadow-[0_1px_3px_rgba(0,0,0,0.04)] text-center">
          <div className="mx-auto mb-4 h-14 w-14 rounded-full bg-foreground-muted/10 flex items-center justify-center">
            <Lock size={24} className="text-foreground-muted" />
          </div>
          <h3 className="text-[17px] font-bold text-foreground mb-2">Contribution Rates</h3>
          <p className="text-[13px] text-foreground-muted max-w-md mx-auto">Contribution rates are not available in Simple Payroll mode.</p>
        </div>
      )}

      {currentTab === "Tax Configuration" && calcMode !== "simple" && (
        <TaxConfigurationTab
          key={viewedCountry}
          documents={documents}
          country={viewedCountry}
          jurisdictionState={viewingDefault ? companyDetails.jurisdictionState : ""}
        />
      )}
      {currentTab === "Tax Configuration" && calcMode === "simple" && (
        <div className="bg-surface border border-border rounded-[18px] p-12 shadow-[0_1px_3px_rgba(0,0,0,0.04)] text-center">
          <div className="mx-auto mb-4 h-14 w-14 rounded-full bg-foreground-muted/10 flex items-center justify-center">
            <Lock size={24} className="text-foreground-muted" />
          </div>
          <h3 className="text-[17px] font-bold text-foreground mb-2">Tax Configuration</h3>
          <p className="text-[13px] text-foreground-muted max-w-md mx-auto">Tax configuration is not available in Simple Payroll mode.</p>
        </div>
      )}

      {currentTab === "Documents" && calcMode !== "simple" && (
        <ComplianceDocumentUpload
          country={viewedCountry}
          addToast={addToast}
          documents={documents}
          setDocuments={setDocuments}
        />
      )}
      {currentTab === "Documents" && calcMode === "simple" && (
        <div className="bg-surface border border-border rounded-[18px] p-12 shadow-[0_1px_3px_rgba(0,0,0,0.04)] text-center">
          <div className="mx-auto mb-4 h-14 w-14 rounded-full bg-foreground-muted/10 flex items-center justify-center">
            <Lock size={24} className="text-foreground-muted" />
          </div>
          <h3 className="text-[17px] font-bold text-foreground mb-2">Compliance Documents</h3>
          <p className="text-[13px] text-foreground-muted max-w-md mx-auto">Compliance documents are not available in Simple Payroll mode.</p>
        </div>
      )}

      {currentTab === COUNTRIES_TAB && <CountriesTab />}
      {currentTab === IR21_TAB && <SGComplianceCentreTab />}
      {currentTab === IT_EMPLOYER_TAB && <ITEmployerProfileTab />}
      {currentTab === HK_TAB && <HKComplianceCentreTab />}
      {currentTab === SA_TAB && <SAComplianceCentreTab />}
      {currentTab === CH_EMPLOYER_TAB && <CHEmployerProfileTab />}
      {currentTab === NL_TAB && <NLComplianceCentreTab />}
      {currentTab === MX_TAB && <MXComplianceCentreTab />}
      {currentTab === MX_SS_TAB && <MXSocialSecurityCenter />}
      {currentTab === BR_TAB && <BRComplianceCentreTab />}
      {currentTab === ZA_TAB && <ZAComplianceCentreTab />}
      {currentTab === JP_TAB && <JPComplianceCentreTab />}
      {currentTab === NZ_TAB && <NZComplianceCentreTab />}
      {currentTab === PL_TAB && <PLComplianceCentreTab />}
      {currentTab === MY_TAB && <MYComplianceCentreTab />}
      {currentTab === BE_TAB && <BEComplianceCentreTab />}

    </div>
  );
}
