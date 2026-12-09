import { useState } from "react";
import Modal from "../../../components/Modal";
import { createZaTestProfiles, getZaTestDataPlan } from "../../../service/payrollService";
import { useLoad } from "../../../components/jurisdiction/southAfrica/zaFormat";

const btn = "inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-[12px] font-semibold text-foreground disabled:opacity-60";

// Test-organization filler for Hong Kong. Shown ONLY for an organization a Super Admin has marked as a test organization: any other organization is
// refused by the server (403) and this panel renders nothing. The plan is read first and shown before anything is written.
export default function ZATestDataPanel() {
  // useLoad returns [data, error, loading, reload] (an array).
  const [plan, planError, , refresh] = useLoad(getZaTestDataPlan);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);
  const [dialog, setDialog] = useState(false);

  if (planError || !plan) return null;
  const dobCount = plan.create.filter((i) => i.setsDateOfBirth).length;

  async function confirm() {
    setBusy(true); setError(null); setMessage(null);
    try {
      const out = await createZaTestProfiles();
      setMessage(`${out.created} TEST statutory profile(s) recorded. Employees that already had a profile were left alone.`);
      setDialog(false);
      refresh();
    } catch (e) { setError(e?.message || "The action failed."); }
    setBusy(false);
  }

  return (
    <section className="mt-4 rounded-xl border border-border p-4" data-testid="za-test-data">
      <h3 className="text-[14px] font-semibold text-foreground">Test organization: fill TEST ZA profiles</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        This organization is marked as a TEST organization. One action records a default statutory profile for every active Hong Kong employee that has none.
        Synthetic values, labelled TEST, never the company&apos;s facts.
      </p>
      <p className="mt-2 text-[12px] text-foreground" data-testid="za-test-data-counts">
        {plan.create.length} employee(s) would get a profile, {plan.skip.length} already have one.
      </p>
      {error && <p role="alert" className="mt-1 text-[12px] text-error">{error}</p>}
      {message && <p role="status" className="mt-1 text-[12px] text-success">{message}</p>}
      <button type="button" className={`${btn} mt-2`} disabled={busy || plan.create.length === 0} onClick={() => setDialog(true)}>Fill TEST ZA profiles</button>
      {dialog && (
        <Modal title="Fill TEST ZA profiles?" onClose={() => setDialog(false)}>
          <div className="space-y-3" data-testid="za-test-data-preview">
            <p className="text-[13px] text-foreground">{plan.create.length} employee(s): {plan.create.map((i) => `${i.employee} (${i.employeeCode}, from ${i.effectiveFrom})`).join("; ")}</p>
            <p className="text-[13px] text-foreground">
              Each gets: STANDARD, RESIDENT, not a director, no medical scheme, travel allowance business use under 80%, not UIF-excluded, no ETI, not SEZ, evidence TEST.
              {dobCount > 0 ? ` A date of birth is set for ${dobCount} employee(s) whose date of birth is empty: from the SA ID number where it is valid, otherwise a synthetic 1990-01-01 (labelled TEST).` : " No date of birth is changed."}
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" className={btn} onClick={() => setDialog(false)}>Cancel</button>
              <button type="button" className={btn} disabled={busy} onClick={confirm}>Fill TEST ZA profiles</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}
