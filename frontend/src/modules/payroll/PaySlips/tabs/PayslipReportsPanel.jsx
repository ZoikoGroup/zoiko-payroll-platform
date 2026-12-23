import { useEffect, useState } from "react";
import { BarChart3, Download, Play } from "lucide-react";
import { LoadError } from "../../../../components/LoadState";
import { getPayslipReport, getPayslipReportCatalog } from "../../../../service/payrollService";
import { exportToCsv, exportToExcel, exportToPdf } from "../../../../utils/exportTable";
import { useToast } from "../../ToastContext";
import { btnGhost, btnPrimary, cardCls, EmptyRow, SectionHeader, selectCls } from "../PayslipsUi";
import { getCountryNameFromCode } from "../../../../utils/currency";

// Reports › Payslip reports (Payslips phase 7). Every report is built by the
// server from stored figures — live published payslips only, money per
// currency (never added across countries) — and exported here with the
// shared CSV / Excel / PDF helper. Nothing is computed in the browser.
const PREVIEW_ROWS = 100;
const NEEDS = { annual_statement: ["employeeId", "financialYear"] };

const fmt = (value, type) => {
  if (value === null || value === undefined || value === "") return "—";
  if (type === "money") return Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (type === "datetime") return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  return String(value);
};

export default function PayslipReportsPanel({ data }) {
  const { addToast } = useToast();
  const { facets = {}, employees = [] } = data || {};
  const [catalog, setCatalog] = useState({ loaded: false, items: [], error: null });
  const [report, setReport] = useState("register");
  const [filters, setFilters] = useState({ period: "", financialYear: "", department: "", country: "", employeeId: "" });
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getPayslipReportCatalog()
      .then((items) => { if (!cancelled) setCatalog({ loaded: true, items: items || [], error: null }); })
      .catch((err) => { if (!cancelled) setCatalog({ loaded: true, items: [], error: err.message || "Could not load reports." }); });
    return () => { cancelled = true; };
  }, []);

  const missing = (NEEDS[report] || []).filter((k) => !filters[k]);
  const set = (key) => (e) => { setFilters((f) => ({ ...f, [key]: e.target.value })); setResult(null); };

  async function run() {
    setRunning(true);
    setError(null);
    try {
      const params = Object.fromEntries(Object.entries(filters).filter(([, v]) => v));
      setResult(await getPayslipReport(report, params));
    } catch (err) {
      setResult(null);
      setError(err.message || "The report could not be built.");
    } finally {
      setRunning(false);
    }
  }

  async function exportAs(kind) {
    if (!result?.rows?.length) { addToast?.("Nothing to export.", "error"); return; }
    const name = `payslips-${report}${filters.period ? `-${filters.period.replace(/\s+/g, "-")}` : ""}`;
    if (kind === "csv") exportToCsv(result.columns, result.rows, `${name}.csv`);
    try {
      if (kind === "xlsx") await exportToExcel(result.columns, result.rows, `${name}.xlsx`, "Report");
      if (kind === "pdf") await exportToPdf(result.title, result.columns, result.rows, `${name}.pdf`);
    } catch (err) {
      addToast?.(err?.message || "The file could not be exported.", "error");
    }
  }

  return (
    <div className={`${cardCls} p-5 space-y-4`}>
      <SectionHeader icon={BarChart3} title="Payslip reports"
        description="Built by the server from the stored payslip figures. Financial reports include live published payslips only (run Paid or Closed; cancelled and superseded payslips left out, so nothing is counted twice). Amounts stay in their own currency." />

      {catalog.error && <LoadError message={catalog.error} />}
      <div className="flex flex-wrap items-end gap-2">
        <select aria-label="Report" value={report} onChange={(e) => { setReport(e.target.value); setResult(null); }} className={selectCls}>
          {(catalog.items.length ? catalog.items : [{ id: "register", title: "Monthly payslip register" }]).map((c) => (
            <option key={c.id} value={c.id}>{c.title}</option>
          ))}
        </select>
        <select aria-label="Pay period" value={filters.period} onChange={set("period")} className={selectCls}>
          <option value="">All periods</option>
          {(facets.periods || []).map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select aria-label="Financial year" value={filters.financialYear} onChange={set("financialYear")} className={selectCls}>
          <option value="">{NEEDS[report]?.includes("financialYear") ? "Financial year…" : "All financial years"}</option>
          {(facets.financialYears || []).map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select aria-label="Department" value={filters.department} onChange={set("department")} className={selectCls}>
          <option value="">All departments</option>
          {(facets.departments || []).map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        {(facets.countries || []).length > 1 && (
          <select aria-label="Jurisdiction" value={filters.country} onChange={set("country")} className={selectCls}>
            <option value="">All jurisdictions</option>
            {facets.countries.map((p) => <option key={p} value={p}>{getCountryNameFromCode(p) || p}</option>)}
          </select>
        )}
        <select aria-label="Employee" value={filters.employeeId} onChange={set("employeeId")} className={selectCls}>
          <option value="">{NEEDS[report]?.includes("employeeId") ? "Employee…" : "All employees"}</option>
          {employees.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
        </select>
        <button type="button" className={btnPrimary} onClick={run} disabled={running || missing.length > 0}
          title={missing.length ? "The annual salary statement needs an employee and a financial year" : undefined}>
          <Play size={13} /> {running ? "Building…" : "Run report"}
        </button>
      </div>

      {error && <LoadError message={error} onRetry={run} />}

      {result && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[13px] font-semibold text-foreground">
              {result.title}{result.employee ? ` — ${result.employee}` : ""} · {result.rows.length} row(s)
            </p>
            <div className="flex gap-2">
              {["csv", "xlsx", "pdf"].map((k) => (
                <button key={k} type="button" className={btnGhost} onClick={() => exportAs(k)}>
                  <Download size={12} /> {k === "xlsx" ? "Excel" : k.toUpperCase()}
                </button>
              ))}
            </div>
          </div>
          {(result.notes || []).map((n) => <p key={n} className="text-[11px] text-foreground-muted">{n}</p>)}
          {(result.totals || []).length > 0 && (
            <div className="flex flex-wrap gap-2">
              {result.totals.map((t) => (
                <div key={t.currency} className="rounded-[10px] border border-border px-3 py-2 text-[12px]">
                  <span className="font-bold text-foreground">{t.currency}</span>
                  <span className="ml-2 text-foreground-muted">gross {fmt(t.gross, "money")} · deductions {fmt(t.deductions, "money")} · net {fmt(t.net, "money")}</span>
                </div>
              ))}
            </div>
          )}
          {result.rows.length === 0 ? (
            <EmptyRow icon={BarChart3} title="No rows" text="Nothing matches these filters." />
          ) : (
            <div className="overflow-x-auto rounded-[12px] border border-border">
              <table className="w-full min-w-[720px] text-left text-[12px]">
                <thead className="bg-surface-muted/60 text-[11px] uppercase tracking-wider text-foreground-muted">
                  <tr>{result.columns.map((c) => <th key={c.key} className={`px-3 py-2 ${c.type === "money" || c.type === "number" ? "text-right" : ""}`}>{c.label}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {result.rows.slice(0, PREVIEW_ROWS).map((row, i) => (
                    <tr key={i}>
                      {result.columns.map((c) => (
                        <td key={c.key} className={`px-3 py-2 ${c.type === "money" || c.type === "number" ? "text-right text-foreground" : "text-foreground-muted"}`}>
                          {fmt(row[c.key], c.type)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
              {result.rows.length > PREVIEW_ROWS && (
                <p className="border-t border-border px-3 py-2 text-[11px] text-foreground-muted">
                  Showing the first {PREVIEW_ROWS} rows — the export contains all {result.rows.length}.
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
