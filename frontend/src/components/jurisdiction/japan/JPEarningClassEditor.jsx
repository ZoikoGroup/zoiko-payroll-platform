import { useEffect, useState } from "react";
import Modal from "../../Modal";
import EarningClassMatrix from "../EarningClassMatrix";
import { getJpEarningClasses, setJpEarningClass } from "../../../service/superAdminService";
import { inputClass, labelClass } from "../constants";
import { ErrorNote } from "../new_zealand/nzShared";
import { card } from "./jpFormat";
import JPGovernanceFields from "./JPGovernanceFields";
import { governanceProblem } from "./jpGovernance";
import { Table } from "./jpShared";

// Earning classification (JP-018): the REVIEW rows are set here, each with a source reference and a reason, in a Draft pack.
// The rows the specification already decided are locked. A change is an unsigned edit of the Draft pack: a second Super Admin
// approves the pack. REVIEW still blocks any calculation in which that component is non-zero.

function EditModal({ row, sources, onClose, onSaved }) {
  const [treatment, setTreatment] = useState(row.treatment);
  const [gov, setGov] = useState({});
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  async function save() {
    const problem = governanceProblem(gov);
    if (problem) { setError(problem); return; }
    setSaving(true);
    setError(null);
    try { await setJpEarningClass(row.id, { treatment, sourceRef: gov.sourceRef, reason: gov.reason }); onSaved(); }
    catch (err) { setError(err.message || "The change was refused."); }
    finally { setSaving(false); }
  }
  return (
    <Modal title={`${row.obligation} · ${row.component}`} onClose={onClose} maxWidth="max-w-lg">
      <div className="space-y-3" data-testid="jp-earning-editor">
        <p className="text-[12px] text-foreground-muted">{row.label}</p>
        <div>
          <label className={labelClass}>Treatment</label>
          <select className={inputClass} value={treatment} onChange={(e) => setTreatment(e.target.value)} data-testid="jp-earning-treatment">
            {row.allowed.map((t) => <option key={t} value={t}>{t}{t === "REVIEW" ? " (blocks until classified)" : ""}</option>)}
          </select>
        </div>
        <JPGovernanceFields value={gov} onChange={setGov} sources={sources} />
        <ErrorNote message={error} />
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-1.5 text-xs font-semibold text-foreground-secondary">Cancel</button>
          <button type="button" onClick={save} disabled={saving} className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Save to Draft pack</button>
        </div>
      </div>
    </Modal>
  );
}

export default function JPEarningClassEditor({ pack }) {
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [editing, setEditing] = useState(null);
  const [tick, setTick] = useState(0);
  const load = () => setTick((n) => n + 1);
  useEffect(() => {
    if (!pack?.id) return undefined;
    let ignore = false;
    getJpEarningClasses(pack.id)
      .then((v) => { if (!ignore) { setView(v); setError(null); } })
      .catch((e) => { if (!ignore) setError(e.message || "Could not load."); });
    return () => { ignore = true; };
  }, [pack?.id, tick]);

  if (!pack) return <p className="text-[12px] text-foreground-muted">Select the Japan pack first.</p>;
  if (error) return <ErrorNote message={error} />;
  if (!view) return <p className="text-[12px] text-foreground-muted">Loading…</p>;
  const draft = view.status === "Draft";
  const slabs = view.rows.map((r) => ({ ruleType: "JP_EARNING_CLASS", taxRegime: r.obligation, filingStatus: r.component,
    assessmentBasis: r.treatment, rateLabel: r.label }));
  return (
    <div className="space-y-4" data-testid="jp-earning-classes">
      <EarningClassMatrix slabs={slabs} ruleType="JP_EARNING_CLASS"
        title="Earning classification (WHT / SI / EI / overtime base / minimum wage)"
        description={`Each obligation has its own base (JP-018). ${view.reviewCount} row(s) are still REVIEW and block a live calculation until classified from a signed source.`}
        obligations={["WHT", "SI", "EI", "OT_BASE", "MIN_WAGE"]}
        componentOrder={["SALARY", "OVERTIME", "ALLOWANCE", "COMMUTING_ALLOWANCE", "BONUS", "OTHER_EARNINGS"]} />
      <div className={card}>
        <h3 className="mb-2 text-[14px] font-semibold text-foreground">Treatments</h3>
        {!draft && <p className="mb-2 text-[12px] text-foreground-muted">This pack is {view.status}: treatments change in a Draft pack only.</p>}
        <Table rows={view.rows} columns={[
          { label: "Obligation", render: (r) => r.obligation },
          { label: "Component", render: (r) => r.component },
          { label: "Treatment", render: (r) => r.treatment },
          { label: "", render: (r) => (r.locked
            ? <span className="text-[11px] text-foreground-muted" title={r.lockedReason}>Locked (specification)</span>
            : <button type="button" disabled={!draft} onClick={() => setEditing(r)}
                className="rounded-lg border border-border px-2 py-1 text-[11px] font-semibold text-foreground-secondary hover:bg-surface-muted disabled:opacity-50"
                data-testid={`jp-earning-edit-${r.obligation}-${r.component}`}>Set</button>) },
        ]} />
      </div>
      {editing && <EditModal row={editing} sources={view.sources} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />}
    </div>
  );
}
