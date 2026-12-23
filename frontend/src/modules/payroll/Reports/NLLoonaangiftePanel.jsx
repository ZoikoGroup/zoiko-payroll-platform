import { useState } from "react";
import { buildNlReturn, getNlReturn, listNlReturns, reconcileNlReturn } from "../../../service/payrollService";
import { Field, Messages, Table, btn, btnPrimary, card, input, useAction, useLoad } from "../../../components/jurisdiction/netherlands/nlShared";
import { LoadingLine, formatDate, formatMoney, statusLabel } from "./reportsUi";

// Netherlands payroll-tax returns (loonaangifte, ZP-NL-ENG-001 §13). Returns
// are BUILT from committed payroll only and reconciled against it; the totals
// are the server's. Filing through Digipoort stays locked until gate G3, so
// there is deliberately no "file" button here. Also shown in the NL
// Compliance Centre.
const money = (v) => (v == null ? "—" : formatMoney(v, "EUR"));
const TOTAL_LABELS = {
  total_wage_tax: "Loonheffing", total_awf: "AWf premium", total_aof: "Aof premium", total_wko: "Wko premium",
  total_whk: "Whk premium", total_zvw_employer: "Zvw (employer)", total_zvw_employee: "Zvw (employee)",
  total_payable: "Total payable",
};
const totalLabel = (key) => TOTAL_LABELS[key] || statusLabel(key.replace(/^total_/, ""));
const MISMATCH = "Return totals do not match committed payroll: ";

// The reconcile endpoint answers { status, deltas } on a match and raises with
// the deltas as JSON on a mismatch; both become one labelled result.
function readMismatch(message) {
  if (!message?.startsWith(MISMATCH)) return null;
  try { return JSON.parse(message.slice(MISMATCH.length)); } catch { return null; }
}

function YearInput({ value, onCommit }) {
  const [draft, setDraft] = useState(String(value));
  const commit = () => { if (/^\d{4}$/.test(draft) && draft !== String(value)) onCommit(Number(draft)); };
  return (
    <input type="number" className={input} value={draft} onChange={(e) => setDraft(e.target.value)}
      onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(); } }} />
  );
}

export default function NLLoonaangiftePanel() {
  const year = new Date().getFullYear();
  const [taxYear, setTaxYear] = useState(year);
  const [returns, loadError, loading, reload] = useLoad(() => listNlReturns(taxYear), [taxYear]);
  const [period, setPeriod] = useState("");
  const [returnType, setReturnType] = useState("REGULAR");
  const [detail, setDetail] = useState(null);
  const [report, setReport] = useState(null);
  const { run, error, notice, busy } = useAction(reload);

  const build = (e) => {
    e.preventDefault();
    run(() => buildNlReturn({ tax_year: Number(taxYear), period_code: period.trim(), return_type: returnType }),
      `Return ${period} built from committed payroll.`);
  };
  const open = (r) => run(async () => setDetail(await getNlReturn(r.id)));
  const reconcile = (r) => run(async () => {
    try {
      await reconcileNlReturn(r.id);
      setReport({ period: r.period_code, deltas: null });
    } catch (err) {
      const deltas = readMismatch(err?.message);
      if (!deltas) throw err;
      setReport({ period: r.period_code, deltas });
      reload();
    }
  });

  return (
    <div className="flex flex-col gap-4">
      <div className="rounded-xl border border-warning/30 bg-warning/10 px-4 py-3 text-[12px] text-foreground">
        Filing with the Belastingdienst (Digipoort) is not available yet — returns can be built and reconciled here,
        then filed outside Zoiko.
      </div>
      <Messages error={loadError || error} notice={notice} />
      <form onSubmit={build} className={`${card} flex flex-wrap items-end gap-3`} aria-label="Build a payroll-tax return">
        <Field label="Tax year">
          <YearInput value={taxYear} onCommit={setTaxYear} />
        </Field>
        <Field label="Period code">
          <input required className={input} placeholder={`${year}03`} value={period} onChange={(e) => setPeriod(e.target.value)} />
        </Field>
        <Field label="Return type">
          <select className={input} value={returnType} onChange={(e) => setReturnType(e.target.value)}>
            <option value="REGULAR">Regular — from committed payroll</option>
            <option value="NIL">Nil — no payroll this period</option>
            <option value="ZERO">Zero</option>
          </select>
        </Field>
        <button type="submit" className={btnPrimary} disabled={busy}>Build return</button>
      </form>
      <div className={card}>
        {loading && !returns ? <LoadingLine>Loading returns…</LoadingLine> : (
          <Table
            rows={loadError ? [] : returns}
            empty={loadError ? "Returns could not be loaded." : `No returns built for ${taxYear}.`}
            columns={[
              { key: "period_code", label: "Period" },
              { key: "return_type", label: "Type", render: (r) => statusLabel(r.return_type) },
              { key: "version", label: "Version" },
              { key: "status", label: "Status", render: (r) => statusLabel(r.status) },
              { key: "due_date", label: "Due", render: (r) => formatDate(r.due_date) },
              { key: "total_wage_tax", label: "Loonheffing", render: (r) => money(r.total_wage_tax) },
              { key: "total_payable", label: "Total payable", render: (r) => money(r.total_payable) },
              { key: "journal_reconciled", label: "Reconciled", render: (r) => (r.journal_reconciled ? "Yes" : "No") },
              {
                key: "actions", label: "Actions", render: (r) => (
                  <div className="flex gap-2">
                    <button type="button" className={btn} onClick={() => open(r)} disabled={busy} aria-label={`Employee lines for ${r.period_code}`}>Lines</button>
                    <button type="button" className={btn} onClick={() => reconcile(r)} disabled={busy} aria-label={`Reconcile ${r.period_code}`}>Reconcile</button>
                  </div>
                ),
              },
            ]}
          />
        )}
      </div>
      {report && (
        <div className={card} role="status">
          <div className="mb-2 flex items-center justify-between">
            <h4 className="text-[13px] font-semibold text-foreground">Reconciliation — {report.period}</h4>
            <button type="button" className={btn} onClick={() => setReport(null)}>Close</button>
          </div>
          {!report.deltas ? (
            <p className="text-[12px] font-semibold text-success">The return matches committed payroll.</p>
          ) : (
            <>
              <p className="mb-2 text-[12px] font-semibold text-error">The return does not match committed payroll. Rebuild it after checking the period&apos;s payroll.</p>
              <Table
                rowKey={(r) => r.key}
                rows={Object.entries(report.deltas).map(([key, d]) => ({ key, ...d }))}
                columns={[
                  { key: "key", label: "Total", render: (r) => totalLabel(r.key) },
                  { key: "actual", label: "On the return", render: (r) => money(r.actual) },
                  { key: "expected", label: "From payroll", render: (r) => money(r.expected) },
                  { key: "delta", label: "Difference", render: (r) => money(r.delta) },
                ]}
              />
            </>
          )}
        </div>
      )}
      {detail && (
        <div className={card}>
          <div className="mb-2 flex items-center justify-between">
            <h4 className="text-[13px] font-semibold text-foreground">Return {detail.period_code} — employee lines</h4>
            <button type="button" className={btn} onClick={() => setDetail(null)}>Close</button>
          </div>
          <Table
            rows={detail.lines}
            columns={[
              { key: "personnel_number", label: "Personnel no." },
              { key: "line_type", label: "Line", render: (l) => statusLabel(l.line_type) },
              { key: "wage_lb_phf", label: "Wage LB/PH", render: (l) => money(l.wage_lb_phf) },
              { key: "wage_sv", label: "Wage SV", render: (l) => money(l.wage_sv) },
              { key: "wage_zvw", label: "Wage Zvw", render: (l) => money(l.wage_zvw) },
              { key: "awf_class", label: "AWf" },
              { key: "wage_tax", label: "Loonheffing", render: (l) => money(l.wage_tax) },
              { key: "zvw", label: "Zvw", render: (l) => money(l.zvw) },
            ]}
          />
        </div>
      )}
    </div>
  );
}
