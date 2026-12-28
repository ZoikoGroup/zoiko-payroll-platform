import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { BarChart3, ClipboardList, FileText, LayoutDashboard, LayoutTemplate, Send } from "lucide-react";
import { LoadError } from "../../../components/LoadState";
import PayslipStub from "./PayslipStub";
import { fetchRuns, getEmployees, getOpenPayslipRequestCount, getPayslipById, getPayslipSummary } from "../../../service/payrollService";
import { getCurrencyForJurisdiction, normalizeCountryCode } from "../../../utils/currency";
import { usePayrollSetup } from "../PayrollSetupContext";
import { useEntitledCountries, toEmployeeCountryCode } from "../EntitledCountriesContext";
import { useToast } from "../ToastContext";
import DashboardTab from "./tabs/DashboardTab";
import ManagementTab from "./tabs/ManagementTab";
import DistributionTab from "./tabs/DistributionTab";
import TemplatesComplianceTab from "./tabs/TemplatesComplianceTab";
import ReportsSettingsTab from "./tabs/ReportsSettingsTab";
import { DISTRIBUTION_SUBS, MANAGEMENT_SUBS, REPORT_SUBS, TEMPLATE_SUBS } from "./tabs/payslipTabs";

// The five Payslips submodules. Which one is open (and its section, and an
// open payslip) lives in the URL — ?tab=&sub=&payslip= — so refresh, links
// and the browser's back button all work.
const TABS = [
  { id: "dashboard", label: "Payslip Dashboard", icon: LayoutDashboard, subs: null },
  { id: "management", label: "Payslip Management", icon: ClipboardList, subs: MANAGEMENT_SUBS },
  { id: "distribution", label: "Distribution & Employee Services", icon: Send, subs: DISTRIBUTION_SUBS },
  { id: "templates", label: "Templates & Compliance", icon: LayoutTemplate, subs: TEMPLATE_SUBS },
  { id: "reports", label: "Reports, History & Settings", icon: BarChart3, subs: REPORT_SUBS },
];

export default function PayslipsPage() {
  const { addToast } = useToast();
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((t) => t.id === params.get("tab")) || TABS[0];
  const sub = tab.subs ? (tab.subs.find((s) => s.id === params.get("sub")) || tab.subs[0]).id : null;
  const openPayslipId = params.get("payslip");

  const { company: companyProfile, currencyCode } = usePayrollSetup();
  const [summary, setSummary] = useState(null);
  const [runs, setRuns] = useState([]);
  const [version, setVersion] = useState(0);
  const [employees, setEmployees] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [fetchedDetail, setFetchedDetail] = useState(null);

  // The page loads the runs and one unfiltered summary (header counts and the
  // filter choices); every list and chart fetches its own page / filtered
  // summary from the server. State is only set when requests settle; `load`
  // (reload) also bumps `version`, which makes every table fetch again.
  const fetchAll = useCallback(() => Promise.all([getPayslipSummary(), fetchRuns()])
    .then(([sum, runList]) => { setSummary(sum); setRuns(runList); setError(null); })
    .catch((err) => setError(err?.message || "Failed to load payslips."))
    .finally(() => setLoading(false)), []);
  const load = useCallback(() => { setLoading(true); setVersion((v) => v + 1); return fetchAll(); }, [fetchAll]);

  useEffect(() => { fetchAll(); }, [fetchAll]);
  useEffect(() => { getEmployees().then((e) => setEmployees(Array.isArray(e) ? e : [])).catch(() => {}); }, []);

  // Each payslip is paid in its own country's currency; the org currency
  // (which may carry an override) applies to the org's own country only.
  const orgCountry = companyProfile?.jurisdictionCountry || companyProfile?.jurisdiction_country || "";
  const currencyOf = useCallback((p) => {
    const country = p?.country || p?.countryCode;
    if (!country) return currencyCode;
    const sameAsOrg = (normalizeCountryCode(country) || country.toUpperCase())
      === (normalizeCountryCode(orgCountry) || orgCountry.toUpperCase());
    if (sameAsOrg) return currencyCode;
    return getCurrencyForJurisdiction(country)?.code || currencyCode;
  }, [currencyCode, orgCountry]);

  // Jurisdiction filter choices: the org's chosen (ACTIVE) jurisdictions,
  // plus any other country that already has payslips (history from a
  // since-removed country stays filterable).
  const { entitledEmployeeCodes } = useEntitledCountries();
  const facets = useMemo(() => {
    const base = summary?.facets || {};
    const countries = Array.from(new Set([
      ...(entitledEmployeeCodes || []),
      ...(base.countries || []).map(toEmployeeCountryCode),
    ].filter(Boolean)));
    return { ...base, countries };
  }, [summary, entitledEmployeeCodes]);

  const data = { runs, employees, currencyOf, loading, version, facets, reload: load };

  // The existing Payslip Detail, opened from any list (or a shared link /
  // refresh): always the full payslip from GET /payslips/{id}.
  const detail = openPayslipId && fetchedDetail && String(fetchedDetail.id) === openPayslipId ? fetchedDetail : null;
  useEffect(() => {
    if (!openPayslipId) return undefined;
    let cancelled = false;
    getPayslipById(openPayslipId)
      .then((p) => { if (!cancelled) setFetchedDetail(p); })
      .catch(() => {
        if (cancelled) return;
        addToast?.(`Payslip ${openPayslipId} could not be opened.`, "error");
        setParams((prev) => { const n = new URLSearchParams(prev); n.delete("payslip"); return n; }, { replace: true });
      });
    return () => { cancelled = true; };
  }, [openPayslipId, addToast, setParams]);

  // "Print" opens the detail, then the browser's print dialog (the detail
  // has its own A4 print layout).
  useEffect(() => {
    if (!detail || params.get("print") !== "1") return undefined;
    const id = setTimeout(() => {
      window.print();
      setParams((prev) => { const n = new URLSearchParams(prev); n.delete("print"); return n; }, { replace: true });
    }, 700);
    return () => clearTimeout(id);
  }, [detail, params, setParams]);

  // `extra` carries a sub-tab's starting filter, e.g. { status: "failed" }.
  const goTo = (tabId, subId, extra = {}) => setParams(() => {
    const n = new URLSearchParams();
    n.set("tab", tabId);
    if (subId) n.set("sub", subId);
    Object.entries(extra).forEach(([k, v]) => { if (v) n.set(k, v); });
    return n;
  });
  const setSub = (subId) => goTo(tab.id, subId);
  // Open employee requests: badges on Distribution & Employee Services and
  // Employee Requests, and a pointer from Review & Approval. Re-read when the
  // tab or section changes, so an answered request drops off the count.
  const [openRequests, setOpenRequests] = useState(0);
  const subParam = params.get("sub") || "";
  useEffect(() => {
    let cancelled = false;
    getOpenPayslipRequestCount().then((n) => { if (!cancelled) setOpenRequests(n); });
    return () => { cancelled = true; };
  }, [tab.id, subParam]);
  const openRequestsPanel = () => goTo("distribution", "requests");
  const openPayslip = (p, opts = {}) => setParams((prev) => {
    const n = new URLSearchParams(prev);
    n.set("payslip", String(p.id));
    if (opts.print) n.set("print", "1");
    return n;
  });
  const closePayslip = () => setParams((prev) => {
    const n = new URLSearchParams(prev);
    n.delete("payslip");
    n.delete("print");
    return n;
  });

  const published = summary?.byStatus?.Published ?? 0;

  return (
    <div className="bg-background min-h-screen space-y-5 p-4 sm:p-6 lg:p-8">
      <div className="rounded-[18px] border border-primary/15 bg-primary/5 p-6 sm:p-7">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-[12px] bg-primary shadow-[0_2px_8px_rgba(25,197,138,0.3)]">
            <FileText size={20} className="text-white" />
          </div>
          <div>
            <h1 className="text-[24px] font-extrabold tracking-tight text-foreground sm:text-[28px]">Payslips</h1>
            <p className="text-[13px] font-medium text-foreground-muted">
              {loading && !summary ? "Loading…" : `${summary?.total ?? 0} payslips · ${published} published`}
            </p>
          </div>
        </div>
      </div>

      <div className="overflow-x-auto">
        <div className="flex w-max gap-1 rounded-[14px] bg-surface-muted p-1" role="tablist" aria-label="Payslips modules">
          {TABS.map((t) => (
            <button key={t.id} type="button" role="tab" aria-selected={tab.id === t.id} onClick={() => goTo(t.id)}
              className={`flex items-center gap-1.5 whitespace-nowrap rounded-[12px] px-4 py-2 text-[13px] font-medium transition-all duration-200 ${
                tab.id === t.id ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"}`}>
              <t.icon size={15} aria-hidden="true" />
              {t.label}
              {t.id === "distribution" && openRequests ? <span className="rounded-full bg-warning/15 px-1.5 text-[10px] font-bold text-warning" aria-label={`${t.id === "distribution" && openRequests} open`}>{t.id === "distribution" && openRequests}</span> : null}
            </button>
          ))}
        </div>
      </div>

      {error && tab.id !== "templates" ? (
        <LoadError message={error} onRetry={load} />
      ) : (
        <div role="tabpanel" aria-label={tab.label}>
          {tab.id === "dashboard" && <DashboardTab data={data} goTo={goTo} />}
          {tab.id === "management" && <ManagementTab sub={sub} onSub={setSub} data={data} onView={openPayslip} openRequests={openRequests} onOpenRequests={openRequestsPanel} />}
          {tab.id === "distribution" && (
            <DistributionTab sub={sub} onSub={setSub} data={data} initialStatus={params.get("status") || ""} onView={openPayslip} openRequests={openRequests} />
          )}
          {tab.id === "templates" && <TemplatesComplianceTab sub={sub} onSub={setSub} />}
          {tab.id === "reports" && <ReportsSettingsTab sub={sub} onSub={setSub} data={data} onView={openPayslip} />}
        </div>
      )}

      {detail && (
        <PayslipStub payslip={detail} onClose={closePayslip} currencyCode={currencyOf(detail)} company={companyProfile} />
      )}
      {detail && (detail.revision || detail.replacesPayslipId) && (
        <div role="status" className="fixed left-1/2 top-3 z-[60] w-[min(92vw,640px)] -translate-x-1/2 rounded-[12px] border border-border bg-surface px-4 py-2.5 text-[12px] shadow-lg print:hidden">
          {detail.revision ? (
            <>
              <span className="font-bold text-error">{detail.revision.action === "cancelled" ? "Cancelled" : "Superseded"}</span>
              {" — "}{detail.revision.reason}
              {detail.revision.replacementPayslipId && (
                <button type="button" className="ml-2 font-semibold text-primary hover:underline"
                  onClick={() => openPayslip({ id: detail.revision.replacementPayslipId })}>Open the replacement</button>
              )}
            </>
          ) : (
            <>
              This payslip replaces an earlier one.
              <button type="button" className="ml-2 font-semibold text-primary hover:underline"
                onClick={() => openPayslip({ id: detail.replacesPayslipId })}>Open the original</button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
