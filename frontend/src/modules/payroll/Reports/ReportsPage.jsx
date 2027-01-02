import { useState, useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { BarChart3, FileText, History, Landmark, Banknote, Users, CalendarClock, Info } from "lucide-react";
import { useToast } from "../ToastContext";
import { api } from "../../../service/api";
import { downloadReport, downloadBankTransferFile, getBankTransferSummary, getReportCatalog } from "../../../service/payrollService";
import GeneratedReportPreview from "./GeneratedReportPreview";
import GeneratedReportsHistoryTable from "./GeneratedReportsHistoryTable";
import UKEmployerChargesPanel from "./UKEmployerChargesPanel";
import INForm138Panel from "./INForm138Panel";
import StatutoryRecordsPanel from "./StatutoryRecordsPanel";
import CAPd7aPanel from "./CAPd7aPanel";
import CAWsdrfPanel from "./CAWsdrfPanel";
import USForm941Panel from "./USForm941Panel";
import USForm940Panel from "./USForm940Panel";
import USNewHireReportingPanel from "./USNewHireReportingPanel";
import CHElmSubmissionsPanel from "./CHElmSubmissionsPanel";
import NLLoonaangiftePanel from "./NLLoonaangiftePanel";
import NLJaaropgaafPanel from "./NLJaaropgaafPanel";
import StatutoryFormPanel from "./StatutoryFormPanel";
import ReportCountrySelector from "./ReportCountrySelector";
import ZAFilingPanel from "./ZAFilingPanel";
import Modal from "../../../components/Modal";
import SearchInput from "../../../components/SearchInput";
import StatusPill from "../../../components/StatusPill";
import { normalizeCountryCode, getCountryNameFromCode, getCurrencyForJurisdiction } from "../../../utils/currency";
import { matchesSearch } from "../../../utils/search";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import { BANK_CSV_HINT } from "../PayRollRuns/runWorkflow";
import { usePayrollSetup } from "../PayrollSetupContext";
import {
  LoadGate, Notice, asList, formatDate, formatMoney, primaryButtonClass, secondaryButtonClass, smallButton, useLoadState,
} from "./reportsUi";

const REGISTER_TAB = { id: "payroll-reports", label: "Payroll register & bank file", icon: BarChart3 };
const HISTORY_TAB = { id: "report-history", label: "Report history", icon: History };
const BASE_TAB_IDS = new Set([REGISTER_TAB.id, HISTORY_TAB.id]);

// Built-in country tools with their own panels. They predate the Super Admin
// report catalog and some are not report templates at all (New Hire / ASUME
// tracking, UK employer charges), so they stay — next to every form the
// catalog lists. `reportType` lets a catalog form of the same type replace
// the built-in tab rather than show twice.
const BUILTIN_TOOLS = {
  IN: [{ id: "in-form-138", label: "Form 138", icon: FileText, reportType: "FORM_138" }],
  US: [
    { id: "us-941", label: "Form 941", icon: Landmark, reportType: "941" },
    { id: "us-940", label: "Form 940", icon: Landmark, reportType: "940" },
    { id: "us-new-hire", label: "New Hire Reporting", icon: FileText },
    { id: "us-statutory-records", label: "Statutory records", icon: FileText },
  ],
  UK: [
    { id: "uk-employer-charges", label: "Employer Charges", icon: Landmark },
    { id: "uk-statutory-records", label: "Statutory records", icon: FileText },
  ],
  CA: [
    { id: "ca-pd7a", label: "PD7A", icon: Landmark, reportType: "PD7A" },
    { id: "ca-wsdrf", label: "Quebec WSDRF", icon: Landmark },
    { id: "ca-statutory-records", label: "Statutory records", icon: FileText },
  ],
  AU: [{ id: "au-statutory-records", label: "Statutory records", icon: FileText }],
  DO: [{ id: "do-statutory-records", label: "Statutory records", icon: FileText }],
  BB: [{ id: "bb-statutory-records", label: "Statutory records", icon: FileText }],
  BS: [{ id: "bs-statutory-records", label: "Statutory records", icon: FileText }],
  KY: [{ id: "ky-statutory-records", label: "Statutory records", icon: FileText }],
  PR: [
    { id: "pr-asume", label: "ASUME Reporting", icon: FileText },
    { id: "pr-statutory-records", label: "Statutory records", icon: FileText },
  ],
  TT: [{ id: "tt-statutory-records", label: "Statutory records", icon: FileText }],
  JM: [{ id: "jm-statutory-records", label: "Statutory records", icon: FileText }],
  GY: [{ id: "gy-statutory-records", label: "Statutory records", icon: FileText }],
  IE: [{ id: "ie-statutory-records", label: "Statutory records", icon: FileText }],
  HK: [{ id: "hk-statutory-records", label: "Statutory records", icon: FileText }],
  AE: [{ id: "ae-statutory-records", label: "Statutory records", icon: FileText }],
  CH: [{ id: "ch-elm", label: "ELM submissions", icon: Landmark }],
  NL: [
    { id: "nl-loonaangifte", label: "Loonaangifte", icon: Landmark },
    { id: "nl-jaaropgaaf", label: "Jaaropgaaf", icon: FileText },
  ],
  ZA: [{ id: "za-filing", label: "SARS Filing", icon: Landmark }],
};

// Every panel gets onGenerated, so a report it creates opens in the preview
// and Report History refreshes.
const BUILTIN_PANELS = {
  "uk-employer-charges": () => <UKEmployerChargesPanel />,
  "uk-statutory-records": () => <StatutoryRecordsPanel country="UK" />,
  "ca-statutory-records": () => <StatutoryRecordsPanel country="CA" />,
  "au-statutory-records": () => <StatutoryRecordsPanel country="AU" />,
  "us-statutory-records": () => <StatutoryRecordsPanel country="US" />,
  "do-statutory-records": () => <StatutoryRecordsPanel country="DO" />,
  "bb-statutory-records": () => <StatutoryRecordsPanel country="BB" />,
  "bs-statutory-records": () => <StatutoryRecordsPanel country="BS" />,
  "ky-statutory-records": () => <StatutoryRecordsPanel country="KY" />,
  "pr-statutory-records": () => <StatutoryRecordsPanel country="PR" />,
  "tt-statutory-records": () => <StatutoryRecordsPanel country="TT" />,
  "jm-statutory-records": () => <StatutoryRecordsPanel country="JM" />,
  "gy-statutory-records": () => <StatutoryRecordsPanel country="GY" />,
  "ie-statutory-records": () => <StatutoryRecordsPanel country="IE" />,
  "hk-statutory-records": () => <StatutoryRecordsPanel country="HK" />,
  "ae-statutory-records": () => <StatutoryRecordsPanel country="AE" />,
  "in-form-138": (props) => <INForm138Panel {...props} />,
  "ca-pd7a": (props) => <CAPd7aPanel {...props} />,
  "ca-wsdrf": () => <CAWsdrfPanel />,
  "ch-elm": () => <CHElmSubmissionsPanel />,
  "nl-loonaangifte": () => <NLLoonaangiftePanel />,
  "nl-jaaropgaaf": () => <NLJaaropgaafPanel />,
  "za-filing": () => <ZAFilingPanel />,
  "us-941": (props) => <USForm941Panel {...props} />,
  "us-940": (props) => <USForm940Panel {...props} />,
  "us-new-hire": () => <USNewHireReportingPanel />,
  "pr-asume": () => (
    <USNewHireReportingPanel
      title="ASUME Reporting"
      subtitle={
        "Every new or rehired Puerto Rico employee must be reported to ASUME. A Pending row is added automatically " +
        "when a Puerto Rico employee is added. The due date shown is a suggestion (hire date + 20 days, per current " +
        "ASUME guidance) — check it, and mark the row filed once you have reported it."
      }
    />
  ),
};

const countryLabel = (code) => getCountryNameFromCode(code) || code;
const currencyOf = (code) => getCurrencyForJurisdiction(code)?.code || "";
// "Salary TDS Certificate (Form 130)" -> "Form 130"; otherwise the full name.
const shortFormLabel = (name = "") => {
  const m = name.match(/\(([^)]+)\)\s*$/);
  return m && m[1].length <= 24 ? m[1] : name;
};
const runHasCountry = (report, code, primaryCountry) =>
  (report.countries || []).length === 0 ? code === primaryCountry : report.countries.some((c) => c.country === code);
const reportCountry = (r) => toEmployeeCountryCode(r.jurisdictionCountry || "");
const todayIso = () => new Date().toISOString().slice(0, 10);
const daysFromToday = (n) => new Date(Date.now() + n * 86400000).toISOString().slice(0, 10);

const fetchRegisters = () => api.get("/api/payroll/reports").then(asList);
const fetchRunList = () => api.get("/api/payroll/runs").then(asList);
const fetchGenerated = () => api.get("/api/payroll/generated-reports").then(asList);
const fetchCatalog = () => getReportCatalog().then((data) =>
  Object.fromEntries(data.countries.map((c) => [toEmployeeCountryCode(c.country), c.forms || []])));

export default function ReportsPage() {
  const { addToast } = useToast();
  const { company } = usePayrollSetup();
  const entitlement = useEntitledCountries();
  const [searchParams, setSearchParams] = useSearchParams();
  const jurisdictionCountry = (company?.jurisdictionCountry || company?.jurisdiction_country || "").toUpperCase();
  // Every country active in Compliance → Countries, primary first — each gets
  // its own statutory reports, not just the primary one. Permissive
  // default-to-IN for an org with no country set yet.
  const primaryCountry = entitlement.primaryEmployeeCode
    || toEmployeeCountryCode(normalizeCountryCode(jurisdictionCountry) || jurisdictionCountry) || "IN";
  const orgCountries = useMemo(() => {
    const codes = entitlement.loaded && entitlement.entitledEmployeeCodes.length > 0
      ? entitlement.entitledEmployeeCodes : [primaryCountry];
    return [...new Set(codes)].sort((a, b) => (a === primaryCountry ? -1 : b === primaryCountry ? 1 : 0));
  }, [entitlement.loaded, entitlement.entitledEmployeeCodes, primaryCountry]);
  const multiCountry = orgCountries.length > 1;

  // ── URL state: ?country=IN&tab=form:FORM_130&scope=all ────────────────────
  const countryParam = toEmployeeCountryCode(searchParams.get("country") || "");
  const selectedCountry = orgCountries.includes(countryParam) ? countryParam : primaryCountry;
  const scopeAll = multiCountry && searchParams.get("scope") === "all";
  const scopeCountries = useMemo(() => (scopeAll ? orgCountries : [selectedCountry]), [scopeAll, orgCountries, selectedCountry]);
  const updateParams = useCallback((changes) => {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      Object.entries(changes).forEach(([k, v]) => (v == null || v === "" ? next.delete(k) : next.set(k, v)));
      return next;
    }, { replace: true });
  }, [setSearchParams]);

  // ── Data: catalog, payroll registers, runs, generated reports ─────────────
  const catalogState = useLoadState(fetchCatalog);
  const catalog = useMemo(() => catalogState.data || {}, [catalogState.data]);
  const registerState = useLoadState(fetchRegisters);
  const runState = useLoadState(fetchRunList);
  const generatedState = useLoadState(fetchGenerated);
  const runs = useMemo(() => runState.data || [], [runState.data]);

  // Tabs for one country: every catalog form, then built-in tools the catalog doesn't already cover.
  const formTabsFor = useCallback((code) => {
    const forms = catalog[code] || [];
    const fromCatalog = forms.map((f) => ({
      id: `form:${f.reportType}`, label: shortFormLabel(f.name), title: f.name, icon: FileText, form: f,
    }));
    const builtins = (BUILTIN_TOOLS[code] || [])
      .filter((t) => !forms.some((f) => (t.reportType && f.reportType === t.reportType)
        || (f.name || "").toLowerCase().includes(t.label.toLowerCase())))
      .map((t) => ({ ...t, title: t.label, builtin: true }));
    return [...fromCatalog, ...builtins];
  }, [catalog]);

  // "Country|REPORT_TYPE" -> the form's name, for Report History.
  const formNames = useMemo(() => {
    const names = {};
    Object.entries(catalog).forEach(([code, forms]) => forms.forEach((f) => { names[`${code}|${f.reportType}`] = f.name; }));
    return names;
  }, [catalog]);

  const countryTabs = formTabsFor(selectedCountry);
  const tabParam = searchParams.get("tab") || REGISTER_TAB.id;
  const activeTab = BASE_TAB_IDS.has(tabParam) || countryTabs.some((t) => t.id === tabParam) ? tabParam : REGISTER_TAB.id;
  const activeCountryTab = countryTabs.find((t) => t.id === activeTab) || null;
  const setActiveTab = (id) => updateParams({ tab: id === REGISTER_TAB.id ? null : id });
  const openForm = (code, tabId) => updateParams({ country: code === primaryCountry ? null : code, tab: tabId, scope: null });
  const selectScope = (code) => (code === "ALL"
    ? updateParams({ scope: "all", tab: BASE_TAB_IDS.has(activeTab) && activeTab !== REGISTER_TAB.id ? activeTab : null })
    : updateParams({
      country: code === primaryCountry ? null : code,
      scope: null,
      // Country-specific form tabs don't carry over; shared tabs do.
      tab: BASE_TAB_IDS.has(activeTab) && activeTab !== REGISTER_TAB.id ? activeTab : null,
    }));

  // ── Preview + history refresh ─────────────────────────────────────────────
  const [preview, setPreview] = useState(null);
  const reloadGenerated = generatedState.reload;
  const onGenerated = useCallback((report) => {
    setPreview(report);
    reloadGenerated();
  }, [reloadGenerated]);

  // ── Register / bank file downloads ────────────────────────────────────────
  const registers = useMemo(() => registerState.data || [], [registerState.data]);
  const scopedRegisters = useMemo(
    () => (scopeAll ? registers : registers.filter((r) => runHasCountry(r, selectedCountry, primaryCountry))),
    [registers, scopeAll, selectedCountry, primaryCountry],
  );
  const visibleCountries = (r) => (scopeAll ? (r.countries || []) : (r.countries || []).filter((c) => c.country === selectedCountry));
  const [downloadingId, setDownloadingId] = useState(null);
  const [downloads, setDownloads] = useState([]);
  const [bankFileFormat, setBankFileFormat] = useState({});
  const [registerFormat, setRegisterFormat] = useState({});
  // reportId -> the run's countries (bank-transfer-summary `countries`),
  // looked up on first download. A run paying more than one country needs
  // one bank file per country — the backend rejects a combined file.
  const [bankFileCountries, setBankFileCountries] = useState({});
  const scopedDownloadCount = downloads.filter((d) => d.countries.some((c) => scopeCountries.includes(c))).length;
  const recordDownload = useCallback((countries) => {
    setDownloads((prev) => [...prev, { countries: countries.length ? countries : [primaryCountry] }]);
  }, [primaryCountry]);

  const handleDownloadRegister = async (report) => {
    const format = registerFormat[report.id] || "pdf";
    setDownloadingId(`register:${report.id}`);
    try {
      await downloadReport(report.id, format);
      recordDownload((report.countries || []).map((c) => c.country));
      addToast?.(`Payroll register (${format.toUpperCase()}) downloaded.`, "success");
    } catch {
      addToast?.("The payroll register could not be downloaded. Try again.", "error");
    } finally {
      setDownloadingId(null);
    }
  };

  const handleDownloadBankFile = async (report, country) => {
    const format = bankFileFormat[report.id] || "pdf";
    setDownloadingId(country ? `bank:${report.id}:${country}` : `bank:${report.id}`);
    try {
      if (!country) {
        let countries = bankFileCountries[report.id];
        if (!countries) {
          const summary = await getBankTransferSummary(report.id);
          countries = summary?.countries || [];
          setBankFileCountries((prev) => ({ ...prev, [report.id]: countries }));
        }
        if (countries.length > 1) {
          addToast?.(`This run pays employees in ${countries.length} countries — download one bank file per country.`, "info");
          return;
        }
      }
      await downloadBankTransferFile(report.id, format, country);
      recordDownload(country ? [country] : (report.countries || []).map((c) => c.country));
      addToast?.(`${country ? `${countryLabel(country)} ` : ""}Bank transfer file (${format.toUpperCase()}) downloaded.`, "success");
    } catch (err) {
      addToast?.(err?.message || "The bank transfer file could not be generated.", "error");
    } finally {
      setDownloadingId(null);
    }
  };

  // ── KPIs (only data already loaded) ───────────────────────────────────────
  const dueRows = useMemo(() => scopeCountries.flatMap((code) => (catalog[code] || []).flatMap((f) =>
    (f.filingCalendar || []).filter((c) => c.dueDate).map((c) => ({ ...c, code, form: f })))), [scopeCountries, catalog]);
  const upcoming = useMemo(() => dueRows.filter((r) => r.dueDate >= todayIso()).sort((a, b) => a.dueDate.localeCompare(b.dueDate)), [dueRows]);
  const nextDue = upcoming[0] || null;
  const dueSoonCount = upcoming.filter((r) => r.dueDate <= daysFromToday(30)).length;
  const runsToFinalize = runs.filter((r) => r.status === "Review"
    && (scopeAll || !(r.totalsByCountry || []).length || r.totalsByCountry.some((t) => t.country === selectedCountry))).length;
  const generated = useMemo(() => generatedState.data || [], [generatedState.data]);
  const scopedGenerated = useMemo(
    () => generated.filter((r) => scopeCountries.includes(reportCountry(r))),
    [generated, scopeCountries],
  );
  const thisYear = String(new Date().getFullYear());
  const generatedThisYear = scopedGenerated.filter((r) => r.status !== "Void" && String(r.generatedAt || "").startsWith(thisYear)).length;
  // Latest run per country, each in its own currency — never added together.
  const latestByCountry = scopeCountries.map((code) => {
    const report = registers.find((r) => (r.countries || []).some((c) => c.country === code));
    const totals = report?.countries.find((c) => c.country === code);
    return totals ? { code, period: report.period, ...totals } : null;
  }).filter(Boolean);

  // ── Side list ─────────────────────────────────────────────────────────────
  const [formSearch, setFormSearch] = useState("");
  const sideForms = scopeCountries.flatMap((code) => formTabsFor(code).map((t) => ({ ...t, code })))
    .filter((t) => matchesSearch(formSearch, [t.title, t.label, scopeAll ? countryLabel(t.code) : ""]));

  const selectedName = countryLabel(selectedCountry);
  const scopeLabel = scopeAll ? "All countries" : selectedName;
  const employeeCountOf = (code) => (entitlement.countries || []).find((c) => toEmployeeCountryCode(c.code) === code)?.employeeCount ?? null;
  const selectorCountries = orgCountries.map((code) => ({
    code, name: countryLabel(code), currency: currencyOf(code), employeeCount: employeeCountOf(code), isPrimary: code === primaryCountry,
  }));

  return (
    <div className="bg-background min-h-screen p-4 sm:p-6 lg:p-8 space-y-5">
      <div className="flex items-center gap-3">
        <div className="h-10 w-10 rounded-[12px] bg-primary flex items-center justify-center shadow-[0_2px_8px_rgba(25,197,138,0.3)]">
          <BarChart3 size={20} className="text-white" aria-hidden="true" />
        </div>
        <div>
          <h1 className="text-[28px] font-extrabold tracking-tight text-foreground">Payroll Reports</h1>
          <p className="text-[13px] font-medium text-foreground-muted">Generate and download payroll reports</p>
        </div>
      </div>

      <ReportCountrySelector countries={selectorCountries} selected={scopeAll ? "ALL" : selectedCountry} onSelect={selectScope} />

      {catalogState.error && (
        <Notice tone="warning">
          The statutory form list could not be loaded ({catalogState.error}). The payroll register, bank files and the
          built-in country tools still work. <button type="button" className="font-semibold underline" onClick={catalogState.reload}>Retry</button>
        </Notice>
      )}

      {/* KPIs for the selected country, or every country */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3" data-testid="report-counters">
        <Kpi icon={CalendarClock} tone="warning" label="Next due" loading={catalogState.loading}
          value={nextDue ? formatDate(nextDue.dueDate) : "Nothing due"}
          detail={nextDue ? `${scopeAll ? `${countryLabel(nextDue.code)} · ` : ""}${shortFormLabel(nextDue.form.name)} · ${nextDue.periodLabel || nextDue.periodKey}` : "No upcoming due dates published"}
          action={nextDue && (
            <button type="button" className={`${secondaryButtonClass} ${smallButton} mt-2`}
              onClick={() => openForm(nextDue.code, `form:${nextDue.form.reportType}`)}>
              Open {shortFormLabel(nextDue.form.name)}
            </button>
          )}
          extra={`${dueSoonCount} due in the next 30 days`} />
        <Kpi icon={Users} tone="info" label="Runs to finalize" loading={runState.loading} error={runState.error}
          value={runsToFinalize} detail="Payroll runs in Review"
          extra={`${scopedRegisters.length} payroll register${scopedRegisters.length === 1 ? "" : "s"} · ${scopeLabel}`} />
        <Kpi icon={FileText} tone="primary" label={`Reports generated in ${thisYear}`} loading={generatedState.loading} error={generatedState.error}
          value={generatedThisYear} detail={scopeLabel}
          extra={`${scopedDownloadCount} download${scopedDownloadCount === 1 ? "" : "s"} this session`} />
        {latestByCountry.length <= 1 ? (
          <Kpi icon={Banknote} tone="primary" label="Latest net pay" loading={registerState.loading} error={registerState.error}
            value={latestByCountry[0] ? formatMoney(latestByCountry[0].totalNet, latestByCountry[0].currency) : "—"}
            detail={latestByCountry[0]
              ? `${latestByCountry[0].period} · gross ${formatMoney(latestByCountry[0].totalGross, latestByCountry[0].currency)}, deductions ${formatMoney(latestByCountry[0].totalDeductions, latestByCountry[0].currency)}`
              : "No completed payroll run yet"} />
        ) : (
          <Kpi icon={Banknote} tone="primary" label="Latest net pay by country" loading={registerState.loading} error={registerState.error}
            value={null}
            detail={(
              <ul className="mt-1 space-y-0.5">
                {latestByCountry.map((c) => (
                  <li key={c.code} className="flex justify-between gap-2">
                    <span>{countryLabel(c.code)}</span>
                    <span className="font-semibold text-foreground">{formatMoney(c.totalNet, c.currency)}</span>
                  </li>
                ))}
              </ul>
            )} />
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-[260px_minmax(0,1fr)] gap-5 items-start">
        {/* Side list: register, the country's forms, history */}
        <nav aria-label="Reports" className="rounded-[18px] border border-border bg-surface p-3 space-y-2 lg:sticky lg:top-4">
          <SideItem tab={REGISTER_TAB} active={activeTab === REGISTER_TAB.id} onClick={() => setActiveTab(REGISTER_TAB.id)} />
          <div className="border-t border-border pt-2">
            <p className="px-2 pb-1.5 text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
              {scopeAll ? "Statutory forms" : `${selectedName} forms`}
            </p>
            <SearchInput value={formSearch} onChange={setFormSearch} placeholder="Search forms" className="mb-2" />
            {catalogState.loading ? (
              <p className="px-2 py-2 text-[12px] text-foreground-muted">Loading forms…</p>
            ) : sideForms.length === 0 ? (
              <p className="px-2 py-2 text-[12px] text-foreground-muted" data-testid="no-statutory-forms">
                {formSearch ? "No form matches the search." : `No statutory forms configured for ${scopeLabel} yet.`}
              </p>
            ) : (
              <ul className="max-h-[50vh] lg:max-h-[60vh] space-y-0.5 overflow-y-auto" data-testid="country-report-tabs">
                {sideForms.map((t) => (
                  <li key={`${t.code}:${t.id}`}>
                    <SideItem
                      tab={{ ...t, label: scopeAll ? `${countryLabel(t.code)}: ${t.label}` : t.label }}
                      active={!scopeAll && activeTab === t.id}
                      onClick={() => openForm(t.code, t.id)}
                      small
                    />
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="border-t border-border pt-2">
            <SideItem tab={HISTORY_TAB} active={activeTab === HISTORY_TAB.id} onClick={() => setActiveTab(HISTORY_TAB.id)} />
          </div>
        </nav>

        <section className="min-w-0 space-y-4" aria-live="polite">
          {activeCountryTab && !scopeAll && (
            <p className="text-[13px] font-semibold text-foreground">
              {selectedName} <span className="text-foreground-muted font-medium">· {activeCountryTab.title} · amounts in {currencyOf(selectedCountry)}</span>
            </p>
          )}

          {activeTab === REGISTER_TAB.id && (
            <div className="rounded-[18px] border border-border bg-surface shadow-[0_1px_3px_rgba(0,0,0,0.04)] overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-4">
                <h2 className="text-[15px] font-bold text-foreground">Payroll register & bank file · {scopeLabel}</h2>
                {multiCountry && (
                  <p className="flex items-center gap-1.5 text-[12px] text-foreground-secondary">
                    <Info size={13} className="text-info" aria-hidden="true" /> One bank file per country, each in its own currency.
                  </p>
                )}
              </div>
              <LoadGate state={registerState} loadingText="Loading payroll registers…">
                {scopedRegisters.length === 0 ? (
                  <div className="text-center py-14 px-4">
                    <BarChart3 size={36} className="mx-auto mb-3 text-foreground-muted" aria-hidden="true" />
                    <p className="text-[15px] font-bold text-foreground">No payroll registers yet{scopeAll ? "" : ` for ${selectedName}`}</p>
                    <p className="text-[13px] text-foreground-muted mt-1">A register and bank file appear here for every payroll run past Draft.</p>
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-[13px]">
                      <thead>
                        <tr className="border-b border-border">
                          {["Period", multiCountry ? "Countries" : "Employees · net pay", "Updated", "Status", "Payroll register", "Bank transfer file"].map((h) => (
                            <th key={h} scope="col" className="px-5 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted whitespace-nowrap">{h}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {scopedRegisters.map((r) => {
                          // A scoped view offers only the selected country's bank file.
                          const bankCountries = scopeAll ? (bankFileCountries[r.id] || r.countries || []) : visibleCountries(r);
                          const perCountry = bankCountries.length > 1 || (!scopeAll && bankCountries.length === 1 && (r.countries || []).length > 1);
                          const available = r.status === "available";
                          return (
                            <tr key={r.id} className="hover:bg-background dark:hover:bg-surface-muted transition-colors duration-150">
                              <td className="px-5 py-3.5 font-semibold text-foreground whitespace-nowrap">{r.period || "—"}</td>
                              <td className="px-5 py-3.5">
                                <div className="flex flex-wrap gap-1.5">
                                  {visibleCountries(r).length === 0 ? <span className="text-[12px] text-foreground-muted">—</span> : visibleCountries(r).map((c) => (
                                    <span key={c.country} className="inline-flex items-center gap-1 rounded-full bg-surface-muted px-2.5 py-1 text-[11px] font-semibold text-foreground whitespace-nowrap">
                                      {multiCountry && `${countryLabel(c.country)} · `}{c.employeeCount} employee{c.employeeCount === 1 ? "" : "s"} · {formatMoney(c.totalNet, c.currency)}
                                    </span>
                                  ))}
                                </div>
                              </td>
                              <td className="px-5 py-3.5 text-foreground-muted whitespace-nowrap">{r.generatedAt || "—"}</td>
                              <td className="px-5 py-3.5">
                                <StatusPill status={available ? "active" : "pending"} label={available ? "Available" : "Pending approval"} />
                              </td>
                              <td className="px-5 py-3.5">
                                <div className="flex items-center gap-2">
                                  <FormatSelect label={`Register format for ${r.period}`} value={registerFormat[r.id] || "pdf"} formats={["pdf", "csv"]}
                                    onChange={(v) => setRegisterFormat((p) => ({ ...p, [r.id]: v }))} />
                                  <button type="button" onClick={() => handleDownloadRegister(r)} disabled={downloadingId === `register:${r.id}`}
                                    className={`${secondaryButtonClass} ${smallButton}`}>
                                    {downloadingId === `register:${r.id}` ? "Downloading…" : "Download"}
                                  </button>
                                </div>
                              </td>
                              <td className="px-5 py-3.5">
                                {available ? (
                                  <div className="flex flex-wrap items-center gap-2">
                                    <FormatSelect label={`Bank file format for ${r.period}`} value={bankFileFormat[r.id] || "pdf"} formats={["pdf", "csv", "xlsx", "txt"]}
                                      onChange={(v) => setBankFileFormat((p) => ({ ...p, [r.id]: v }))} />
                                    {bankFileFormat[r.id] === "csv" && (
                                      <span className="basis-full text-[11px] text-foreground-muted">{BANK_CSV_HINT}</span>
                                    )}
                                    {perCountry ? bankCountries.map((c) => (
                                      <button key={c.country} type="button" onClick={() => handleDownloadBankFile(r, c.country)}
                                        disabled={downloadingId === `bank:${r.id}:${c.country}`}
                                        aria-label={`Download the ${countryLabel(c.country)} bank file for ${r.period} (${c.currency})`}
                                        className={`${primaryButtonClass} ${smallButton} whitespace-nowrap`}>
                                        <Banknote size={12} aria-hidden="true" /> {downloadingId === `bank:${r.id}:${c.country}` ? "Generating…" : countryLabel(c.country)}
                                      </button>
                                    )) : (
                                      <button type="button" onClick={() => handleDownloadBankFile(r)} disabled={downloadingId === `bank:${r.id}`}
                                        className={`${primaryButtonClass} ${smallButton}`}>
                                        <Banknote size={12} aria-hidden="true" /> {downloadingId === `bank:${r.id}` ? "Generating…" : "Download"}
                                      </button>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-[12px] text-foreground-muted">Available once the run is approved</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </LoadGate>
            </div>
          )}

          {activeCountryTab?.form && !scopeAll && (
            <StatutoryFormPanel
              key={`${selectedCountry}:${activeCountryTab.id}`}
              form={activeCountryTab.form}
              country={selectedCountry}
              countryName={selectedName}
              runs={runs}
              onGenerated={onGenerated}
            />
          )}
          {activeCountryTab?.builtin && !scopeAll && BUILTIN_PANELS[activeCountryTab.id]?.({ onGenerated })}

          {activeTab === HISTORY_TAB.id && (
            <div className="rounded-[18px] border border-border bg-surface p-4 sm:p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
              <h2 className="mb-3 text-[15px] font-bold text-foreground">Report history · {scopeLabel}</h2>
              <GeneratedReportsHistoryTable
                state={generatedState}
                reports={scopedGenerated}
                showCountry={scopeAll}
                countryName={scopeLabel}
                formNames={formNames}
                onDownloaded={(report) => recordDownload([reportCountry(report) || selectedCountry])}
                onView={setPreview}
              />
            </div>
          )}
        </section>
      </div>

      {preview && (
        <Modal title="Report preview" onClose={() => setPreview(null)} maxWidth="max-w-5xl">
          <GeneratedReportPreview
            report={preview}
            formName={formNames[`${reportCountry(preview)}|${preview.reportType}`]}
            currencyCode={currencyOf(reportCountry(preview) || selectedCountry)}
            onRegenerated={onGenerated}
          />
        </Modal>
      )}
    </div>
  );
}

function SideItem({ tab, active, onClick, small = false }) {
  const Icon = tab.icon;
  return (
    <button
      type="button"
      onClick={onClick}
      title={tab.title || tab.label}
      aria-current={active ? "page" : undefined}
      className={`flex w-full items-center gap-2 rounded-[10px] px-2.5 text-left font-semibold transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${
        small ? "py-1.5 text-[12.5px]" : "py-2 text-[13px]"
      } ${active ? "bg-primary/10 text-primary" : "text-foreground-secondary hover:bg-surface-muted hover:text-foreground"}`}
    >
      {Icon && <Icon size={small ? 13 : 15} className="shrink-0" aria-hidden="true" />}
      <span className="min-w-0 truncate">{tab.label}</span>
    </button>
  );
}

const KPI_TONES = { primary: "bg-primary/10 text-primary", info: "bg-info/10 text-info", warning: "bg-warning/10 text-warning" };

function Kpi({ icon: Icon, tone, label, value, detail, extra, action, loading, error }) {
  return (
    <div className="rounded-[18px] border border-border bg-surface p-4 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
      <div className="flex items-center gap-2">
        <span className={`rounded-[10px] p-2 ${KPI_TONES[tone]}`}><Icon size={15} aria-hidden="true" /></span>
        <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{label}</p>
      </div>
      {loading ? (
        <p className="mt-3 h-7 w-24 animate-pulse rounded bg-surface-muted" aria-label="Loading" />
      ) : error ? (
        <p className="mt-3 text-[12px] text-error">Could not load: {error}</p>
      ) : (
        <>
          {value != null && <p className="mt-2 text-[22px] font-bold text-foreground">{value}</p>}
          {detail && <div className="mt-0.5 text-[12px] text-foreground-secondary">{detail}</div>}
          {action}
          {extra && <p className="mt-2 text-[11px] text-foreground-muted">{extra}</p>}
        </>
      )}
    </div>
  );
}

function FormatSelect({ label, value, formats, onChange }) {
  const names = { pdf: "PDF", csv: "CSV", xlsx: "Excel (.xlsx)", txt: "TXT" };
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}
      className="rounded-[10px] border border-border bg-background px-2.5 py-1.5 text-[12px] font-semibold text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20">
      {formats.map((f) => <option key={f} value={f}>{names[f]}</option>)}
    </select>
  );
}
