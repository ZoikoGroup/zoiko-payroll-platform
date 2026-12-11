import { useState } from "react";
import { diagnoseJpTaxProfiles, discardJpDraft } from "../../../service/payrollService";
import { card, th, td } from "../../../components/jurisdiction/japan/jpFormat";
import { btn } from "../../../components/jurisdiction/japan/JPRecordSection";

const WHAT_TO_DO = {
  COVERED: "Nothing to do: payroll uses the version in force on this date.",
  AMBIGUOUS: "More than one version covers this date. Needs a manual correction.",
  STARTS_AFTER_PAY_DATE: "Approved profile starts after this date. The import cannot add an earlier-dated version; ask support.",
  DRAFT_ONLY: "A draft is waiting. Approve it under Employee records.",
  NO_PROFILE: "No profile at all. Use \"Worker tax profiles: import\" below.",
};

// Read-only check: for one pay date, why each Japan employee's worker tax profile does or does not resolve. The only write is
// discarding a DRAFT that was never approved (a draft is never read by a calculation).
export default function JPProfileCheckPanel() {
  const [payDate, setPayDate] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function check(date = payDate) {
    if (!date) return;
    setBusy(true); setError("");
    try { setResult(await diagnoseJpTaxProfiles(date)); } catch (e) { setError(e.message || "Could not check the profiles."); } finally { setBusy(false); }
  }

  async function discard(id) {
    if (!window.confirm("Discard this draft? It was never approved, so no calculation has used it. This cannot be undone.")) return;
    setBusy(true); setError("");
    try { await discardJpDraft("worker-tax-profile", id); await check(); } catch (e) { setError(e.message || "Could not discard the draft."); setBusy(false); }
  }

  return (
    <section className={card} data-testid="jp-profile-check">
      <h3 className="text-[14px] font-semibold text-foreground">Check profiles for a pay date</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        Shows, for every Japan employee, whether a worker tax profile is in force on the pay date and what to do if not. Nothing is changed by the check.
      </p>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="text-[12px] text-foreground">Pay date
          <input type="date" className="ml-2 rounded border border-border px-2 py-1 text-[12px]" value={payDate} onChange={(e) => setPayDate(e.target.value)} aria-label="Pay date" />
        </label>
        <button type="button" className={btn} disabled={!payDate || busy} onClick={() => check()}>Check profiles</button>
      </div>
      {error && <p role="alert" className="mt-2 text-[12px] text-danger">{error}</p>}
      {result && (
        <div className="mt-3">
          <p className="text-[12px] text-foreground" data-testid="jp-profile-check-counts">
            {Object.entries(result.counts || {}).map(([k, n]) => `${k.replace(/_/g, " ").toLowerCase()}: ${n}`).join(" · ") || "No active Japan employees."}
          </p>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full">
              <thead><tr><th className={th}>Employee</th><th className={th}>Status</th><th className={th}>Versions</th><th className={th}>What to do</th></tr></thead>
              <tbody>
                {result.employees.map((r) => (
                  <tr key={r.employee_id} className="border-t border-border">
                    <td className={td}>{r.name} <span className="text-foreground-muted">({r.code})</span></td>
                    <td className={td}>{r.state.replace(/_/g, " ")}</td>
                    <td className={td}>{r.versions.length ? r.versions.map((v) => <div key={v}>{v}</div>) : "-"}
                      {r.duplicate_same_date.length > 0 && <div className="text-warning">Two live versions share {r.duplicate_same_date.join(", ")}</div>}
                    </td>
                    <td className={td}>{WHAT_TO_DO[r.state]}
                      {r.duplicate_same_date.length > 0 && r.draft_ids.map((id) => (
                        <div key={id}><button type="button" className={btn} disabled={busy} onClick={() => discard(id)}>Discard draft #{id}</button></div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
