import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { assignPayslipTemplate, getEmployees } from "../../../../service/payrollService";
import { useToast } from "../../ToastContext";
import { countryLabel } from "./templateCountries";

// Most specific first — the order a payslip is matched in.
const SCOPE_OPTIONS = [
  { value: "ORG_DEFAULT", label: "Organisation default", hint: "Every payslip that has no more specific template." },
  { value: "COUNTRY", label: "One country", hint: "Payslips of one of your payroll countries." },
  { value: "CATEGORY", label: "Employee category", hint: "Payslips of employees in one category (Policy → Employee Categories)." },
  { value: "EMPLOYEE", label: "One employee", hint: "Only this employee's payslips." },
];

/** Assign a published template to this organisation's payslips: the
 * organisation default, one of its own countries, an employee category or
 * one employee. A payslip uses the most specific match: employee → category
 * → country → organisation default → the standard payslip. `request` is null
 * (closed) or { templateId? }. */
export default function PayslipTemplateAssignmentModal({
  request, templates = [], countries = [], categories = [], singleCountry = true, onClose, onAssigned,
}) {
  const { addToast } = useToast();
  // Remounted per request (key in the dashboard), so props seed the state.
  const [templateId, setTemplateId] = useState(String(request?.templateId || templates[0]?.id || ""));
  const [scopeType, setScopeType] = useState("ORG_DEFAULT");
  const [country, setCountry] = useState(countries[0]?.code || "");
  const [category, setCategory] = useState(categories[0]?.key || "");
  const [search, setSearch] = useState("");
  const [employees, setEmployees] = useState([]);
  const [employeeId, setEmployeeId] = useState("");
  const [saving, setSaving] = useState(false);

  // Employee search (the existing employee list API, this organisation only).
  useEffect(() => {
    if (scopeType !== "EMPLOYEE") return undefined;
    let cancelled = false;
    const timer = setTimeout(() => {
      getEmployees({ search: search.trim() || undefined, limit: 25 })
        .then((list) => { if (!cancelled) setEmployees(list); });
    }, 250);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [scopeType, search]);

  if (!request) return null;
  const chosen = templates.find((t) => String(t.id) === templateId);
  const scopes = SCOPE_OPTIONS.filter((o) => o.value !== "COUNTRY" || !singleCountry);
  const employee = employees.find((e) => String(e.id) === employeeId);
  const target = {
    ORG_DEFAULT: singleCountry ? "all payslips" : "every payslip without a more specific template",
    COUNTRY: countryLabel(country, countries),
    CATEGORY: `${categories.find((c) => c.key === category)?.label || category} employees`,
    EMPLOYEE: employee ? employee.name : "the chosen employee",
  }[scopeType];
  const incomplete = !chosen || (scopeType === "COUNTRY" && !country) || (scopeType === "CATEGORY" && !category)
    || (scopeType === "EMPLOYEE" && !employeeId);

  const submit = async (e) => {
    e.preventDefault();
    if (incomplete) return;
    setSaving(true);
    try {
      const res = await assignPayslipTemplate(chosen.id, scopeType === "COUNTRY" ? country : "ALL", {
        scopeType,
        ...(scopeType === "CATEGORY" ? { category } : {}),
        ...(scopeType === "EMPLOYEE" ? { employeeId: Number(employeeId) } : {}),
      });
      addToast?.(`"${chosen.name}" is now used for ${target}.`, "success");
      onAssigned?.(res);
      onClose();
    } catch (err) {
      addToast?.(err.message || "Could not assign the template.", "error");
    } finally {
      setSaving(false);
    }
  };

  const field = "w-full rounded-[10px] border border-border bg-surface px-3 py-2 text-[13px] text-foreground focus:outline-none focus:border-primary";
  const caption = "block text-[11px] font-semibold text-foreground-muted mb-1";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="bg-surface border border-border rounded-[18px] shadow-2xl w-full max-w-md max-h-[92vh] flex flex-col overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3 border-b border-border">
          <h3 className="text-[15px] font-bold text-foreground">Use a payslip template</h3>
          <button type="button" onClick={onClose} aria-label="Close"
            className="p-1.5 rounded-[10px] text-foreground-muted hover:bg-surface-muted hover:text-foreground cursor-pointer">
            <X size={18} />
          </button>
        </div>
        <form onSubmit={submit} className="p-5 space-y-4 overflow-y-auto">
          <label className="block">
            <span className={caption}>Template (published)</span>
            <select value={templateId} onChange={(e) => setTemplateId(e.target.value)} className={field}>
              {templates.map((t) => (
                <option key={t.id} value={String(t.id)}>{t.name} — v{t.activeVersion?.versionNumber}</option>
              ))}
            </select>
          </label>

          <fieldset>
            <legend className={caption}>Use for</legend>
            <div className="space-y-1.5">
              {scopes.map((o) => (
                <label key={o.value} className={`flex items-start gap-2 rounded-[10px] border px-3 py-2 cursor-pointer ${scopeType === o.value ? "border-primary bg-primary/5" : "border-border"}`}>
                  <input type="radio" name="scope" value={o.value} checked={scopeType === o.value}
                    onChange={() => setScopeType(o.value)} className="mt-0.5" />
                  <span>
                    <span className="block text-[13px] font-semibold text-foreground">{o.label}</span>
                    <span className="block text-[11px] text-foreground-muted">{o.hint}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          {scopeType === "COUNTRY" && (
            <label className="block">
              <span className={caption}>Country</span>
              <select value={country} onChange={(e) => setCountry(e.target.value)} className={field}>
                {countries.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.name} ({c.code}){c.status === "OVER_LIMIT" ? " — paused on current plan" : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          {scopeType === "CATEGORY" && (
            <label className="block">
              <span className={caption}>Employee category</span>
              <select value={category} onChange={(e) => setCategory(e.target.value)} className={field}>
                {categories.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </select>
            </label>
          )}
          {scopeType === "EMPLOYEE" && (
            <div className="space-y-2">
              <label className="block">
                <span className={caption}>Find the employee</span>
                <input type="search" value={search} onChange={(e) => setSearch(e.target.value)}
                  placeholder="Name or employee code" className={field} />
              </label>
              <select value={employeeId} onChange={(e) => setEmployeeId(e.target.value)} className={field}
                aria-label="Employee" size={Math.min(6, Math.max(2, employees.length))}>
                {employees.length === 0 && <option value="" disabled>No employees found</option>}
                {employees.map((emp) => (
                  <option key={emp.id} value={String(emp.id)}>{emp.name} ({emp.employeeCode})</option>
                ))}
              </select>
            </div>
          )}

          <p className="text-[11px] text-foreground-muted">
            A payslip uses the most specific template: one employee, then the employee&apos;s category, then the
            country, then the organisation default; with none it keeps the standard payslip. Applies to payslips not
            yet approved; approved payslips keep the layout they were issued with. Payslips whose breakdown a template
            can&apos;t show stay in the standard format.
          </p>
          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <button type="button" onClick={onClose} disabled={saving}
              className="px-4 py-2 rounded-[10px] text-[13px] font-semibold text-foreground-muted hover:bg-surface-muted cursor-pointer">Cancel</button>
            <button type="submit" disabled={saving || incomplete}
              className="px-4 py-2 rounded-[10px] bg-primary text-white text-[13px] font-semibold hover:bg-primary/90 disabled:opacity-50 cursor-pointer">
              {saving ? "Saving…" : "Use template"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
