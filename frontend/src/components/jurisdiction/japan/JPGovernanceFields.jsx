import { inputClass, labelClass } from "../constants";

// The source reference (evidence register S1-S17) and the reason every Japan pack change needs. The reference list comes
// from the API response; nothing is saved without both.
export default function JPGovernanceFields({ value, onChange, sources }) {
  const set = (name) => (e) => onChange({ ...value, [name]: e.target.value });
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <div>
        <label className={labelClass}>Source document (evidence register) *</label>
        <select className={inputClass} value={value.sourceRef || ""} onChange={set("sourceRef")} data-testid="jp-gov-source">
          <option value="">Select…</option>
          {(sources || []).map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
      </div>
      <div>
        <label className={labelClass}>Change reason *</label>
        <input className={inputClass} value={value.reason || ""} onChange={set("reason")} placeholder="why this value is being set" data-testid="jp-gov-reason" />
      </div>
    </div>
  );
}
