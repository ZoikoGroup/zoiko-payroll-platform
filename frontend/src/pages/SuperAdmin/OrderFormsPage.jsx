import { IncludeTestToggle, TestBadge } from "../../components/superAdmin/TestOrgControls";
import SendConfirmDialog from "../../components/superAdmin/SendConfirmDialog";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle, Building2, CalendarClock, ChevronRight, CircleDollarSign, FileCheck2, FileSignature, Loader2, Plus,
  RefreshCcw, Search,
} from "lucide-react";
import CountryLimitOverrideDialog from "../../components/superAdmin/CountryLimitOverrideDialog";
import ContractDrawer from "../../components/superAdmin/orderForms/ContractDrawer";
import ContractTermsForm from "../../components/superAdmin/orderForms/ContractTermsForm";
import {
  STATUS_META, describeLimits, emptyTerms, formatDay, frequencyLabel, money, payloadFromTerms, priceEquivalents,
  statusDetail, validateTerms,
} from "../../components/superAdmin/orderForms/orderFormTerms";
import Modal from "../../components/Modal";
import StatusPill from "../../components/StatusPill";
import { useToast } from "../../context/ToastContext";
import { isDowngradeBlockedError } from "../../utils/planLimits";
import {
  createOrderForm, draftOrderForm, listOrderFormEligibleOrgs, listOrderForms, sendOrderForm, uploadSignedContract,
} from "../../service/commandCenterService";
import { matchesSearch } from "../../utils/search";
import { useSearchInput } from "../../utils/useSearchInput";

const STATUS_FILTERS = [
  { key: "all", label: "All" },
  { key: "draft", label: "Draft" },
  { key: "sent", label: "Sent (awaiting signature)" },
  { key: "active", label: "Active" },
  { key: "expiring", label: "Ending soon" },
  { key: "expired", label: "Term ended" },
  { key: "not_started", label: "Starts later" },
  { key: "ended", label: "Ended" },
];

const primaryBtn = "inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white hover:bg-primary-hover disabled:opacity-50";
const ghostBtn = "rounded-lg bg-surface-muted px-4 py-2 text-sm font-medium text-foreground-secondary hover:bg-border-light disabled:opacity-50";

function Kpi({ icon: Icon, label, children, tone = "primary", onClick, active }) {
  const tones = {
    primary: "bg-primary/10 text-primary",
    warning: "bg-warning-light text-warning",
    error: "bg-error-light text-error",
    success: "bg-success-light text-success",
  };
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      className={`flex items-start gap-3 rounded-xl border bg-surface p-4 text-left shadow-sm transition ${active ? "border-primary ring-2 ring-primary/20" : "border-border"} ${onClick ? "hover:border-primary/40" : ""}`}
    >
      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${tones[tone]}`}><Icon size={18} /></span>
      <div className="min-w-0">
        <div className="text-lg font-bold leading-tight text-foreground">{children}</div>
        <p className="mt-0.5 text-xs text-foreground-muted">{label}</p>
      </div>
    </Tag>
  );
}

// ── Record a new order form ────────────────────────────────────────────────

function RecordOrderFormDialog({ onClose, onRecorded }) {
  const { addToast } = useToast() || {};
  const [orgs, setOrgs] = useState(null);
  const [orgSearch, setOrgSearch, orgQuery] = useSearchInput();
  const [orgId, setOrgId] = useState("");
  const [terms, setTerms] = useState(() => emptyTerms());
  const [file, setFile] = useState(null);
  const [step, setStep] = useState("edit"); // edit | review
  const [showErrors, setShowErrors] = useState(false);
  const [busy, setBusy] = useState(false);
  const [countryBlock, setCountryBlock] = useState(null);

  useEffect(() => {
    listOrderFormEligibleOrgs().then(setOrgs).catch((err) => { addToast?.(err.message, "error"); setOrgs([]); });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const org = orgs?.find((o) => o.organization_id === Number(orgId)) || null;
  const { errors, warnings } = validateTerms(terms, { countriesInUse: org?.countries_in_use });
  const allErrors = { ...errors, ...(org ? {} : { organization: "Choose the organization." }) };
  const [showTest, setShowTest] = useState(false);
  const filteredOrgs = useMemo(() => {
    const seen = new Set();
    const list = (orgs || []).filter((o) => (showTest || !o.is_test_org) && !seen.has(o.organization_id) && seen.add(o.organization_id)
      && matchesSearch(orgQuery, [o.organization_name, o.organization_code]));
    return [...list].sort((a, b) => Number(b.eligible) - Number(a.eligible));
  }, [orgs, orgQuery, showTest]);

  function chooseOrg(o) {
    setOrgId(String(o.organization_id));
    // Sensible defaults from the organization: its countries and currency.
    setTerms((t) => ({
      ...t,
      currency: o.currency || t.currency,
      limits: {
        ...t.limits,
        max_jurisdictions: { mode: "limit", value: String(Math.max(Number(t.limits.max_jurisdictions.value) || 1, o.countries_in_use || 1)) },
      },
    }));
  }

  function review(e) {
    e.preventDefault();
    setShowErrors(true);
    if (Object.keys(allErrors).length) return;
    setStep("review");
  }

  const [confirmSendNow, setConfirmSendNow] = useState(false);
  const [confirmRecord, setConfirmRecord] = useState(false);   // A1: "Record as signed" emails the order form
  const [recordSend, setRecordSend] = useState(false);   // A1: recipients confirmation before emailing

  async function saveDraft(sendNow) {
    const payload = payloadFromTerms(terms);
    setBusy(true);
    try {
      await draftOrderForm(org.organization_id, payload);
      if (sendNow) await sendOrderForm(org.organization_id);
      addToast?.(sendNow
        ? `Order form ${payload.contract_reference} sent to ${org.organization_name}. Record it as signed once they accept.`
        : `Order form ${payload.contract_reference} saved as a draft. Nothing is active yet.`, "success");
      onRecorded(org.organization_id);
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function submit(override = null, sendEmail = recordSend) {
    const payload = payloadFromTerms(terms);
    setRecordSend(sendEmail);
    setBusy(true);
    try {
      await createOrderForm(org.organization_id, override
        ? { ...payload, send_email: sendEmail, override_country_limit: true, override_reason: override }
        : { ...payload, send_email: sendEmail });
      if (file) {
        try {
          await uploadSignedContract(org.organization_id, file);
        } catch (err) {
          addToast?.(`Contract recorded, but the signed PDF did not upload: ${err.message}`, "error");
        }
      }
      addToast?.(`Order form ${payload.contract_reference} recorded. ${org.organization_name} is now active on the contract.`, "success");
      onRecorded(org.organization_id);
    } catch (err) {
      if (override) throw err;
      if (isDowngradeBlockedError(err)) setCountryBlock(err);
      else addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  const payload = payloadFromTerms(terms);
  const limits = describeLimits(payload.negotiated_scale_limits);
  const eq = priceEquivalents(terms.amount, terms.frequency, terms.term_start, terms.open_ended ? null : terms.term_end);

  return (
    <>
      {countryBlock && (
        <CountryLimitOverrideDialog error={countryBlock} onOverride={(r) => submit(r)} onClose={() => setCountryBlock(null)} />
      )}
      <Modal title={step === "edit" ? "Record a signed order form" : "Check and confirm"} onClose={() => !busy && onClose()} maxWidth="max-w-3xl">
        {step === "edit" ? (
          <form onSubmit={review} className="space-y-4">
            <section className="rounded-xl border border-border bg-background/40 p-4">
              <h3 className="text-sm font-semibold text-foreground">Organization</h3>
              <p className="mt-0.5 text-xs text-foreground-muted">Organizations that already pay by card or have an order form are shown greyed out with the reason.</p>
              <label className="mt-1 inline-flex items-center gap-2 text-xs text-foreground-secondary">
                <input type="checkbox" checked={showTest} onChange={(e) => setShowTest(e.target.checked)} /> Include test organizations
              </label>
              <div className="relative mt-3">
                <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" />
                <input
                  value={orgSearch}
                  onChange={(e) => setOrgSearch(e.target.value)}
                  placeholder="Search by name or code…"
                  className="w-full rounded-lg border border-border bg-surface py-2 pl-8 pr-3 text-sm text-foreground"
                />
              </div>
              <div className="mt-2 max-h-48 overflow-y-auto rounded-lg border border-border">
                {orgs == null ? (
                  <p className="flex items-center gap-2 px-3 py-3 text-sm text-foreground-muted"><Loader2 size={14} className="animate-spin" /> Loading organizations…</p>
                ) : filteredOrgs.length === 0 ? (
                  <p className="px-3 py-3 text-sm text-foreground-muted">No organization matches.</p>
                ) : filteredOrgs.map((o) => (
                  <button
                    key={o.organization_id}
                    type="button"
                    disabled={!o.eligible}
                    onClick={() => chooseOrg(o)}
                    title={o.block_reason || undefined}
                    className={`flex w-full items-center gap-3 border-b border-border-light px-3 py-2 text-left last:border-b-0 ${String(o.organization_id) === orgId ? "bg-primary/10" : "hover:bg-surface-muted"} disabled:cursor-not-allowed disabled:opacity-50`}
                  >
                    <Building2 size={14} className="shrink-0 text-foreground-muted" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-foreground">{o.organization_name}</span>
                      <span className="block truncate text-[11px] text-foreground-muted">
                        {[o.organization_code, o.country, `${o.countries_in_use} countr${o.countries_in_use === 1 ? "y" : "ies"} in use`].filter(Boolean).join(" · ")}
                        {o.is_test_org && " · TEST"}
                        {!o.eligible && ` · ${o.block_reason}`}
                      </span>
                    </span>
                    {String(o.organization_id) === orgId && <span className="text-xs font-semibold text-primary">Selected</span>}
                  </button>
                ))}
              </div>
              {showErrors && allErrors.organization && <p className="mt-1 text-[11px] text-error">{allErrors.organization}</p>}
            </section>

            <ContractTermsForm value={terms} onChange={setTerms} errors={showErrors ? errors : {}} warnings={warnings} />

            <section className="rounded-xl border border-border bg-background/40 p-4">
              <h3 className="text-sm font-semibold text-foreground">Signed contract (optional)</h3>
              <p className="mt-0.5 text-xs text-foreground-muted">The customer-signed PDF, kept with the organization&apos;s billing documents. You can also add it later.</p>
              <input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] || null)}
                     className="mt-2 block w-full text-sm text-foreground-secondary file:mr-3 file:rounded-lg file:border-0 file:bg-surface-muted file:px-3 file:py-1.5 file:text-sm" />
            </section>

            <div className="flex justify-end gap-3">
              <button type="button" onClick={onClose} className={ghostBtn}>Cancel</button>
              <button type="submit" className={primaryBtn}>Review</button>
            </div>
          </form>
        ) : (
          <div className="space-y-4">
            <div className="rounded-lg border border-warning/30 bg-warning-light px-3.5 py-3 text-xs text-warning">
              <p className="flex items-center gap-2 font-semibold"><AlertTriangle size={14} /> {org?.organization_name} becomes commercially active on these terms.</p>
              <p className="mt-1">Card checkout becomes unavailable for it. Later changes are made with Amend, Renew or End on this page.</p>
            </div>
            <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
              <div><dt className="text-xs text-foreground-muted">Organization</dt><dd className="font-medium text-foreground">{org?.organization_name}</dd></div>
              <div><dt className="text-xs text-foreground-muted">Contract reference</dt><dd className="font-medium text-foreground">{payload.contract_reference}</dd></div>
              <div><dt className="text-xs text-foreground-muted">Term</dt><dd className="font-medium text-foreground">{formatDay(payload.term_start)} – {payload.term_end ? formatDay(payload.term_end) : "open-ended"}</dd></div>
              <div>
                <dt className="text-xs text-foreground-muted">Price</dt>
                <dd className="font-medium text-foreground">
                  {terms.amount === "" ? "Not entered" : `${money(terms.amount, terms.currency)} ${frequencyLabel(terms.frequency)}`}
                  {eq.monthly != null && <span className="block text-xs font-normal text-foreground-muted">≈ {money(eq.monthly, terms.currency)} per month</span>}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="text-xs text-foreground-muted">Includes</dt>
                <dd className="text-foreground">
                  {limits.numeric.join(" · ")}
                  <span className="block text-xs text-foreground-muted">
                    On: {limits.on.join(", ") || "none"}{limits.off.length ? ` · Off: ${limits.off.join(", ")}` : ""}
                  </span>
                </dd>
              </div>
              <div><dt className="text-xs text-foreground-muted">Signed PDF</dt><dd className="text-foreground">{file ? file.name : "Not attached"}</dd></div>
            </dl>
            {warnings.length > 0 && (
              <ul className="space-y-1 text-xs text-warning">{warnings.map((w) => <li key={w}>• {w}</li>)}</ul>
            )}
            <p className="text-xs text-foreground-muted">Draft and Send do not activate anything. Recording as signed issues the order form document (ZP-OF), emails it to the billing contacts and activates the subscription.</p>
            <div className="flex justify-end gap-3">
              <button type="button" onClick={() => setStep("edit")} disabled={busy} className={ghostBtn}>Back</button>
              <button type="button" onClick={() => saveDraft(false)} disabled={busy} className={ghostBtn}>Save as draft</button>
              <button type="button" onClick={() => setConfirmSendNow(true)} disabled={busy} className={ghostBtn}>Save and send</button>
              <button type="button" onClick={() => setConfirmRecord(true)} disabled={busy} className={primaryBtn}>
                {busy && <Loader2 size={15} className="animate-spin" />} Record as signed (activate)
              </button>
            </div>
            {confirmRecord && (
              <SendConfirmDialog title={`Record ${terms.contract_reference || "the order form"} as signed and email it to ${org.organization_name}?`}
                organizationId={org.organization_id} confirmLabel="Activate & email"
                onConfirm={() => submit(null, true)} onSkip={() => submit(null, false)} onClose={() => setConfirmRecord(false)} />
            )}
            {confirmSendNow && (
              <SendConfirmDialog title={`Send order form ${terms.contract_reference || ""} to ${org.organization_name}?`}
                organizationId={org.organization_id} confirmLabel="Save and send"
                onConfirm={() => saveDraft(true)} onClose={() => setConfirmSendNow(false)} />
            )}
          </div>
        )}
      </Modal>
    </>
  );
}

// ── Page ───────────────────────────────────────────────────────────────────

export default function OrderFormsPage() {
  const { addToast } = useToast() || {};
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loaded, setLoaded] = useState(false);
  const [keyword, setKeyword, keywordQuery] = useSearchInput();
  const [statusFilter, setStatusFilter] = useState("all");
  const [recording, setRecording] = useState(false);
  const [openOrgId, setOpenOrgId] = useState(null);
  const [includeTest, setIncludeTest] = useState(false);   // A3

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listOrderForms({ include_test: includeTest || undefined });
      setRows(res.order_forms || []);
      setLoaded(true);
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setLoading(false);
    }
  }, [includeTest]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]); // eslint-disable-line react-hooks/set-state-in-effect

  const counts = useMemo(() => {
    const c = Object.fromEntries(STATUS_FILTERS.map((f) => [f.key, 0]));
    rows.forEach((r) => { c.all += 1; c[r.status] = (c[r.status] || 0) + 1; });
    c.active += c.expiring; // "Active" includes contracts ending soon
    return c;
  }, [rows]);
  const attention = useMemo(() => ({
    uninvoiced: rows.filter((r) => r.uninvoiced).length,
    due: rows.filter((r) => r.invoice_due).length,
    noPdf: rows.filter((r) => r.signed_pdf_missing && !["ended", "draft", "sent"].includes(r.status)).length,
  }), [rows]);
  const matchesStatus = (r) => statusFilter === "all" || r.status === statusFilter
    || (statusFilter === "active" && r.status === "expiring");

  // Contract value per year and outstanding invoices, per currency (never summed across currencies).
  const totals = useMemo(() => {
    const annual = {};
    const outstanding = {};
    rows.forEach((r) => {
      if (r.status !== "ended" && r.price?.annual) annual[r.price.currency] = (annual[r.price.currency] || 0) + Number(r.price.annual);
      (r.outstanding || []).forEach((o) => { outstanding[o.currency] = (outstanding[o.currency] || 0) + Number(o.total); });
    });
    return { annual, outstanding };
  }, [rows]);

  const filtered = useMemo(() => {
    return rows.filter((r) => matchesStatus(r)
      && matchesSearch(keywordQuery, [r.organization_name, r.organization_code, r.contract_reference, r.order_form_number]));
  }, [rows, keywordQuery, statusFilter]); // eslint-disable-line react-hooks/exhaustive-deps

  const openRow = rows.find((r) => r.organization_id === openOrgId) || null;
  const moneyLines = (byCurrency) => {
    const entries = Object.entries(byCurrency);
    return entries.length ? entries.map(([c, v]) => <span key={c} className="block">{money(v, c)}</span>) : money(0, "USD");   // B7: "0", never "—"
  };

  return (
    <div>
      {recording && (
        <RecordOrderFormDialog
          onClose={() => setRecording(false)}
          onRecorded={(orgId) => { setRecording(false); load(); setOpenOrgId(orgId); }}
        />
      )}
      {openRow && <ContractDrawer row={openRow} onClose={() => setOpenOrgId(null)} onChanged={load} />}

      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-foreground">
            <FileSignature size={22} className="text-primary" /> Order Forms
          </h1>
          <p className="mt-0.5 text-sm text-foreground-muted">
            Enterprise customers on a signed contract instead of card billing: record, amend, renew, invoice and end them here.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={load}
            disabled={loading}
            className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm text-foreground-secondary hover:bg-slate-100 disabled:opacity-50 dark:hover:bg-white/5"
          >
            <RefreshCcw size={15} className={loading ? "animate-spin" : ""} /> Refresh
          </button>
          <IncludeTestToggle checked={includeTest} onChange={setIncludeTest} />
            <button type="button" onClick={() => setRecording(true)} className={primaryBtn}>
            <Plus size={16} /> New order form
          </button>
        </div>
      </div>

      <div className="mb-6 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi icon={FileCheck2} label="Active contracts" tone="success"
             onClick={() => setStatusFilter("active")} active={statusFilter === "active"}>
          {counts.active}
        </Kpi>
        <Kpi icon={CalendarClock} label={counts.expired ? `Ending within 60 days · ${counts.expired} term ended - renew or end` : "Ending within 60 days"}
             tone={counts.expired ? "error" : "warning"}
             onClick={() => setStatusFilter(counts.expired ? "expired" : "expiring")}
             active={statusFilter === "expiring" || statusFilter === "expired"}>
          {counts.expiring}
        </Kpi>
        <Kpi icon={CircleDollarSign} label="Contract value per year (active)">{moneyLines(totals.annual)}</Kpi>
        <Kpi icon={AlertTriangle} label="Outstanding contract invoices" tone="warning">{moneyLines(totals.outstanding)}</Kpi>
      </div>

      {(attention.uninvoiced > 0 || attention.due > 0 || attention.noPdf > 0) && (
        <div role="status" className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-1 rounded-xl border border-warning/40 bg-warning-light px-4 py-3 text-sm text-foreground">
          <b>Needs attention</b>
          {attention.uninvoiced > 0 && <span><b>{attention.uninvoiced}</b> uninvoiced contract{attention.uninvoiced === 1 ? "" : "s"} (running, nothing invoiced yet)</span>}
          {attention.due - attention.uninvoiced > 0 && <span><b>{attention.due - attention.uninvoiced}</b> invoice{attention.due - attention.uninvoiced === 1 ? "" : "s"} due for the next period</span>}
          {attention.noPdf > 0 && <span><b>{attention.noPdf}</b> without a signed PDF</span>}
        </div>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        {STATUS_FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            onClick={() => setStatusFilter(f.key)}
            className={`rounded-full border px-3 py-1 text-xs font-medium transition ${statusFilter === f.key ? "border-primary bg-primary text-white" : "border-border text-foreground-secondary hover:bg-surface-muted"}`}
          >
            {f.label} <span className={statusFilter === f.key ? "text-white/80" : "text-foreground-muted"}>{counts[f.key] || 0}</span>
          </button>
        ))}
        <div className="relative ml-auto w-full max-w-xs">
          <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-foreground-muted" />
          <input
            type="text"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="Search organization, code or contract…"
            className="w-full rounded-lg border border-border bg-surface py-2 pl-8 pr-3 text-sm text-foreground"
          />
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[820px] text-sm">
            <thead className="bg-background text-left text-xs text-foreground-muted">
              <tr>
                <th className="px-4 py-3">Organization</th>
                <th className="px-4 py-3">Order form</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Term</th>
                <th className="px-4 py-3">Price</th>
                <th className="px-4 py-3">Invoices</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody>
              {!loaded && loading && [0, 1, 2].map((i) => (
                <tr key={i} className="border-t border-border-light">
                  <td colSpan={7} className="px-4 py-4"><div className="h-4 w-2/3 animate-pulse rounded bg-surface-muted" /></td>
                </tr>
              ))}
              {filtered.map((r) => {
                const meta = STATUS_META[r.status] || STATUS_META.active;
                return (
                  <tr
                    key={r.id}
                    tabIndex={0}
                    onClick={() => setOpenOrgId(r.organization_id)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpenOrgId(r.organization_id); } }}
                    className="cursor-pointer border-t border-border-light hover:bg-surface-muted/60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-focus-ring"
                  >
                    <td className="px-4 py-3">
                      <p className="font-medium text-foreground">{r.organization_name}<TestBadge show={r.is_test_org} /></p>
                      <p className="text-xs text-foreground-muted">{r.organization_code}</p>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-mono text-xs font-semibold text-foreground">{r.order_form_number || "Number issued when sent"}</p>
                      {r.contract_reference && <p className="text-xs text-foreground-muted" title="The customer's own reference">Customer ref: {r.contract_reference}</p>}
                      {r.signed_pdf_missing
                        ? <span className="mt-0.5 inline-flex rounded-full bg-error/10 px-2 py-0.5 text-[11px] font-semibold text-error" title="Upload the customer-signed PDF in the contract drawer. Nothing is blocked.">Signed PDF missing</span>
                        : <p className="text-xs text-foreground-muted">{r.has_signed_contract ? "Signed PDF on file" : ""}</p>}
                      {r.invoice_due && (
                        <span className="mt-0.5 ml-1 inline-flex rounded-full bg-warning/10 px-2 py-0.5 text-[11px] font-semibold text-warning">
                          {r.invoice_due_reason === "never_invoiced" ? "Never invoiced" : "Invoice due"}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <StatusPill status={meta.pill} label={meta.label} />
                      <p className={`mt-1 text-xs ${r.status === "expired" ? "font-medium text-error" : "text-foreground-muted"}`}>{statusDetail(r)}</p>
                    </td>
                    <td className="px-4 py-3 text-foreground-muted">
                      {formatDay(r.term_start)} –<br />{r.term_end ? formatDay(r.term_end) : "open-ended"}
                    </td>
                    <td className="px-4 py-3">
                      {r.price?.amount != null ? (
                        <>
                          <p className="font-medium text-foreground">{money(r.price.amount, r.price.currency)}</p>
                          <p className="text-xs text-foreground-muted">{frequencyLabel(r.price.frequency)}</p>
                        </>
                      ) : <span className="text-xs text-warning">No price on file</span>}
                    </td>
                    <td className="px-4 py-3">
                      <p className="text-foreground-secondary">{r.invoice_count}</p>
                      {r.outstanding?.length > 0 && (
                        <p className="text-xs font-medium text-warning">{r.outstanding.map((o) => money(o.total, o.currency)).join(" · ")} due</p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right"><ChevronRight size={16} className="ml-auto text-foreground-disabled" /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {loaded && filtered.length === 0 && (
          <div className="flex flex-col items-center justify-center gap-2 px-4 py-14 text-center">
            <FileSignature size={28} className="text-border-strong" />
            {rows.length === 0 ? (
              <>
                <p className="text-sm font-medium text-foreground">No order forms yet</p>
                <p className="text-xs text-foreground-muted">Record a signed Enterprise contract to make an organization active on its terms.</p>
                <button type="button" onClick={() => setRecording(true)} className={`${primaryBtn} mt-2`}><Plus size={16} /> New order form</button>
              </>
            ) : (
              <>
                <p className="text-sm text-foreground-disabled">No contracts match these filters.</p>
                <button type="button" className="text-xs font-medium text-primary" onClick={() => { setKeyword(""); setStatusFilter("all"); }}>Clear filters</button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
