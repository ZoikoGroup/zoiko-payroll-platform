import { useEffect, useMemo, useState } from "react";
import {
  ArrowDown, ArrowUp, ArrowUpDown, Ban, Download, Eye, FileSearch, FileText, History, Mail, Printer, Search, Trash2,
} from "lucide-react";
import { LoadError } from "../../../../components/LoadState";
import {
  downloadPayslip, downloadPayslipsZip, getPayslipsPage, openPayslipPdf, sendPayslipEmail, sendPayslipEmails,
} from "../../../../service/payrollService";
import { formatCurrency, getCountryNameFromCode } from "../../../../utils/currency";
import { useToast } from "../../ToastContext";
import { LIFECYCLE, LIFECYCLE_ORDER, LIFECYCLE_STYLE } from "../payslipLifecycle";
import { cardCls, EmptyRow, selectCls } from "../PayslipsUi";

const PAGE_SIZES = [25, 50, 100];

// `sort` = the server's sort key (GET /payslips/page); null = not sortable.
const COLUMNS = [
  { key: "number", label: "Payslip ID", sort: "number" },
  { key: "employeeId", label: "Employee ID", sort: "employeeId" },
  { key: "employee", label: "Employee Name", sort: "employee" },
  { key: "department", label: "Department", sort: "department" },
  { key: "period", label: "Pay Period", sort: "period" },
  { key: "payDate", label: "Pay Date", sort: "payDate" },
  { key: "gross", label: "Gross Salary", sort: "gross", numeric: true },
  { key: "deductions", label: "Total Deductions", sort: "deductions", numeric: true },
  { key: "net", label: "Net Pay", sort: "net", numeric: true },
  { key: "currency", label: "Currency", sort: null },
  { key: "status", label: "Status", sort: "status" },
];

// The payslip list used by every Management sub-tab. Search, filters,
// sorting and paging run on the server (GET /payslips/page), so it scales
// to any number of payslips; filter choices come from the summary facets.
export default function PayslipTable({
  facets = {}, employees = [], currencyOf, onView, onDelete, onHistory, onRevise, fixedStatuses = null, runId = null, version = 0,
  emptyTitle = "No payslips match your filters", emptyText,
}) {
  const { addToast } = useToast();
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [period, setPeriod] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const [department, setDepartment] = useState("");
  const [country, setCountry] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState({ key: "payDate", dir: "desc" });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [selected, setSelected] = useState(() => new Set());
  const [busy, setBusy] = useState(null);
  const [result, setResult] = useState({ key: null, items: [], total: 0, error: null });
  const [retry, setRetry] = useState(0);

  // Debounced search: the request goes out once typing pauses.
  useEffect(() => {
    const id = setTimeout(() => { setSearch(searchInput.trim()); setPage(1); }, 350);
    return () => clearTimeout(id);
  }, [searchInput]);

  // A string, not the array: callers pass a new array on every render.
  const fixedKey = fixedStatuses ? fixedStatuses.join(",") : "";
  const params = useMemo(() => ({
    page, pageSize, sort: sort.key, direction: sort.dir,
    search: search || undefined, period: period || undefined, employeeId: employeeId || undefined,
    department: department || undefined, country: country || undefined,
    status: (fixedKey || status) || undefined, runId: runId || undefined,
  }), [page, pageSize, sort, search, period, employeeId, department, country, status, fixedKey, runId]);
  const requestKey = `${JSON.stringify(params)}#${version}#${retry}`;
  const loading = result.key !== requestKey;

  useEffect(() => {
    let cancelled = false;
    getPayslipsPage(params)
      .then((res) => { if (!cancelled) setResult({ key: requestKey, items: res?.items || [], total: res?.total || 0, error: null }); })
      .catch((err) => { if (!cancelled) setResult({ key: requestKey, items: [], total: 0, error: err.message || "Could not load payslips." }); });
    return () => { cancelled = true; };
  }, [params, requestKey]);

  const items = result.items;
  const pages = Math.max(1, Math.ceil(result.total / pageSize));
  const allOnPage = items.length > 0 && items.every((p) => selected.has(p.id));

  const setFilter = (setter) => (e) => { setter(e.target.value); setPage(1); setSelected(new Set()); };
  const toggleSort = (key) => { setSort((s) => ({ key, dir: s.key === key && s.dir === "desc" ? "asc" : "desc" })); setPage(1); };
  const toggleAll = () => setSelected((s) => {
    const n = new Set(s);
    items.forEach((p) => (allOnPage ? n.delete(p.id) : n.add(p.id)));
    return n;
  });
  const toggle = (id) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  async function act(kind, p) {
    setBusy(`${kind}-${p.id}`);
    try {
      if (kind === "download") await downloadPayslip(p);
      if (kind === "preview") await openPayslipPdf(p);
      if (kind === "email") {
        const out = await sendPayslipEmail(p.id);
        addToast?.(`Payslip emailed to ${out?.recipient || "the employee"} — see Email History for delivery.`, "success");
      }
    } catch (err) {
      addToast?.(err.message || (kind === "email" ? "The payslip could not be emailed." : "The payslip PDF could not be created."), "error");
    } finally {
      setBusy(null);
    }
  }

  const selectedRows = items.filter((p) => selected.has(p.id));
  const deletable = selectedRows.filter((p) => p.runStatus === "Draft");
  const sendable = selectedRows.filter((p) => p.lifecycleStatus === LIFECYCLE.PUBLISHED);

  async function emailSelected() {
    setBusy("bulk-email");
    try {
      const out = await sendPayslipEmails(sendable.map((p) => p.id));
      const skipped = out?.skipped?.length || 0;
      addToast?.(`${out?.queued || 0} payslip emails queued${skipped ? `, ${skipped} skipped (${out.skipped[0].reason})` : ""}. Delivery is shown under Email History.`,
        skipped && !out?.queued ? "error" : "success");
      setSelected(new Set());
    } catch (err) {
      addToast?.(err.message || "The payslips could not be emailed.", "error");
    } finally {
      setBusy(null);
    }
  }

  // One ZIP of the selected payslips (phase 7) instead of one file each.
  async function downloadSelected() {
    setBusy("bulk");
    try {
      await downloadPayslipsZip(selectedRows.map((p) => p.id));
      addToast?.(`${selectedRows.length} payslip PDF(s) downloaded as one ZIP.`, "success");
    } catch (err) {
      addToast?.(err.message || "The ZIP could not be created.", "error");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className={`${cardCls} overflow-hidden`}>
      <div className="flex flex-wrap items-end gap-2 border-b border-border p-4">
        <label className="relative min-w-[200px] flex-1">
          <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-foreground-muted" aria-hidden="true" />
          <input value={searchInput} onChange={(e) => setSearchInput(e.target.value)} placeholder="Search employee, employee ID or payslip ID"
            aria-label="Search payslips" className={`${selectCls} w-full pl-8`} />
        </label>
        {(facets.countries || []).length > 1 && (
          <select aria-label="Jurisdiction" value={country} onChange={setFilter(setCountry)} className={selectCls}>
            <option value="">All jurisdictions</option>
            {facets.countries.map((v) => <option key={v} value={v}>{getCountryNameFromCode(v) || v}</option>)}
          </select>
        )}
        <select aria-label="Pay period" value={period} onChange={setFilter(setPeriod)} className={selectCls}>
          <option value="">All periods</option>
          {(facets.periods || []).map((v) => <option key={v} value={v}>{v}</option>)}
        </select>
        <select aria-label="Employee" value={employeeId} onChange={setFilter(setEmployeeId)} className={selectCls}>
          <option value="">All employees</option>
          {employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
        </select>
        <select aria-label="Department" value={department} onChange={setFilter(setDepartment)} className={selectCls}>
          <option value="">All departments</option>
          {(facets.departments || []).map((v) => <option key={v} value={v}>{v}</option>)}
        </select>
        {!fixedStatuses && (
          <select aria-label="Status" value={status} onChange={setFilter(setStatus)} className={selectCls}>
            <option value="">All statuses</option>
            {LIFECYCLE_ORDER.map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
        )}
      </div>

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-primary/5 px-4 py-2.5 text-[12px]">
          <span className="font-semibold text-primary">{selected.size} selected on this page</span>
          <button type="button" onClick={downloadSelected} disabled={busy === "bulk"}
            className="flex items-center gap-1 rounded-[8px] px-2 py-1 font-semibold text-foreground hover:bg-surface-muted disabled:opacity-50">
            <Download size={12} aria-hidden="true" /> {busy === "bulk" ? "Zipping…" : "Download ZIP"}
          </button>
          <button type="button" onClick={emailSelected} disabled={sendable.length === 0 || busy === "bulk-email"}
            title={sendable.length === 0 ? "Only published payslips (payroll run Paid or Closed) can be emailed" : undefined}
            className="flex items-center gap-1 rounded-[8px] px-2 py-1 font-semibold text-foreground hover:bg-surface-muted disabled:opacity-40">
            <Mail size={12} aria-hidden="true" /> {busy === "bulk-email" ? "Queuing…" : `Email (${sendable.length} published)`}
          </button>
          {onDelete && (
            <button type="button" disabled={deletable.length === 0} onClick={() => onDelete(deletable, () => setSelected(new Set()))}
              title={deletable.length === 0 ? "Only payslips in Draft payroll runs can be deleted" : undefined}
              className="flex items-center gap-1 rounded-[8px] px-2 py-1 font-semibold text-error hover:bg-error/10 disabled:opacity-40">
              <Trash2 size={12} aria-hidden="true" /> Delete ({deletable.length} in Draft runs)
            </button>
          )}
          <button type="button" onClick={() => setSelected(new Set())} className="ml-auto text-foreground-muted hover:text-foreground">
            Clear selection
          </button>
        </div>
      )}

      {result.error && !loading ? (
        <div className="p-4"><LoadError message={result.error} onRetry={() => setRetry((n) => n + 1)} /></div>
      ) : loading && items.length === 0 ? (
        <div className="space-y-3 p-6" aria-busy="true">
          {[1, 2, 3].map((i) => <div key={i} className="h-4 animate-pulse rounded bg-surface-muted" />)}
        </div>
      ) : items.length === 0 ? (
        <EmptyRow icon={FileText} title={emptyTitle} text={emptyText || "Try adjusting the search or filters."} />
      ) : (
        <div className={`overflow-x-auto ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
          <table className="w-full text-[12px]">
            <thead>
              <tr className="border-b border-border">
                <th className="w-10 px-3 py-3">
                  <input type="checkbox" checked={allOnPage} onChange={toggleAll} aria-label="Select all on this page" />
                </th>
                {COLUMNS.map((c) => (
                  <th key={c.key} className={`whitespace-nowrap px-3 py-3 text-[10px] font-bold uppercase tracking-widest text-foreground-muted ${c.numeric ? "text-right" : "text-left"}`}>
                    {!c.sort ? c.label : (
                      <button type="button" onClick={() => toggleSort(c.sort)} className="inline-flex items-center gap-1 uppercase hover:text-foreground">
                        {c.label}
                        {sort.key === c.sort ? (sort.dir === "asc" ? <ArrowUp size={10} /> : <ArrowDown size={10} />) : <ArrowUpDown size={10} className="opacity-40" />}
                      </button>
                    )}
                  </th>
                ))}
                <th className="px-3 py-3 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/50">
              {items.map((p) => {
                const currency = currencyOf(p);
                const lifecycle = p.lifecycleStatus || p.status;
                const canDelete = onDelete && p.runStatus === "Draft";
                return (
                  <tr key={p.id} className="transition-colors hover:bg-background dark:hover:bg-surface-muted">
                    <td className="px-3 py-3">
                      <input type="checkbox" checked={selected.has(p.id)} onChange={() => toggle(p.id)} aria-label={`Select payslip ${p.id}`} />
                    </td>
                    <td className="px-3 py-3 font-mono text-[11px] font-semibold text-foreground-muted">{p.payslipNumber || p.id}</td>
                    <td className="px-3 py-3 font-mono text-[11px] text-foreground-muted">{p.employeeCode || p.employeeId || "—"}</td>
                    <td className="px-3 py-3">
                      <button type="button" onClick={() => onView(p)} className="text-left font-semibold text-foreground hover:text-primary">{p.employee}</button>
                    </td>
                    <td className="px-3 py-3 text-foreground-muted">{p.department || "—"}</td>
                    <td className="px-3 py-3 text-foreground-muted">{p.period}</td>
                    <td className="px-3 py-3 text-foreground-muted">{p.payDate || "—"}</td>
                    <td className="px-3 py-3 text-right text-foreground">{formatCurrency(p.salary || 0, currency)}</td>
                    <td className="px-3 py-3 text-right text-foreground-muted">{formatCurrency(p.totalDeductions || 0, currency)}</td>
                    <td className="px-3 py-3 text-right font-bold text-foreground">{formatCurrency(p.netPay || 0, currency)}</td>
                    <td className="px-3 py-3 text-foreground-muted">{currency}</td>
                    <td className="px-3 py-3">
                      <span className={`whitespace-nowrap rounded-full px-2.5 py-1 text-[10px] font-bold ${LIFECYCLE_STYLE[lifecycle] || "bg-surface-muted text-foreground-muted"}`}>{lifecycle}</span>
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex items-center gap-0.5">
                        <IconButton label="View details" onClick={() => onView(p)}><Eye size={13} /></IconButton>
                        <IconButton label="Preview the payslip PDF (new tab)" busy={busy === `preview-${p.id}`} onClick={() => act("preview", p)}><FileSearch size={13} /></IconButton>
                        <IconButton label="Download PDF" busy={busy === `download-${p.id}`} onClick={() => act("download", p)}><Download size={13} /></IconButton>
                        <IconButton label="Print" onClick={() => onView(p, { print: true })}><Printer size={13} /></IconButton>
                        <IconButton label={lifecycle === LIFECYCLE.PUBLISHED ? "Email payslip to employee" : "Email — only published payslips (run Paid or Closed)"}
                          disabled={lifecycle !== LIFECYCLE.PUBLISHED} busy={busy === `email-${p.id}`} onClick={() => act("email", p)}><Mail size={13} /></IconButton>
                        <IconButton label={onHistory ? "View history (previous payslip, approval)" : "View history"} disabled={!onHistory}
                          onClick={() => onHistory?.(p)}><History size={13} /></IconButton>
                        {onRevise && lifecycle === LIFECYCLE.PUBLISHED && (
                          <IconButton label="Cancel or supersede (published payslip)" danger onClick={() => onRevise(p)}><Ban size={13} /></IconButton>
                        )}
                        {canDelete && (
                          <IconButton label="Delete (Draft run only)" danger onClick={() => onDelete([p], () => toggle(p.id))}><Trash2 size={13} /></IconButton>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {result.total > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-2.5 text-[12px] text-foreground-muted">
          <span>{(page - 1) * pageSize + 1}–{Math.min(page * pageSize, result.total)} of {result.total}</span>
          <div className="flex items-center gap-2">
            <select aria-label="Rows per page" value={pageSize} onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }} className={selectCls}>
              {PAGE_SIZES.map((n) => <option key={n} value={n}>{n} / page</option>)}
            </select>
            <button type="button" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Previous</button>
            <span>Page {page} of {pages}</span>
            <button type="button" disabled={page >= pages || loading} onClick={() => setPage(page + 1)} className="rounded-[8px] px-2 py-1 hover:bg-surface-muted disabled:opacity-40">Next</button>
          </div>
        </div>
      )}
    </div>
  );
}

function IconButton({ label, onClick, disabled, busy, danger, children }) {
  return (
    <button type="button" title={label} aria-label={label} onClick={onClick} disabled={disabled || busy}
      className={`rounded-[8px] p-1.5 transition-colors disabled:cursor-not-allowed disabled:opacity-35 ${
        danger ? "text-foreground-muted hover:bg-error/10 hover:text-error" : "text-foreground-muted hover:bg-surface-muted hover:text-foreground"}`}>
      {busy ? <span className="block h-[13px] w-[13px] animate-spin rounded-full border-2 border-current border-t-transparent" /> : children}
    </button>
  );
}
