import { useMemo, useState } from "react";
import { X } from "lucide-react";
import { filterEmployees, distinctValues, selectAllFiltered, toggleSelected, selectedLabel } from "./employeeSelection";
import { useSearchInput } from "../../../utils/useSearchInput";

const field = "rounded-[12px] border border-border bg-background px-3 py-2 text-[13px] text-foreground focus:outline-none focus:border-primary";

// Searchable, filterable multi-select of active employees. `employees` must
// already be the active roster; `value` is an array of employeeIds.
export default function EmployeeMultiSelect({ employees, value, onChange }) {
  const [typed, setTyped, query] = useSearchInput();
  const [department, setDepartment] = useState("");
  const [country, setCountry] = useState("");
  const [employmentType, setEmploymentType] = useState("");
  const filtered = useMemo(
    () => filterEmployees(employees, { query, department, country, employmentType }),
    [employees, query, department, country, employmentType],
  );
  const selected = new Set(value.map(Number));
  const byId = new Map(employees.map((e) => [Number(e.employeeId), e]));
  const select = (label, val, set, opts) => opts.length > 1 && (
    <select aria-label={label} value={val} onChange={(e) => set(e.target.value)} className={field}>
      <option value="">{label}: all</option>
      {opts.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  );
  return (
    <div className="mb-6 space-y-3" data-testid="employee-multiselect">
      <div className="flex flex-wrap gap-2 items-center">
        <input aria-label="Search employees" placeholder="Search name or code…" value={typed} onChange={(e) => setTyped(e.target.value)} className={`${field} min-w-[220px]`} />
        {select("Department", department, setDepartment, distinctValues(employees, "department"))}
        {select("Country", country, setCountry, distinctValues(employees, "countryCode"))}
        {select("Type", employmentType, setEmploymentType, distinctValues(employees, "employmentType"))}
        <button type="button" onClick={() => onChange(selectAllFiltered(value, filtered))} className="text-[12px] font-semibold text-primary">Select all ({filtered.length})</button>
        <button type="button" onClick={() => onChange([])} className="text-[12px] font-semibold text-foreground-muted">Clear</button>
        <span className="text-[12px] font-bold text-foreground" aria-live="polite">{selectedLabel(value.length)}</span>
      </div>
      <div role="listbox" aria-multiselectable="true" aria-label="Employees" className="max-h-48 overflow-auto rounded-[12px] border border-border divide-y divide-border">
        {filtered.length === 0 && <p className="p-3 text-[12px] text-foreground-muted">No active employees match.</p>}
        {filtered.map((e) => (
          <label key={e.employeeId} role="option" aria-selected={selected.has(Number(e.employeeId))} className="flex items-center gap-2 px-3 py-1.5 text-[13px] cursor-pointer hover:bg-background">
            <input type="checkbox" className="accent-primary" checked={selected.has(Number(e.employeeId))} onChange={() => onChange(toggleSelected(value, e.employeeId))} />
            <span className="font-medium text-foreground">{e.name}</span>
            <span className="text-foreground-muted">{e.employeeCode}{e.department ? ` · ${e.department}` : ""}</span>
          </label>
        ))}
      </div>
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {value.slice(0, 40).map((id) => (
            <span key={id} className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2.5 py-1 text-[11px] font-semibold text-primary">
              {byId.get(Number(id))?.name || id}
              <button type="button" aria-label={`Remove ${byId.get(Number(id))?.name || id}`} onClick={() => onChange(toggleSelected(value, id))}><X size={11} /></button>
            </span>
          ))}
          {value.length > 40 && <span className="text-[11px] text-foreground-muted">+{value.length - 40} more</span>}
        </div>
      )}
    </div>
  );
}
