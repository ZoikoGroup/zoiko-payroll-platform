import { useEffect, useMemo, useState } from "react";
import { Eye, MailCheck, RotateCcw, Search } from "lucide-react";
import { LoadError } from "../../../../components/LoadState";
import { getPayslipDistributions, retryPayslipDistribution } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { cardCls, EmptyRow, SectionHeader, selectCls } from "../PayslipsUi";

// Email History: every attempt to deliver a payslip (automatic on Paid,
// manual, bulk, retry). The status is read by the server from the central
// email log — this screen never decides or stores it.
const STATUS_STYLE = {
  sent: "bg-success/10 text-success",
  failed: "bg-error/10 text-error",
  sending: "bg-info/10 text-info",
  queued: "bg-warning/10 text-warning",
  skipped: "bg-surface-muted text-foreground-muted",
};
const STATUS_LABEL = { sent: "Sent", failed: "Failed", sending: "Sending", queued: "Queued", skipped: "Skipped (duplicate)" };
const TRIGGER_LABEL = { auto: "Automatic (run Paid)", manual: "Manual", bulk: "Bulk", retry: "Retry" };
const PAGE_SIZE = 25;

const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");

export default function EmailHistoryPanel({ initialStatus = "", onView }) {
  const { addToast } = useToast();
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState(STATUS_LABEL[initialStatus] ? initialStatus : "");
  const [trigger, setTrigger] = useState("");
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(null);
  const [result, setResult] = useState({ key: null, items: [], total: 0, error: null });

  useEffect(() => {
    const id = setTimeout(() => { setSearch(searchInput.trim()); setPage(1); }, 350);
    return () => clearTimeout(id);
  }, [searchInput]);

  const params = useMemo(() => ({
    page, pageSize: PAGE_SIZE, status: status || undefined, trigger: trigger || undefined, search: search || undefined,
  }), [page, status, trigger, search]);
  const requestKey = `${JSON.stringify(params)}#${retry}`;
  const loading = result.key !== requestKey;

  useEffect(() => {
    let cancelled = false;
    getPayslipDistributions(params)
      .then((res) => { if (!cancelled) setResult({ key: requestKey, items: res?.items || [], total: res?.total || 0, error: null }); })
      .catch((err) => { if (!cancelled) setResult({ key: requestKey, items: [], total: 0, error: err.message || "Could not load the email history." }); });
    return () => { cancelled = true; };
  }, [params, requestKey]);

  async function retryOne(row) {
    setBusy(row.id);
    try {
      await retryPayslipDistribution(row.id);
      addToast?.(`Sending ${row.payslipNumber || "the payslip"} again to ${row.recipient}.`, "success");
      // The new attempt appears at the top once the send has been logged.
      setTimeout(() => setRetry((n) => n + 1), 1200);
    } catch (err) {
      addToast?.(err.message || "The email could not be retried.", "error");
    } finally {
      setBusy(null);
    }
  }

  const pages = Math.max(1, Math.ceil(result.total / PAGE_SIZE));
  const setFilter = (setter) => (e) => { setter(e.target.value); setPage(1); };

  return (
    <div className={`${cardCls} overflow-hidden`}>
      <div className="border-b border-border p-5">
        <SectionHeader icon={MailCheck} title="Email history"
          description="Every payslip email: the automatic one when a run is marked Paid, and every manual, bulk or retried send. Delivery status comes from the platform's central email log. “Sent” means the mail server accepted the email; it does not prove the employee opened it." />
      </div>
      <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
        <label className="relative min-w-[200px] flex-1">
          <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-foreground-muted" aria-hidden="true" />
          <input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="Search employee, payslip ID or email"
            aria-label="Search email history" className={`${selectCls} w-full pl-8`} />
        </label>
        <select aria-label="Delivery status" value={status} onChange={setFilter(setStatus)} className={selectCls}>
          <option value="">All statuses</option>
          {Object.entries(STATUS_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <select aria-label="How it was sent" value={trigger} onChange={setFilter(setTrigger)} className={selectCls}>
          <option value="">Any trigger</option>
          {Object.entries(TRIGGER_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <button type="button" onClick={() => setRetry((n) => n + 1)} className="rounded-[8px] px-2 py-1.5 text-[12px] font-semibold text-foreground-muted hover:bg-surface-muted">
          Refresh
        </button>
      </div>

      {result.error && !loading ? (
        <div className="p-4"><LoadError message={result.error} onRetry={() => setRetry((n) => n + 1)} /></div>
      ) : loading && result.items.length === 0 ? (
        <div className="space-y-3 p-6" aria-busy="true">
          {[1, 2, 3].map((i) => <div key={i} className="h-4 animate-pulse rounded bg-surface-muted" />)}
        </div>
      ) : result.items.length === 0 ? (
        <EmptyRow icon={MailCheck} title="No payslip emails yet"
          text={status || trigger || search ? "Nothing matches these filters." : "Emails appear here once a run is marked Paid or a published payslip is emailed."} />
      ) : (
        <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
          <table className="w-full min-w-[960px] text-left text-[12px]">
            <thead className="bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted">
              <tr>
                <th className="px-3 py-2.5">Employee</th>
                <th className="px-3 py-2.5">Payslip</th>
                <th className="px-3 py-2.5">Period</th>
                <th className="px-3 py-2.5">Recipient</th>
                <th className="px-3 py-2.5">Trigger</th>
                <th className="px-3 py-2.5">Requested</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5">Attempts</th>
                <th className="px-3 py-2.5">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {result.items.map((row) => (
                <tr key={row.id} className="align-top hover:bg-surface-muted/40">
                  <td className="px-3 py-3 font-semibold text-foreground">{row.employee || "—"}</td>
                  <td className="px-3 py-3 text-foreground-muted">{row.payslipNumber || `#${row.payslipId}`}</td>
                  <td className="px-3 py-3 text-foreground-muted">{row.period || "—"}</td>
                  <td className="px-3 py-3 text-foreground-muted">{row.recipient}</td>
                  <td className="px-3 py-3 text-foreground-muted">
                    {TRIGGER_LABEL[row.trigger] || row.trigger}
                    {row.retryOfId && <span className="block text-[10px]">retry of attempt #{row.retryOfId}</span>}
                  </td>
                  <td className="px-3 py-3 text-foreground-muted">
                    {when(row.requestedAt)}
                    {row.sentAt && <span className="block text-[10px]">sent {when(row.sentAt)}</span>}
                  </td>
                  <td className="px-3 py-3">
                    <span className={`whitespace-nowrap rounded-full px-2.5 py-1 text-[10px] font-bold ${STATUS_STYLE[row.status] || STATUS_STYLE.skipped}`}>
                      {STATUS_LABEL[row.status] || row.status}
                    </span>
                    {row.failureReason && <span className="mt-1 block max-w-[220px] break-words text-[10px] text-error">{row.failureReason}</span>}
                  </td>
                  <td className="px-3 py-3 text-foreground-muted">{row.attempts}</td>
                  <td className="px-3 py-3">
                    <div className="flex items-center gap-1">
                      {onView && (
                        <button type="button" title="View payslip" aria-label="View payslip" onClick={() => onView({ id: row.payslipId })}
                          className="rounded-[8px] p-1.5 text-foreground-muted hover:bg-surface-muted hover:text-foreground"><Eye size={13} /></button>
                      )}
                      {row.canRetry && (
                        <button type="button" onClick={() => retryOne(row)} disabled={busy === row.id}
                          className="flex items-center gap-1 rounded-[8px] px-2 py-1 text-[11px] font-semibold text-primary hover:bg-primary/10 disabled:opacity-50">
                          <RotateCcw size={12} aria-hidden="true" /> {busy === row.id ? "Retrying…" : "Retry"}
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {result.total > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-2.5 text-[12px] text-foreground-muted">
          <span>{(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, result.total)} of {result.total}</span>
          <div className="flex items-center gap-2">
            <button type="button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Previous</button>
            <span>Page {page} of {pages}</span>
            <button type="button" disabled={page >= pages || loading} onClick={() => setPage(page + 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Next</button>
          </div>
        </div>
      )}
    </div>
  );
}
