import { useEffect, useMemo, useState } from "react";
import { BadgeCheck, Inbox, KeyRound, Search, Send, ShieldOff } from "lucide-react";
import ConfirmDialog from "../../../../components/ConfirmDialog";
import { LoadError } from "../../../../components/LoadState";
import {
  getPayslipAccessLinks, getPayslipAcknowledgements, getPayslipRequests, resolvePayslipRequest,
  revokeEmployeePayslipLinks, revokePayslipAccessLink, sendPayslipAccessLink, sendPayslipRequestCopy,
} from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { btnPrimary, cardCls, EmptyRow, SectionHeader, selectCls } from "../PayslipsUi";
import { useSearchInput } from "../../../../utils/useSearchInput";

// Distribution & Employee Services › Employee Access / Employee Requests /
// Acknowledgements (Payslips phase 5). Employees have no logins: each payslip
// email carries a personal, time-limited link (only a hash is stored, so a
// link can never be shown here — only sent again or revoked).

const PAGE_SIZE = 25;
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");
const pill = (tone) => `whitespace-nowrap rounded-full px-2.5 py-1 text-[10px] font-bold ${tone}`;

// Server-paged list with filters: the request key is derived from the
// params, state is only set from the promise (no setState in the effect).
function usePaged(fetcher, filters, version) {
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState({ key: null, items: [], total: 0, extra: {}, error: null });
  const filterKey = JSON.stringify(filters);
  const params = useMemo(() => ({ page, pageSize: PAGE_SIZE, ...JSON.parse(filterKey) }), [page, filterKey]);
  const requestKey = `${JSON.stringify(params)}#${version}#${retry}`;
  useEffect(() => {
    let cancelled = false;
    fetcher(params)
      .then((res) => { if (!cancelled) setResult({ key: requestKey, items: res?.items || [], total: res?.total || 0, extra: res || {}, error: null }); })
      .catch((err) => { if (!cancelled) setResult({ key: requestKey, items: [], total: 0, extra: {}, error: err.message || "Could not load." }); });
    return () => { cancelled = true; };
  }, [fetcher, params, requestKey]);
  return { ...result, loading: result.key !== requestKey, page, setPage, reload: () => setRetry((n) => n + 1) };
}

function SearchBox({ value, onChange, placeholder }) {
  return (
    <label className="relative min-w-[200px] flex-1">
      <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-foreground-muted" aria-hidden="true" />
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder}
        className={`${selectCls} w-full pl-8`} />
    </label>
  );
}

function Pager({ list }) {
  if (list.total <= PAGE_SIZE) return null;
  const pages = Math.max(1, Math.ceil(list.total / PAGE_SIZE));
  return (
    <div className="flex items-center justify-between gap-2 border-t border-border px-4 py-2.5 text-[12px] text-foreground-muted">
      <span>{(list.page - 1) * PAGE_SIZE + 1}–{Math.min(list.page * PAGE_SIZE, list.total)} of {list.total}</span>
      <div className="flex items-center gap-2">
        <button type="button" disabled={list.page <= 1 || list.loading} onClick={() => list.setPage(list.page - 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Previous</button>
        <span>Page {list.page} of {pages}</span>
        <button type="button" disabled={list.page >= pages || list.loading} onClick={() => list.setPage(list.page + 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Next</button>
      </div>
    </div>
  );
}

function Body({ list, icon, emptyTitle, emptyText, children }) {
  if (list.error && !list.loading) return <div className="p-4"><LoadError message={list.error} onRetry={list.reload} /></div>;
  if (list.loading && list.items.length === 0) {
    return <div className="space-y-3 p-6" aria-busy="true">{[1, 2, 3].map((i) => <div key={i} className="h-4 animate-pulse rounded bg-surface-muted" />)}</div>;
  }
  if (list.items.length === 0) return <EmptyRow icon={icon} title={emptyTitle} text={emptyText} />;
  return <div className={`overflow-x-auto ${list.loading ? "opacity-60" : ""}`}>{children}</div>;
}

const th = "px-3 py-2.5";
const td = "px-3 py-3 text-foreground-muted";
const thead = "bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted";

// ── Employee Access ──────────────────────────────────────────────────────────
const LINK_STYLE = { active: "bg-success/10 text-success", expired: "bg-surface-muted text-foreground-muted", revoked: "bg-error/10 text-error" };

export function EmployeeAccessPanel({ employees = [] }) {
  const { addToast } = useToast();
  const [searchInput, setSearchInput, search] = useSearchInput();
  const [status, setStatus] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const list = usePaged(getPayslipAccessLinks, { status: status || undefined, search: search || undefined }, version);

  async function sendLink() {
    setBusy("send");
    try {
      const out = await sendPayslipAccessLink(Number(employeeId));
      addToast?.(`A new personal link was emailed to ${out?.recipient || "the employee"}.`, "success");
      setEmployeeId("");
      setVersion((n) => n + 1);
    } catch (err) {
      addToast?.(err.message || "The link could not be sent.", "error");
    } finally {
      setBusy(null);
    }
  }

  async function runRevoke() {
    const target = confirm;
    setConfirm(null);
    setBusy(`revoke-${target.id}`);
    try {
      if (target.all) {
        const out = await revokeEmployeePayslipLinks(target.employeeId);
        addToast?.(`${out?.revoked || 0} link(s) of ${target.employee} revoked.`, "success");
      } else {
        await revokePayslipAccessLink(target.id);
        addToast?.("Link revoked. It stops working immediately.", "success");
      }
      setVersion((n) => n + 1);
    } catch (err) {
      addToast?.(err.message || "The link could not be revoked.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className={`${cardCls} overflow-hidden`}>
      <div className="space-y-3 border-b border-border p-5">
        <SectionHeader icon={KeyRound} title="Employee access"
          description="Employees have no logins. Every payslip email carries a personal link (valid 30 days) to view, download and acknowledge their own published payslips and raise requests. Links are stored only as a fingerprint, so they can't be shown here — send a new one or revoke." />
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Employee to send a link to" value={employeeId} onChange={(e) => setEmployeeId(e.target.value)} className={selectCls}>
            <option value="">Send a new link to…</option>
            {employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
          </select>
          <button type="button" className={btnPrimary} disabled={!employeeId || busy === "send"} onClick={sendLink}>
            <Send size={13} /> {busy === "send" ? "Sending…" : "Email link"}
          </button>
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
        <SearchBox value={searchInput} onChange={(v) => { setSearchInput(v); list.setPage(1); }} placeholder="Search employee or employee ID" />
        <select aria-label="Link status" value={status} onChange={(e) => { setStatus(e.target.value); list.setPage(1); }} className={selectCls}>
          <option value="">All links</option>
          <option value="active">Active</option>
          <option value="expired">Expired</option>
          <option value="revoked">Revoked</option>
        </select>
      </div>
      <Body list={list} icon={KeyRound} emptyTitle="No payslip links yet"
        emptyText={status || search ? "Nothing matches these filters." : "Links are created when payslips are emailed or sent from here."}>
        <table className="w-full min-w-[860px] text-left text-[12px]">
          <thead className={thead}>
            <tr><th className={th}>Employee</th><th className={th}>Created</th><th className={th}>How</th><th className={th}>Expires</th>
              <th className={th}>Last used</th><th className={th}>Status</th><th className={th}>Actions</th></tr>
          </thead>
          <tbody className="divide-y divide-border">
            {list.items.map((l) => (
              <tr key={l.id} className="hover:bg-surface-muted/40">
                <td className="px-3 py-3 font-semibold text-foreground">{l.employee}<span className="block text-[10px] font-normal text-foreground-muted">{l.employeeCode}</span></td>
                <td className={td}>{when(l.createdAt)}</td>
                <td className={td}>{l.source === "email" ? "With a payslip email" : "Sent by an administrator"}</td>
                <td className={td}>{when(l.expiresAt)}</td>
                <td className={td}>{when(l.lastUsedAt)}</td>
                <td className="px-3 py-3"><span className={pill(LINK_STYLE[l.status] || "")}>{l.status}</span></td>
                <td className="px-3 py-3">
                  <div className="flex flex-wrap gap-1">
                    {l.status === "active" && (
                      <button type="button" disabled={busy === `revoke-${l.id}`} onClick={() => setConfirm({ id: l.id, employee: l.employee })}
                        className="flex items-center gap-1 rounded-[8px] px-2 py-1 text-[11px] font-semibold text-error hover:bg-error/10 disabled:opacity-50">
                        <ShieldOff size={12} aria-hidden="true" /> Revoke
                      </button>
                    )}
                    <button type="button" onClick={() => setConfirm({ id: `all-${l.employeeId}`, all: true, employeeId: l.employeeId, employee: l.employee })}
                      className="rounded-[8px] px-2 py-1 text-[11px] font-semibold text-foreground-muted hover:bg-surface-muted">
                      Revoke all for employee
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Body>
      <Pager list={list} />
      {confirm && (
        <ConfirmDialog
          title={confirm.all ? `Revoke every link of ${confirm.employee}?` : "Revoke this link?"}
          message={confirm.all
            ? "All of this employee's active payslip links stop working immediately. Send a new link if they still need access."
            : "This link stops working immediately. The employee's other links are not affected."}
          confirmLabel="Revoke"
          onConfirm={runRevoke}
          onClose={() => setConfirm(null)}
        />
      )}
    </div>
  );
}

// ── Employee Requests ────────────────────────────────────────────────────────
const REQUEST_TYPES = {
  historical: "Historical payslip", duplicate: "Duplicate copy", correction: "Correction",
  missing: "Missing payslip", annual_statement: "Annual salary statement",
};
const REQUEST_STYLE = {
  open: "bg-warning/10 text-warning", approved: "bg-info/10 text-info", rejected: "bg-error/10 text-error", resolved: "bg-success/10 text-success",
};

// What happened to the employee email after an answer (backend emailNote).
function emailOutcome(out) {
  if (out?.emailed) return out.recipient ? `Emailed to ${out.recipient}.` : "The employee was emailed.";
  if (out?.emailNote === "no_email") return "Not emailed: the employee has no email on file. They see it on their link.";
  if (out?.emailNote === "email_off") return "Not emailed: Email is turned off in Payroll Policy › Integrations. They see it on their link.";
  if (out?.emailNote === "turned_off") return "Not emailed: request emails are turned off in Payslip settings. They see it on their link.";
  if (out?.emailNote === "failed") return "The email could not be sent. The employee sees it on their link.";
  return "The employee sees it on their link.";
}

export function RequestsPanel({ onView }) {
  const { addToast } = useToast();
  const [searchInput, setSearchInput, search] = useSearchInput();
  const [status, setStatus] = useState("open");
  const [type, setType] = useState("");
  const [version, setVersion] = useState(0);
  const [acting, setActing] = useState(null);      // { row, status }
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [sendingCopy, setSendingCopy] = useState(null);
  const list = usePaged(getPayslipRequests, { status: status || undefined, type: type || undefined, search: search || undefined }, version);

  const needsNote = acting?.status === "rejected";
  async function save() {
    if (needsNote && note.trim().length < 5) return;
    setSaving(true);
    try {
      const out = await resolvePayslipRequest(acting.row.id, acting.status, note.trim());
      addToast?.(`Request marked ${acting.status}. ${emailOutcome(out)}`, out?.emailed ? "success" : "info");
      setActing(null);
      setNote("");
      setVersion((n) => n + 1);
    } catch (err) {
      addToast?.(err.message || "The request could not be updated.", "error");
    } finally {
      setSaving(false);
    }
  }

  async function sendCopy(r) {
    setSendingCopy(r.id);
    try {
      const out = await sendPayslipRequestCopy(r.id);
      addToast?.(`Payslip copy emailed to ${out.recipient}. The request is resolved.`, "success");
      setVersion((n) => n + 1);
    } catch (err) {
      addToast?.(err.message || "The copy could not be sent.", "error");
    } finally {
      setSendingCopy(null);
    }
  }

  return (
    <div className={`${cardCls} overflow-hidden`}>
      <div className="border-b border-border p-5">
        <SectionHeader icon={Inbox} title={`Employee requests${list.extra?.open ? ` (${list.extra.open} open)` : ""}`}
          description="Requests employees raise from their payslip link. Your answer and note are emailed to the employee and shown on their link. For a duplicate copy, Approve & send copy emails the payslip. Any correction or statement is produced through the normal payroll screens." />
      </div>
      <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
        <SearchBox value={searchInput} onChange={(v) => { setSearchInput(v); list.setPage(1); }} placeholder="Search employee or employee ID" />
        <select aria-label="Request status" value={status} onChange={(e) => { setStatus(e.target.value); list.setPage(1); }} className={selectCls}>
          <option value="">All statuses</option>
          {Object.keys(REQUEST_STYLE).map((s) => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}
        </select>
        <select aria-label="Request type" value={type} onChange={(e) => { setType(e.target.value); list.setPage(1); }} className={selectCls}>
          <option value="">All types</option>
          {Object.entries(REQUEST_TYPES).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      <Body list={list} icon={Inbox} emptyTitle={status === "open" ? "No open requests" : "No requests"}
        emptyText="Employees raise requests from the personal link in their payslip email.">
        <table className="w-full min-w-[900px] text-left text-[12px]">
          <thead className={thead}>
            <tr><th className={th}>Employee</th><th className={th}>Request</th><th className={th}>Payslip</th><th className={th}>Details</th>
              <th className={th}>Raised</th><th className={th}>Status</th><th className={th}>Actions</th></tr>
          </thead>
          <tbody className="divide-y divide-border">
            {list.items.map((r) => (
              <tr key={r.id} className="align-top hover:bg-surface-muted/40">
                <td className="px-3 py-3 font-semibold text-foreground">{r.employee}<span className="block text-[10px] font-normal text-foreground-muted">{r.employeeCode}</span></td>
                <td className={td}>{r.typeLabel}</td>
                <td className={td}>
                  {r.payslipId ? (
                    <button type="button" className="text-primary hover:underline" onClick={() => onView?.({ id: r.payslipId })}>
                      {r.payslipNumber || `#${r.payslipId}`}{r.period ? ` · ${r.period}` : ""}
                    </button>
                  ) : "—"}
                </td>
                <td className={`${td} max-w-[240px] break-words`}>
                  {r.message || "—"}
                  {r.resolutionNote && <span className="mt-1 block text-[11px] text-foreground">Answer: {r.resolutionNote}</span>}
                </td>
                <td className={td}>{when(r.createdAt)}</td>
                <td className="px-3 py-3"><span className={pill(REQUEST_STYLE[r.status] || "")}>{r.status}</span></td>
                <td className="px-3 py-3">
                  <div className="flex flex-wrap gap-1">
                    {r.status === "open" && ["approved", "rejected"].map((s) => (
                      <button key={s} type="button" onClick={() => { setActing({ row: r, status: s }); setNote(""); }}
                        className={`rounded-[8px] px-2 py-1 text-[11px] font-semibold ${s === "rejected" ? "text-error hover:bg-error/10" : "text-primary hover:bg-primary/10"}`}>
                        {s === "approved" ? "Approve" : "Reject"}
                      </button>
                    ))}
                    {r.type === "duplicate" && r.payslipId && (r.status === "open" || r.status === "approved") && (
                      <button type="button" onClick={() => sendCopy(r)} disabled={sendingCopy === r.id}
                        className="inline-flex items-center gap-1 rounded-[8px] px-2 py-1 text-[11px] font-semibold text-primary hover:bg-primary/10 disabled:opacity-50">
                        <Send size={11} aria-hidden="true" /> {sendingCopy === r.id ? "Sending…" : "Approve & send copy"}
                      </button>
                    )}
                    {(r.status === "open" || r.status === "approved") && (
                      <button type="button" onClick={() => { setActing({ row: r, status: "resolved" }); setNote(""); }}
                        className="rounded-[8px] px-2 py-1 text-[11px] font-semibold text-success hover:bg-success/10">Resolve</button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Body>
      <Pager list={list} />
      {acting && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Answer the request">
          <div className="w-full max-w-md space-y-3 rounded-xl bg-surface p-6 shadow-lg">
            <h3 className="text-[15px] font-bold text-foreground">
              {acting.status === "approved" ? "Approve" : acting.status === "rejected" ? "Reject" : "Resolve"} — {acting.row.typeLabel}
            </h3>
            <p className="text-[12px] text-foreground-muted">{acting.row.employee}. Your answer and note are emailed to the employee and shown on their link.</p>
            <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={1000}
              placeholder={needsNote ? "Reason (required)" : "Note for the employee (optional)"}
              className={`${selectCls} w-full`} aria-label="Note for the employee" />
            {needsNote && note.trim().length < 5 && <p className="text-[11px] text-error">Give the employee a reason (at least 5 characters).</p>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setActing(null)} className="rounded-[8px] px-3 py-1.5 text-[12px] font-semibold text-foreground-muted hover:bg-surface-muted">Cancel</button>
              <button type="button" onClick={save} disabled={saving || (needsNote && note.trim().length < 5)} className={btnPrimary}>
                {saving ? "Saving…" : "Save"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Acknowledgements ─────────────────────────────────────────────────────────
const ACK_STYLE = { acknowledged: "bg-success/10 text-success", viewed: "bg-info/10 text-info", not_viewed: "bg-surface-muted text-foreground-muted" };
const ACK_LABEL = { acknowledged: "Acknowledged", viewed: "Viewed", not_viewed: "Not viewed" };

export function AcknowledgementsPanel({ periods = [], onView }) {
  const [searchInput, setSearchInput, search] = useSearchInput();
  const [state, setState] = useState("");
  const [period, setPeriod] = useState("");
  const list = usePaged(getPayslipAcknowledgements, { state: state || undefined, period: period || undefined, search: search || undefined }, 0);

  return (
    <div className={`${cardCls} overflow-hidden`}>
      <div className="border-b border-border p-5">
        <SectionHeader icon={BadgeCheck} title="Acknowledgements"
          description="For every published payslip: when the employee first viewed it through their link, last access, last download and acknowledgement. A viewed or acknowledged payslip is never treated as proof that salary was paid." />
      </div>
      <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
        <SearchBox value={searchInput} onChange={(v) => { setSearchInput(v); list.setPage(1); }} placeholder="Search employee or payslip ID" />
        <select aria-label="Pay period" value={period} onChange={(e) => { setPeriod(e.target.value); list.setPage(1); }} className={selectCls}>
          <option value="">All periods</option>
          {periods.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select aria-label="Acknowledgement state" value={state} onChange={(e) => { setState(e.target.value); list.setPage(1); }} className={selectCls}>
          <option value="">All</option>
          {Object.entries(ACK_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </div>
      <Body list={list} icon={BadgeCheck} emptyTitle="No published payslips"
        emptyText={state || period || search ? "Nothing matches these filters." : "Payslips appear here once a run is Paid or Closed."}>
        <table className="w-full min-w-[860px] text-left text-[12px]">
          <thead className={thead}>
            <tr><th className={th}>Employee</th><th className={th}>Payslip</th><th className={th}>Period</th><th className={th}>First viewed</th>
              <th className={th}>Last access</th><th className={th}>Last download</th><th className={th}>Acknowledged</th><th className={th}>State</th></tr>
          </thead>
          <tbody className="divide-y divide-border">
            {list.items.map((a) => (
              <tr key={a.payslipId} className="hover:bg-surface-muted/40">
                <td className="px-3 py-3 font-semibold text-foreground">{a.employee}</td>
                <td className={td}>
                  <button type="button" className="text-primary hover:underline" onClick={() => onView?.({ id: a.payslipId })}>{a.payslipNumber || `#${a.payslipId}`}</button>
                </td>
                <td className={td}>{a.period}</td>
                <td className={td}>{when(a.firstViewedAt)}</td>
                <td className={td}>{when(a.lastAccessAt)}</td>
                <td className={td}>{when(a.lastDownloadAt)}</td>
                <td className={td}>{when(a.acknowledgedAt)}</td>
                <td className="px-3 py-3"><span className={pill(ACK_STYLE[a.state] || "")}>{ACK_LABEL[a.state] || a.state}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Body>
      <Pager list={list} />
    </div>
  );
}
