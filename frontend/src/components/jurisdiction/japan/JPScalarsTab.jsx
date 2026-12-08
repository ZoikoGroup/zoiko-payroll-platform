import { useEffect, useState } from "react";
import Modal from "../../Modal";
import { getJpScalars, setJpScalar } from "../../../service/superAdminService";
import { inputClass, labelClass } from "../constants";
import { ErrorNote } from "../new_zealand/nzShared";
import { card } from "./jpFormat";
import JPGovernanceFields from "./JPGovernanceFields";
import { governanceProblem } from "./jpGovernance";
import { Table } from "./jpShared";

// The jp_* parameters (rates, amounts, day counts, policy choices). Text values come only from the engine's vocabulary; a
// policy the engine has no vocabulary for can only be recorded as NOT_SUPPORTED. A value cannot be saved without its source.

const NOT_SUPPORTED = "NOT_SUPPORTED";

function shown(row) {
  if (row.notConfigured) return <span className="text-warning">Not configured</span>;
  if (row.kind === "text") return row.textValue;
  if (row.kind === "pct_pair") return `Employee ${row.employeeRatePct}% / Employer ${row.employerRatePct}%`;
  if (row.kind === "pct_total") return `${row.flatAmount}% total`;
  return row.flatAmount;
}

function EditModal({ row, sources, onClose, onSaved }) {
  const [values, setValues] = useState({
    textValue: row.textValue && row.textValue !== "PENDING_G1" ? row.textValue : "", flatAmount: row.flatAmount ?? "",
    employeeRatePct: row.employeeRatePct ?? "", employerRatePct: row.employerRatePct ?? "",
  });
  const [gov, setGov] = useState({});
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const set = (name) => (e) => setValues({ ...values, [name]: e.target.value });
  async function save() {
    const problem = governanceProblem(gov);
    if (problem) { setError(problem); return; }
    setSaving(true);
    setError(null);
    const body = row.kind === "text" ? { textValue: values.textValue }
      : row.kind === "pct_pair" ? { employeeRatePct: values.employeeRatePct, employerRatePct: values.employerRatePct }
      : { flatAmount: values.flatAmount };
    try { await setJpScalar(row.id, { ...body, sourceRef: gov.sourceRef, reason: gov.reason }); onSaved(); }
    catch (err) { setError(err.message || "The change was refused."); }
    finally { setSaving(false); }
  }
  const choices = row.onlyNotSupported ? [NOT_SUPPORTED] : row.vocabulary;
  return (
    <Modal title={row.key} onClose={onClose} maxWidth="max-w-lg">
      <div className="space-y-3" data-testid="jp-scalar-editor">
        <p className="text-[12px] text-foreground-muted">{row.label}</p>
        {row.onlyNotSupported && (
          <p className="rounded-lg border border-warning/40 bg-warning/10 p-2 text-[12px] text-foreground-secondary">
            The engine has no vocabulary for this policy yet, so the only value that can be recorded is NOT_SUPPORTED.
          </p>
        )}
        {row.kind === "text" && (choices.length ? (
          <div>
            <label className={labelClass}>Value</label>
            <select className={inputClass} value={values.textValue} onChange={set("textValue")} data-testid="jp-scalar-text">
              <option value="">Select…</option>
              {choices.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
        ) : (
          <div>
            <label className={labelClass}>Value (as the source states it)</label>
            <input className={inputClass} value={values.textValue} onChange={set("textValue")} data-testid="jp-scalar-text" />
          </div>
        ))}
        {(row.kind === "amount" || row.kind === "pct_total") && (
          <div>
            <label className={labelClass}>{row.kind === "pct_total" ? "Total rate (percent)" : "Value"}</label>
            <input className={inputClass} value={values.flatAmount} onChange={set("flatAmount")} data-testid="jp-scalar-amount" />
          </div>
        )}
        {row.kind === "pct_pair" && (
          <div className="grid grid-cols-2 gap-3">
            <div><label className={labelClass}>Employee %</label><input className={inputClass} value={values.employeeRatePct} onChange={set("employeeRatePct")} /></div>
            <div><label className={labelClass}>Employer %</label><input className={inputClass} value={values.employerRatePct} onChange={set("employerRatePct")} /></div>
          </div>
        )}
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

export default function JPScalarsTab({ pack }) {
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [editing, setEditing] = useState(null);
  const [onlyMissing, setOnlyMissing] = useState(true);
  const [tick, setTick] = useState(0);
  const load = () => setTick((n) => n + 1);
  useEffect(() => {
    if (!pack?.id) return undefined;
    let ignore = false;
    getJpScalars(pack.id)
      .then((v) => { if (!ignore) { setView(v); setError(null); } })
      .catch((e) => { if (!ignore) setError(e.message || "Could not load."); });
    return () => { ignore = true; };
  }, [pack?.id, tick]);

  if (!pack) return <p className="text-[12px] text-foreground-muted">Select the Japan pack first.</p>;
  if (error) return <ErrorNote message={error} />;
  if (!view) return <p className="text-[12px] text-foreground-muted">Loading…</p>;
  const draft = view.status === "Draft";
  const rows = view.rows.filter((r) => !onlyMissing || r.notConfigured);
  return (
    <div className={card} data-testid="jp-scalars">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold text-foreground">Parameters</h3>
        <label className="flex items-center gap-2 text-[12px] text-foreground-secondary">
          <input type="checkbox" checked={onlyMissing} onChange={(e) => setOnlyMissing(e.target.checked)} /> Not configured only
        </label>
      </div>
      {!draft && <p className="mb-2 text-[12px] text-foreground-muted">This pack is {view.status}: parameters change in a Draft pack only.</p>}
      <Table rows={rows} empty="Every parameter has a value." columns={[
        { label: "Parameter", render: (r) => r.label },
        { label: "Key", render: (r) => <span className="font-mono text-[11px] text-foreground-muted">{r.key}</span> },
        { label: "Value", render: shown },
        { label: "", render: (r) => (
          <button type="button" disabled={!draft} onClick={() => setEditing(r)} data-testid={`jp-scalar-edit-${r.key}`}
            className="rounded-lg border border-border px-2 py-1 text-[11px] font-semibold text-foreground-secondary hover:bg-surface-muted disabled:opacity-50">Set</button>) },
      ]} />
      {editing && <EditModal row={editing} sources={view.sources} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); load(); }} />}
    </div>
  );
}
