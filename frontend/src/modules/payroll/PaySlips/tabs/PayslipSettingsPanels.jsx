import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Activity, Lock, Save, Settings2, SlidersHorizontal } from "lucide-react";
import { LoadError } from "../../../../components/LoadState";
import {
  getPayslipAuditLog, getPayslipSecurityOverview, getPayslipSettings, updatePayslipSettings,
} from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { btnGhost, btnPrimary, cardCls, EmptyRow, SectionHeader, selectCls } from "../PayslipsUi";
import { useSearchInput } from "../../../../utils/useSearchInput";

// Reports, History & Settings › General / Generation & Distribution / Audit
// Logs / Security & Access (Payslips phase 8). Every value shown comes from
// the server; settings are validated and audited there.

const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");

function Row({ label, children, hint }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-[12px]">
      <div className="max-w-md">
        <p className="font-semibold text-foreground">{label}</p>
        {hint && <p className="mt-0.5 text-[11px] text-foreground-muted">{hint}</p>}
      </div>
      <div className="text-right text-foreground-muted">{children}</div>
    </div>
  );
}

function Toggle({ checked, onChange, label }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
      className={`relative h-5 w-9 rounded-full transition-colors ${checked ? "bg-primary" : "bg-border"}`}>
      <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${checked ? "left-[18px]" : "left-0.5"}`} />
    </button>
  );
}

function useSettings() {
  const [state, setState] = useState({ loaded: false, data: null, error: null, retry: 0 });
  const retry = state.retry;
  useEffect(() => {
    let cancelled = false;
    getPayslipSettings()
      .then((data) => { if (!cancelled) setState((s) => ({ ...s, loaded: true, data, error: null })); })
      .catch((err) => { if (!cancelled) setState((s) => ({ ...s, loaded: true, data: null, error: err.message || "Could not load the settings." })); });
    return () => { cancelled = true; };
  }, [retry]);
  return [state, (data) => setState((s) => ({ ...s, data })), () => setState((s) => ({ ...s, retry: s.retry + 1 }))];
}

// ── General settings (read-only facts) ─────────────────────────────────────
export function GeneralSettingsPanel({ sample }) {
  const navigate = useNavigate();
  const [state] = useSettings();
  return (
    <div className={`${cardCls} p-5 space-y-3`}>
      <SectionHeader icon={Settings2} title="General settings"
        description="How payslips are numbered, formatted and issued. These are fixed platform rules; the adjustable options are under Generation & Distribution.">
        <button type="button" className={btnGhost} onClick={() => navigate("/payroll/policy")}><Settings2 size={12} /> Policy</button>
      </SectionHeader>
      <div className="divide-y divide-border/50 rounded-[12px] border border-border">
        <Row label="Default template">Per country under Templates & Compliance › Jurisdiction mapping; otherwise the standard statutory payslip.</Row>
        <Row label="Payslip numbering" hint="Fixed format, unique per organisation.">
          Organisation code + PSL + year-month + 5-digit sequence{sample ? ` (e.g. ${sample})` : ""}
        </Row>
        <Row label="Currency formatting">Each payslip in its own country&apos;s currency.</Row>
        <Row label="Document format">PDF (A4).</Row>
        <Row label="Publishing">A payslip is published when its payroll run is marked Paid.</Row>
        <Row label="Automatic email on publish" hint="Changed under Policy › Email settings (Notify on payslip ready).">
          {state.data ? (state.data.autoEmailOnPublish ? "On" : "Off") : "…"}
        </Row>
      </div>
    </div>
  );
}

// ── Generation & distribution (editable) ───────────────────────────────────
export function GenerationSettingsPanel() {
  const { addToast } = useToast();
  const [state, setData, reload] = useSettings();
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const current = draft || state.data;
  const dirty = draft !== null;
  const set = (key) => (value) => setDraft({ ...(draft || state.data), [key]: value });
  const limits = state.data?.limits || {};
  const valid = current && Number.isInteger(current.linkExpiryDays) && Number.isInteger(current.maxOpenRequests)
    && current.linkExpiryDays >= (limits.linkExpiryDays?.[0] ?? 1) && current.linkExpiryDays <= (limits.linkExpiryDays?.[1] ?? 90)
    && current.maxOpenRequests >= (limits.maxOpenRequests?.[0] ?? 1) && current.maxOpenRequests <= (limits.maxOpenRequests?.[1] ?? 50);

  async function save() {
    setSaving(true);
    try {
      const { linkExpiryDays, emailIncludeLink, acknowledgementEnabled, requestsEnabled, maxOpenRequests, emailRequestUpdates } = current;
      const out = await updatePayslipSettings({
        linkExpiryDays, emailIncludeLink, acknowledgementEnabled, requestsEnabled, maxOpenRequests,
        emailRequestUpdates: emailRequestUpdates !== false,
      });
      setData(out);
      setDraft(null);
      addToast?.("Payslip settings saved. The change is recorded in the audit log.", "success");
    } catch (err) {
      addToast?.(err.message || "The settings could not be saved.", "error");
    } finally {
      setSaving(false);
    }
  }

  if (state.error) return <LoadError message={state.error} onRetry={reload} />;
  if (!current) return <div className={`${cardCls} p-5`}><EmptyRow title="Loading…" /></div>;
  return (
    <div className={`${cardCls} p-5 space-y-3`}>
      <SectionHeader icon={SlidersHorizontal} title="Generation & distribution settings"
        description={`Options for this organisation, enforced by the server.${state.data?.updatedAt ? ` Last changed ${when(state.data.updatedAt)}.` : " Using the defaults."}`}>
        <button type="button" className={btnPrimary} disabled={!dirty || !valid || saving} onClick={save}>
          <Save size={13} /> {saving ? "Saving…" : "Save"}
        </button>
      </SectionHeader>
      {state.data?.emailChannelOn === false && (
        <p role="status" className="rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2.5 text-[12px] font-semibold text-warning">
          Email is turned off in Payroll Policy › Integrations › Notifications, so no payroll emails are sent
          to employees, whatever is set below. Turn it on there to send them.
        </p>
      )}
      <div className="divide-y divide-border/50 rounded-[12px] border border-border">
        <Row label="Employee link expiry (days)" hint={`How long a personal payslip link works (${limits.linkExpiryDays?.[0] ?? 1}–${limits.linkExpiryDays?.[1] ?? 90}). Applies to links created from now on.`}>
          <input type="number" min={limits.linkExpiryDays?.[0] ?? 1} max={limits.linkExpiryDays?.[1] ?? 90} value={current.linkExpiryDays}
            onChange={(e) => set("linkExpiryDays")(Number.parseInt(e.target.value, 10))} className={`${selectCls} w-24 text-right`}
            aria-label="Employee link expiry in days" />
        </Row>
        <Row label="Include the personal link in payslip emails" hint="Off: emails carry only the PDF; links can still be sent from Employee Access.">
          <Toggle checked={current.emailIncludeLink} onChange={set("emailIncludeLink")} label="Include the personal link in payslip emails" />
        </Row>
        <Row label="Employees may acknowledge receipt" hint="An acknowledgement never counts as proof that salary was paid.">
          <Toggle checked={current.acknowledgementEnabled} onChange={set("acknowledgementEnabled")} label="Employees may acknowledge receipt" />
        </Row>
        <Row label="Employees may raise requests" hint="Historical / duplicate / corrected payslips, missing payslip, annual statement.">
          <Toggle checked={current.requestsEnabled} onChange={set("requestsEnabled")} label="Employees may raise requests" />
        </Row>
        <Row label="Email employees about request and payslip updates"
          hint="Sent to the employee's email on file: when they raise a request, when you answer it, and when a published payslip is cancelled.">
          <Toggle checked={current.emailRequestUpdates !== false} onChange={set("emailRequestUpdates")} label="Email employees about request and payslip updates" />
        </Row>
        <Row label="Open requests per employee" hint={`Limit (${limits.maxOpenRequests?.[0] ?? 1}–${limits.maxOpenRequests?.[1] ?? 50}) against spam.`}>
          <input type="number" min={limits.maxOpenRequests?.[0] ?? 1} max={limits.maxOpenRequests?.[1] ?? 50} value={current.maxOpenRequests}
            onChange={(e) => set("maxOpenRequests")(Number.parseInt(e.target.value, 10))} className={`${selectCls} w-24 text-right`}
            aria-label="Open requests per employee" />
        </Row>
        <Row label="Duplicate prevention">Always on: one payslip per employee per run.</Row>
        <Row label="Payroll finalisation">Payslips come only from a payroll run&apos;s calculation and are never recalculated here.</Row>
        <Row label="Approval">Run workflow Draft → Review → Approved → Authorized → Paid, with Return to Draft and approval history.</Row>
        <Row label="Email retries">Each email is attempted up to 3 times automatically; failed ones can be retried from Email History.</Row>
      </div>
      {dirty && !valid && <p className="text-[11px] text-error">Enter whole numbers within the allowed ranges.</p>}
    </div>
  );
}

// ── Audit logs ─────────────────────────────────────────────────────────────
const SOURCES = { admin: "Administrators", approval: "Run approvals", employee: "Employee links" };
const SOURCE_STYLE = { admin: "bg-primary/10 text-primary", approval: "bg-info/10 text-info", employee: "bg-success/10 text-success" };
const PAGE_SIZE = 25;

export function AuditLogPanel() {
  const [source, setSource] = useState("");
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput, search] = useSearchInput("", () => setPage(1));
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState({ key: null, items: [], hasMore: false, error: null });

  const params = useMemo(() => ({ page, pageSize: PAGE_SIZE, source: source || undefined, search: search || undefined }),
    [page, source, search]);
  const requestKey = `${JSON.stringify(params)}#${retry}`;
  const loading = result.key !== requestKey;

  useEffect(() => {
    let cancelled = false;
    getPayslipAuditLog(params)
      .then((res) => { if (!cancelled) setResult({ key: requestKey, items: res?.items || [], hasMore: !!res?.hasMore, error: null }); })
      .catch((err) => { if (!cancelled) setResult({ key: requestKey, items: [], hasMore: false, error: err.message || "Could not load the audit log." }); });
    return () => { cancelled = true; };
  }, [params, requestKey]);

  return (
    <div className={`${cardCls} overflow-hidden`}>
      <div className="border-b border-border p-5">
        <SectionHeader icon={Activity} title="Audit logs"
          description="Newest first: administrator actions on payslips (view, download, ZIP, email, cancel / supersede, links, requests, settings), payroll run approvals and returns, and what employees did through their link." />
      </div>
      <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
        <input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="Search employee or payslip ID"
          aria-label="Search the audit log" className={`${selectCls} min-w-[220px] flex-1`} />
        <select aria-label="Source" value={source} onChange={(e) => { setSource(e.target.value); setPage(1); }} className={selectCls}>
          <option value="">All sources</option>
          {Object.entries(SOURCES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" onClick={() => setRetry((n) => n + 1)} className="rounded-[8px] px-2 py-1.5 text-[12px] font-semibold text-foreground-muted hover:bg-surface-muted">Refresh</button>
      </div>
      {result.error && !loading ? (
        <div className="p-4"><LoadError message={result.error} onRetry={() => setRetry((n) => n + 1)} /></div>
      ) : loading && result.items.length === 0 ? (
        <div className="space-y-3 p-6" aria-busy="true">{[1, 2, 3].map((i) => <div key={i} className="h-4 animate-pulse rounded bg-surface-muted" />)}</div>
      ) : result.items.length === 0 ? (
        <EmptyRow icon={Activity} title="Nothing recorded yet" text={source || search ? "Nothing matches these filters." : undefined} />
      ) : (
        <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[820px] text-left text-[12px]">
            <thead className="bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted">
              <tr><th className="px-3 py-2.5">When</th><th className="px-3 py-2.5">Source</th><th className="px-3 py-2.5">What</th>
                <th className="px-3 py-2.5">Payslip</th><th className="px-3 py-2.5">By</th><th className="px-3 py-2.5">Details</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {result.items.map((r, i) => (
                <tr key={`${r.source}-${r.at}-${i}`}>
                  <td className="whitespace-nowrap px-3 py-2.5 text-foreground-muted">{when(r.at)}</td>
                  <td className="px-3 py-2.5"><span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${SOURCE_STYLE[r.source] || ""}`}>{SOURCES[r.source] || r.source}</span></td>
                  <td className="px-3 py-2.5 font-semibold text-foreground">{r.label}</td>
                  <td className="px-3 py-2.5 text-foreground-muted">
                    {r.payslipNumber || (r.payslipId ? `#${r.payslipId}` : r.runId ? `Run #${r.runId}` : "—")}
                    {r.employee && <span className="block text-[10px]">{r.employee}</span>}
                  </td>
                  <td className="px-3 py-2.5 text-foreground-muted">{r.actor || "—"}</td>
                  <td className="max-w-[280px] break-words px-3 py-2.5 text-[11px] text-foreground-muted">{r.detail ? describe(r.detail) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(page > 1 || result.hasMore) && (
        <div className="flex items-center justify-end gap-2 border-t border-border px-4 py-2.5 text-[12px] text-foreground-muted">
          <button type="button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Newer</button>
          <span>Page {page}</span>
          <button type="button" disabled={!result.hasMore || loading} onClick={() => setPage(page + 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Older</button>
        </div>
      )}
    </div>
  );
}

function describe(detail) {
  if (detail.reason) return `Reason: ${detail.reason}`;
  if (detail.changes) return Object.entries(detail.changes).map(([k, v]) => `${k}: ${v.from} → ${v.to}`).join("; ");
  return Object.entries(detail).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join("; ");
}

// ── Security & access ──────────────────────────────────────────────────────
const ROLE = { org_admin: "Organisation admin", payroll_admin: "Payroll admin", support_temp: "Support (temporary grant, read)" };

export function SecurityAccessPanel() {
  const [state, setState] = useState({ loaded: false, data: null, error: null });
  useEffect(() => {
    let cancelled = false;
    getPayslipSecurityOverview()
      .then((data) => { if (!cancelled) setState({ loaded: true, data, error: null }); })
      .catch((err) => { if (!cancelled) setState({ loaded: true, data: null, error: err.message || "Could not load." }); });
    return () => { cancelled = true; };
  }, []);
  return (
    <div className="space-y-4">
      <div className={`${cardCls} p-5 space-y-3`}>
        <SectionHeader icon={Lock} title="Security & access" description="Read from the access registry the server enforces on every request — not a description that could drift." />
        {state.error && <LoadError message={state.error} />}
        {state.data && (
          <div className="divide-y divide-border/50 rounded-[12px] border border-border">
            {state.data.policies.map((p) => <Row key={p.label} label={p.label}>{p.value}</Row>)}
          </div>
        )}
      </div>
      {state.data && (
        <div className={`${cardCls} overflow-hidden`}>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[12px]">
              <thead className="bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted">
                <tr><th className="px-3 py-2.5">Endpoint</th><th className="px-3 py-2.5">Action</th><th className="px-3 py-2.5">Data</th><th className="px-3 py-2.5">Who may call it</th></tr>
              </thead>
              <tbody className="divide-y divide-border">
                {state.data.routes.map((r) => (
                  <tr key={`${r.method} ${r.path}`}>
                    <td className="px-3 py-2 font-mono text-[11px] text-foreground">{r.method} {r.path}</td>
                    <td className="px-3 py-2 text-foreground-muted">{r.action}</td>
                    <td className="px-3 py-2 text-foreground-muted">{r.dataClass === "public" ? "Public (employee link token)" : r.dataClass}</td>
                    <td className="px-3 py-2 text-foreground-muted">
                      {r.principals.length ? r.principals.map((p) => ROLE[p] || p).join(", ") : r.dataClass === "public" ? "Holder of a valid link" : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
