import { Fragment, useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, GitCompare, Globe2 } from "lucide-react";
import { LoadError } from "../../../../components/LoadState";
import { getCountryPayslipCorrections, getPayslipRevisions } from "../../../../service/payrollService";
import { cardCls, EmptyRow, SectionHeader, selectCls } from "../PayslipsUi";

// Reports › Revision History (Payslips phase 6): every cancelled or superseded
// payslip with its reason and figure differences (stored, never recalculated),
// plus the country correction records (Hong Kong, Mexico, New Zealand), which
// are managed in their own country screens and shown here read-only.
const PAGE_SIZE = 25;
const ACTION_STYLE = { cancelled: "bg-error/10 text-error", superseded: "bg-surface-muted text-foreground-muted" };
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");
const num = (v) => (v == null ? "—" : Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const signed = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${num(v)}`);

export default function RevisionHistoryPanel({ onView }) {
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [action, setAction] = useState("");
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [open, setOpen] = useState(null);
  const [result, setResult] = useState({ key: null, items: [], total: 0, error: null });
  const [country, setCountry] = useState({ loaded: false, items: [], error: null });

  useEffect(() => {
    const id = setTimeout(() => { setSearch(searchInput.trim()); setPage(1); }, 350);
    return () => clearTimeout(id);
  }, [searchInput]);

  const params = useMemo(() => ({ page, pageSize: PAGE_SIZE, action: action || undefined, search: search || undefined }),
    [page, action, search]);
  const requestKey = `${JSON.stringify(params)}#${retry}`;
  const loading = result.key !== requestKey;

  useEffect(() => {
    let cancelled = false;
    getPayslipRevisions(params)
      .then((res) => { if (!cancelled) setResult({ key: requestKey, items: res?.items || [], total: res?.total || 0, error: null }); })
      .catch((err) => { if (!cancelled) setResult({ key: requestKey, items: [], total: 0, error: err.message || "Could not load the revision history." }); });
    return () => { cancelled = true; };
  }, [params, requestKey]);

  useEffect(() => {
    let cancelled = false;
    getCountryPayslipCorrections()
      .then((items) => { if (!cancelled) setCountry({ loaded: true, items: items || [], error: null }); })
      .catch((err) => { if (!cancelled) setCountry({ loaded: true, items: [], error: err.message || "Could not load country corrections." }); });
    return () => { cancelled = true; };
  }, []);

  const pages = Math.max(1, Math.ceil(result.total / PAGE_SIZE));

  return (
    <div className="space-y-4">
      <div className={`${cardCls} overflow-hidden`}>
        <div className="border-b border-border p-5">
          <SectionHeader icon={GitCompare} title="Revision history"
            description="Cancelled and superseded payslips, newest first. The original payslip is always kept; differences are taken from the stored figures of the original and its replacement, never recalculated." />
        </div>
        <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
          <input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="Search employee, payslip ID or reason"
            aria-label="Search revisions" className={`${selectCls} min-w-[220px] flex-1`} />
          <select aria-label="Revision type" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} className={selectCls}>
            <option value="">Cancelled and superseded</option>
            <option value="cancelled">Cancelled</option>
            <option value="superseded">Superseded</option>
          </select>
        </div>
        {result.error && !loading ? (
          <div className="p-4"><LoadError message={result.error} onRetry={() => setRetry((n) => n + 1)} /></div>
        ) : loading && result.items.length === 0 ? (
          <div className="space-y-3 p-6" aria-busy="true">{[1, 2, 3].map((i) => <div key={i} className="h-4 animate-pulse rounded bg-surface-muted" />)}</div>
        ) : result.items.length === 0 ? (
          <EmptyRow icon={GitCompare} title="No cancelled or superseded payslips"
            text={action || search ? "Nothing matches these filters." : "Published payslips are cancelled or superseded from Payslip Management."} />
        ) : (
          <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`}>
            <table className="w-full min-w-[900px] text-left text-[12px]">
              <thead className="bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted">
                <tr>
                  <th className="px-3 py-2.5" /><th className="px-3 py-2.5">Employee</th><th className="px-3 py-2.5">Payslip</th>
                  <th className="px-3 py-2.5">Action</th><th className="px-3 py-2.5">Replaced by</th><th className="px-3 py-2.5 text-right">Gross change</th>
                  <th className="px-3 py-2.5 text-right">Net change</th><th className="px-3 py-2.5">Rev.</th><th className="px-3 py-2.5">When</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {result.items.map((r) => (
                  <Fragment key={r.id}>
                    <tr className="align-top hover:bg-surface-muted/40">
                      <td className="px-3 py-3">
                        <button type="button" aria-label={open === r.id ? "Hide details" : "Show details"} aria-expanded={open === r.id}
                          onClick={() => setOpen(open === r.id ? null : r.id)} className="text-foreground-muted hover:text-foreground">
                          {open === r.id ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                        </button>
                      </td>
                      <td className="px-3 py-3 font-semibold text-foreground">{r.employee}</td>
                      <td className="px-3 py-3">
                        <button type="button" className="text-primary hover:underline" onClick={() => onView?.({ id: r.payslipId })}>
                          {r.payslipNumber || `#${r.payslipId}`}
                        </button>
                        <span className="block text-[10px] text-foreground-muted">{r.period}</span>
                      </td>
                      <td className="px-3 py-3"><span className={`rounded-full px-2.5 py-1 text-[10px] font-bold ${ACTION_STYLE[r.action] || ""}`}>{r.action}</span></td>
                      <td className="px-3 py-3 text-foreground-muted">
                        {r.replacementPayslipId ? (
                          <button type="button" className="text-primary hover:underline" onClick={() => onView?.({ id: r.replacementPayslipId })}>
                            {r.replacementPayslipNumber || `#${r.replacementPayslipId}`}
                          </button>
                        ) : "—"}
                        {r.replacementPeriod && <span className="block text-[10px]">{r.replacementPeriod}</span>}
                      </td>
                      <td className="px-3 py-3 text-right text-foreground">{r.action === "superseded" ? signed(r.diff?.gross) : `−${num(r.previousGross)}`}</td>
                      <td className="px-3 py-3 text-right text-foreground">{r.action === "superseded" ? signed(r.diff?.net) : `−${num(r.previousNet)}`}</td>
                      <td className="px-3 py-3 text-foreground-muted">{r.revisionNo}</td>
                      <td className="px-3 py-3 text-foreground-muted">{when(r.createdAt)}</td>
                    </tr>
                    {open === r.id && (
                      <tr className="bg-surface-muted/30">
                        <td />
                        <td colSpan={8} className="px-3 py-3 text-[12px]">
                          <p className="mb-2"><span className="font-semibold text-foreground">Reason:</span> <span className="text-foreground-muted">{r.reason}</span></p>
                          {r.action === "cancelled" ? (
                            <p className="text-foreground-muted">Withdrawn payslip: gross {num(r.previousGross)}, net {num(r.previousNet)}. Payroll, YTD and filings were not reversed by this.</p>
                          ) : (r.diff?.lines || []).length === 0 ? (
                            <p className="text-foreground-muted">No line differs between the original and its replacement.</p>
                          ) : (
                            <table className="w-full max-w-xl text-[12px]">
                              <thead className="text-[10px] uppercase tracking-wider text-foreground-muted">
                                <tr><th className="py-1 text-left">Line</th><th className="py-1 text-right">Original</th><th className="py-1 text-right">Replacement</th><th className="py-1 text-right">Change</th></tr>
                              </thead>
                              <tbody>
                                {r.diff.lines.map((l) => (
                                  <tr key={`${l.kind}:${l.code}`}>
                                    <td className="py-1 text-foreground">{l.label} <span className="text-[10px] text-foreground-muted">({l.kind})</span></td>
                                    <td className="py-1 text-right text-foreground-muted">{num(l.previous)}</td>
                                    <td className="py-1 text-right text-foreground-muted">{num(l.revised)}</td>
                                    <td className="py-1 text-right font-semibold text-foreground">{signed(l.difference)}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {result.total > PAGE_SIZE && (
          <div className="flex items-center justify-between gap-2 border-t border-border px-4 py-2.5 text-[12px] text-foreground-muted">
            <span>{(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, result.total)} of {result.total}</span>
            <div className="flex items-center gap-2">
              <button type="button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Previous</button>
              <span>Page {page} of {pages}</span>
              <button type="button" disabled={page >= pages || loading} onClick={() => setPage(page + 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Next</button>
            </div>
          </div>
        )}
      </div>

      <div className={`${cardCls} overflow-hidden`}>
        <div className="border-b border-border p-5">
          <SectionHeader icon={Globe2} title="Country corrections (read-only)"
            description="Statutory payslip corrections that follow their own country workflow — Hong Kong, Mexico and New Zealand. Manage them in that country's workspace." />
        </div>
        {!country.loaded ? (
          <div className="p-6 text-[12px] text-foreground-muted" aria-busy="true">Loading…</div>
        ) : country.error ? (
          <div className="p-4"><LoadError message={country.error} /></div>
        ) : country.items.length === 0 ? (
          <EmptyRow icon={Globe2} title="No country corrections" text="None of this organisation's payslips has a country-specific correction." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[12px]">
              <thead className="bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted">
                <tr><th className="px-3 py-2.5">Country</th><th className="px-3 py-2.5">Employee</th><th className="px-3 py-2.5">Original</th>
                  <th className="px-3 py-2.5">Correction</th><th className="px-3 py-2.5">Status</th><th className="px-3 py-2.5">Reason</th><th className="px-3 py-2.5">When</th></tr>
              </thead>
              <tbody className="divide-y divide-border">
                {country.items.map((c) => (
                  <tr key={`${c.country}-${c.id}`}>
                    <td className="px-3 py-3 font-semibold text-foreground">{c.country}</td>
                    <td className="px-3 py-3 text-foreground-muted">{c.employee || "—"}</td>
                    <td className="px-3 py-3 text-foreground-muted">{c.originalPayslipNumber || (c.originalPayslipId ? `#${c.originalPayslipId}` : "—")}</td>
                    <td className="px-3 py-3 text-foreground-muted">{c.correctionPayslipNumber || (c.correctionPayslipId ? `#${c.correctionPayslipId}` : "—")}</td>
                    <td className="px-3 py-3 text-foreground-muted">{c.status || "—"}</td>
                    <td className="px-3 py-3 max-w-[260px] break-words text-foreground-muted">{c.reason || "—"}</td>
                    <td className="px-3 py-3 text-foreground-muted">{when(c.createdAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
