import { useMemo, useState } from "react";
import { CheckCircle2, X } from "lucide-react";
import { bulkUpdateEmployees } from "../../../service/payrollService";
import { bulkRowFor, fieldHeading, specFor, validateOneField } from "./fillInSheet";

// Bulk edit of the employee facts a readiness card says are missing. The fields come from the card (the engine's / validator's own list),
// the inputs from the same field specs the employee form uses. Select employees, set a value for all of them, override one employee if
// needed, review, save. A suggestion (a value the existing data maps to unambiguously) is only OFFERED: it fills the form when the admin
// clicks it and is saved only when the admin presses Save. Only the checked employees and only the fields with a value are sent.
const inputCls = "w-full rounded-[10px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:outline-none focus:ring-2 focus:ring-primary/30";

function FieldInput({ country, fieldKey, value, onChange, placeholder }) {
  const spec = specFor(country, fieldKey);
  if (spec?.choices) {
    return (
      <select className={inputCls} value={value || ""} onChange={(e) => onChange(e.target.value)} aria-label={fieldHeading(country, fieldKey)}>
        <option value="">{placeholder || "choose…"}</option>
        {[...new Set(spec.choices)].map((c) => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  }
  return <input className={inputCls} value={value || ""} placeholder={placeholder || spec?.placeholder || ""} onChange={(e) => onChange(e.target.value)} aria-label={fieldHeading(country, fieldKey)} />;
}

export default function ReadinessBulkEditDialog({ task, country, onClose, onSaved }) {
  const fields = task.fields || [];
  const employees = useMemo(() => task.employees || [], [task]);
  const [selected, setSelected] = useState(() => new Set(employees.map((e) => e.employeeId)));
  const [common, setCommon] = useState({});
  const [overrides, setOverrides] = useState({});      // { employeeId: { field: value } }
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  const valueFor = (empId, f) => (overrides[empId]?.[f] ?? common[f] ?? "");
  const setOverride = (empId, f, v) => setOverrides((o) => ({ ...o, [empId]: { ...(o[empId] || {}), [f]: v } }));
  const suggestions = employees.filter((e) => Object.keys(e.suggested || {}).length > 0);

  // Fill the FORM with the suggestions (nothing is saved until Save).
  function useSuggestions() {
    setOverrides((o) => {
      const next = { ...o };
      for (const e of suggestions) next[e.employeeId] = { ...(next[e.employeeId] || {}), ...e.suggested };
      return next;
    });
  }

  function plan() {
    const rows = [];
    const problems = [];
    for (const e of employees) {
      if (!selected.has(e.employeeId)) continue;
      const cf = {};
      for (const f of fields) {
        const spec = specFor(country, f);
        const raw = valueFor(e.employeeId, f);
        if (raw === "" || raw == null) continue;
        const { value, errors } = spec ? validateOneField(spec, raw) : { value: String(raw), errors: [] };
        if (errors.length) problems.push(`${e.name}: ${errors.join("; ")}`);
        else if (value !== "") cf[f] = value;
      }
      if (Object.keys(cf).length) rows.push({ id: e.employeeId, name: e.name, complianceFields: cf });
    }
    return { rows, problems };
  }

  const { rows, problems } = plan();

  async function save() {
    setSaving(true);
    setError("");
    try {
      // Real employee columns (date of birth) go at the top level of the row; only compliance facts go under complianceFields.
      const res = await bulkUpdateEmployees(rows.map((r) => bulkRowFor(country, r.id, r.name, r.complianceFields)));
      setResult({ updated: res?.updated ?? (res?.employees || []).length, failed: res?.failed || [] });
      onSaved?.(res);
    } catch (err) {
      setError(err?.message || "The update was not accepted. Nothing was changed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/40 px-4 backdrop-blur-sm" onClick={onClose} role="dialog" aria-modal="true" aria-label="Bulk edit missing payroll data">
      <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-[18px] bg-surface p-6 shadow-[0_24px_48px_rgba(0,0,0,0.15)]" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-[16px] font-extrabold text-foreground">Bulk edit: {fields.map((f) => f.replace(/_/g, " ")).join(", ") || task.label}</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-[12px] border border-border p-2 text-foreground-muted"><X size={14} /></button>
        </div>

        {result ? (
          <div>
            <div className="flex items-center gap-2 rounded-[12px] bg-primary/10 px-4 py-3 text-[13px] font-semibold text-primary">
              <CheckCircle2 size={16} /> {result.updated} employee{result.updated === 1 ? "" : "s"} updated.
            </div>
            {result.failed.length > 0 && (
              <ul className="mt-3 list-disc pl-5 text-[12px] text-error" data-testid="bulk-failed">
                {result.failed.map((f, i) => <li key={i}>{f.row?.name || f.row?.id}: {f.reason}</li>)}
              </ul>
            )}
            <div className="mt-4 flex justify-end"><button type="button" onClick={onClose} className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white">Done</button></div>
          </div>
        ) : (
          <>
            <p className="mb-3 text-[12px] text-foreground-muted">Set a value for every selected employee, or override it per employee. Empty cells are left unchanged.</p>
            <div className="mb-3 grid grid-cols-1 gap-3 rounded-[12px] border border-border p-3 sm:grid-cols-2" data-testid="bulk-common">
              {fields.map((f) => (
                <label key={f} className="text-[12px] font-semibold text-foreground-secondary">
                  {fieldHeading(country, f)} (all selected)
                  <FieldInput country={country} fieldKey={f} value={common[f]} onChange={(v) => setCommon((c) => ({ ...c, [f]: v }))} />
                </label>
              ))}
            </div>
            {suggestions.length > 0 && (
              <div className="mb-3 flex flex-wrap items-center gap-2 rounded-[12px] bg-info/5 px-3 py-2 text-[12px]" data-testid="bulk-suggestions">
                <span>Suggested from existing data for {suggestions.length} employee{suggestions.length === 1 ? "" : "s"} (e.g. a permanent contract is not a short contract). Not saved until you press Save.</span>
                <button type="button" onClick={useSuggestions} className="rounded-[10px] border border-primary/40 px-2.5 py-1 font-bold text-primary">Fill the form with the suggestions</button>
              </div>
            )}
            <div className="max-h-72 overflow-auto rounded-[12px] border border-border">
              <table className="w-full text-[12px]">
                <thead className="bg-surface-muted text-left">
                  <tr>
                    <th className="px-2 py-1.5"><input type="checkbox" checked={selected.size === employees.length} onChange={(e) => setSelected(e.target.checked ? new Set(employees.map((x) => x.employeeId)) : new Set())} aria-label="Select all employees" /></th>
                    <th className="px-2 py-1.5">Employee</th>
                    {fields.map((f) => <th key={f} className="px-2 py-1.5">{f.replace(/_/g, " ")}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {employees.map((e) => (
                    <tr key={e.employeeId} className="border-t border-border">
                      <td className="px-2 py-1"><input type="checkbox" checked={selected.has(e.employeeId)} aria-label={`Select ${e.name}`}
                        onChange={(ev) => setSelected((s) => { const n = new Set(s); if (ev.target.checked) n.add(e.employeeId); else n.delete(e.employeeId); return n; })} /></td>
                      <td className="px-2 py-1 font-semibold">{e.name}{e.code ? <span className="font-normal text-foreground-muted"> ({e.code})</span> : null}</td>
                      {fields.map((f) => (
                        <td key={f} className="px-2 py-1">
                          <FieldInput country={country} fieldKey={f} value={overrides[e.employeeId]?.[f] ?? ""} placeholder={common[f] ? `${common[f]} (all)` : "—"}
                            onChange={(v) => setOverride(e.employeeId, f, v)} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {problems.length > 0 && <ul className="mt-2 list-disc pl-5 text-[12px] text-error" data-testid="bulk-problems">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
            {error && <p className="mt-2 text-[12px] text-error" role="alert">{error}</p>}
            <div className="mt-4 flex items-center justify-between">
              <p className="text-[12px] text-foreground-muted" data-testid="bulk-review">{rows.length} employee{rows.length === 1 ? "" : "s"} will be updated.</p>
              <div className="flex gap-2">
                <button type="button" onClick={onClose} className="rounded-[12px] border border-border px-4 py-2 text-[13px] font-semibold">Cancel</button>
                <button type="button" disabled={saving || rows.length === 0 || problems.length > 0} onClick={save}
                  className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white disabled:opacity-50">{saving ? "Saving…" : "Save"}</button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
