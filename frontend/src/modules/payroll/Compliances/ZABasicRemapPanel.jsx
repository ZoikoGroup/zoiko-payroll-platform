import { useState } from "react";
import { normaliseZaBasic } from "../../../service/payrollService";
import { card } from "../../../components/jurisdiction/southAfrica/zaFormat";

const btn = "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[12px] font-semibold text-foreground disabled:opacity-60";

// South Africa has no HRA / special-allowance split. Employees saved with an invented split carry a remainder that the calculation treats as
// OTHER_EARNINGS (PAYE treatment under review), which blocks the run. This lists them first, and only then, on confirmation, records the whole
// salary as Basic. Every change is audited; the salary itself is never changed.
export default function ZABasicRemapPanel() {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(apply) {
    setBusy(true); setError("");
    try { setResult(await normaliseZaBasic(apply)); } catch (e) { setError(e.message || "Could not check the salary structure."); } finally { setBusy(false); }
  }

  const rows = result?.employees || [];
  return (
    <section className={card} data-testid="za-basic-remap">
      <h3 className="text-[14px] font-semibold text-foreground">Salary structure check (Basic vs other earnings)</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        Finds employees whose stored Basic is below their salary. Payroll already pays the whole salary as one salary line, so this no longer blocks a run; it only tidies the stored record. Checking changes nothing.
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={btn} disabled={busy} onClick={() => run(false)}>Check employees</button>
        {result && !result.applied && rows.length > 0 && (
          <button type="button" className={btn} disabled={busy} onClick={() => {
            if (window.confirm(`Record the whole salary as Basic for ${rows.length} employee(s)? The change is audited.`)) run(true);
          }}>Set whole salary as Basic ({rows.length})</button>
        )}
      </div>
      {error && <p role="alert" className="mt-2 text-[12px] text-danger">{error}</p>}
      {result && (
        <div className="mt-3 text-[12px] text-foreground" data-testid="za-basic-remap-result">
          <p>{result.applied ? `Updated ${rows.length} employee(s).` : rows.length ? `${rows.length} employee(s) need this.` : "Every South Africa employee's Basic covers the salary."}</p>
          {rows.map((r) => (
            <div key={r.employee_id}>{r.employee_code}: Basic {r.old_basic} of {r.annual_salary} a year; R{r.monthly_other_earnings_removed} a month would be OTHER_EARNINGS.</div>
          ))}
        </div>
      )}
    </section>
  );
}
