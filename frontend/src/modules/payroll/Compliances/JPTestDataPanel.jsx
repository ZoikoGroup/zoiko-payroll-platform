import { useState } from "react";
import Modal from "../../../components/Modal";
import { approveAllJpTestRecords, createJpTestDrafts, getJpTestDataPlan } from "../../../service/payrollService";
import { card, useLoad } from "../../../components/jurisdiction/japan/jpFormat";
import { btn } from "../../../components/jurisdiction/japan/JPRecordSection";

// Test-organization data filler for Japan. Shown ONLY for an organization a Super Admin has marked as a test organization (any other organization is
// refused by the server and this panel renders nothing). Creates DRAFT records for every active Japan employee (skipping what exists), then
// "Approve all" uses the normal approval: you created the records, so you confirm that you approve them yourself (recorded as SELF-APPROVED).

export default function JPTestDataPanel() {
  const [plan, planError, , refresh] = useLoad(getJpTestDataPlan);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);
  const [dialog, setDialog] = useState(false);
  const [checked, setChecked] = useState(false);

  if (planError || !plan) return null;                 // a real (non-test) organization is refused by the server: show nothing
  const failText = (e) => e?.response?.data?.detail || e?.message || "The action failed.";

  async function create() {
    setBusy(true); setError(null); setMessage(null);
    try {
      const out = await createJpTestDrafts();
      setMessage(`${out.created} DRAFT record(s) created (labelled TEST). Existing records were left alone.`);
      refresh();
    } catch (e) { setError(failText(e)); }
    setBusy(false);
  }

  async function approveAll() {
    setBusy(true); setError(null); setMessage(null);
    try {
      const out = await approveAllJpTestRecords(true);
      setMessage(`${out.approved} record(s) approved (SELF-APPROVED where you created them).${out.failed?.length ? ` ${out.failed.length} could not be approved: ${out.failed.map((f) => f.reason).join("; ")}` : ""}`);
      setDialog(false);
      refresh();
    } catch (e) { setError(failText(e)); }
    setBusy(false);
  }

  return (
    <section className={card} data-testid="jp-test-data">
      <h3 className="text-[14px] font-semibold text-foreground">Test organization: fill Japan data</h3>
      <p className="mt-1 text-[12px] text-foreground-muted">
        This organization is marked as a TEST organization. One click creates DRAFT records for every active Japan employee: worker tax profile (PRIMARY,
        resident), social-insurance enrolment (SMR grade from the TEST pack by monthly salary), employment-insurance profile and a synthetic resident-tax
        notice, plus the employer registration and work conditions if missing. Everything is labelled TEST - not statutory.
      </p>
      {!plan.testPackLoaded && <p role="alert" className="mt-2 text-[12px] text-error">The TEST pack is not loaded. A Super Admin loads it under Compliance &gt; Japan &gt; Test mode.</p>}
      <p className="mt-2 text-[12px] text-foreground" data-testid="jp-test-data-counts">
        {plan.employees} active Japan employee(s): {plan.create.length} record(s) to create, {plan.skip.length} already present.
      </p>
      {plan.problems.length > 0 && <ul className="mt-1 list-disc pl-5 text-[12px] text-error">{plan.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      {error && <p role="alert" className="mt-1 text-[12px] text-error">{error}</p>}
      {message && <p role="status" className="mt-1 text-[12px] text-success">{message}</p>}
      <div className="mt-2 flex gap-2">
        <button type="button" className={btn} disabled={busy || !plan.testPackLoaded || plan.create.length === 0} onClick={create}>Create DRAFT records</button>
        <button type="button" className={btn} disabled={busy} onClick={() => { setChecked(false); setDialog(true); }}>Approve all</button>
      </div>
      {dialog && (
        <Modal title="Approve all Japan test records?" onClose={() => setDialog(false)}>
          <div className="space-y-3" data-testid="jp-test-approve-dialog">
            <p className="text-[13px] text-foreground">You created these records. Approve them yourself? Each approval is audited as SELF-APPROVED.</p>
            <label className="flex items-start gap-2 text-[13px] text-foreground">
              <input type="checkbox" className="mt-0.5" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
              <span>I know these are synthetic TEST records and approve them myself.</span>
            </label>
            <div className="flex justify-end gap-2">
              <button type="button" className={btn} onClick={() => setDialog(false)}>Cancel</button>
              <button type="button" className={btn} disabled={!checked || busy} onClick={approveAll}>Approve all</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  );
}
