import { useState } from "react";
import { AlertTriangle, Check, PencilLine, X } from "lucide-react";
import IndiaStatutoryFormsModal from "../Payroll_Employees/IndiaStatutoryFormsModal";
import { employeeStatus } from "./indiaStatutoryImport";

// Under the Employee dropdown on the India Form 122 / 123 / 124 / 130 tabs: what is recorded for the chosen employee,
// a warning when the form would be refused, and a button that opens the same Gratuity & Statutory Forms window as the
// Employees page. Generate stays enabled: the server is still the final check.

const TAB_FOR_FORM = { in_form_122: "declaration", in_form_124: "claims", in_form_123: "benefits" };

export default function IndiaEmployeeRecordsStatus({ form, taxYear, employeeId, overview, onChanged }) {
  const [managing, setManaging] = useState(false);
  const employee = (overview?.employees || []).find((e) => String(e.id) === String(employeeId));
  if (!employee) return null;
  const { lines, hint } = employeeStatus(employee, form, taxYear);
  const regime = employee.taxRegime === "old" ? "Old regime" : "New regime";

  return (
    <div className="mt-3 space-y-2" data-testid="in-employee-status">
      <div className="rounded-[12px] border border-border bg-background px-3.5 py-3 text-[12px]">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-semibold text-foreground">
          <span>{employee.name}</span>
          <span className="text-foreground-muted">· {employee.employeeCode}</span>
          <span className="text-foreground-muted">· {regime}</span>
          {employee.dateOfJoining && <span className="text-foreground-muted">· Joined {employee.dateOfJoining}</span>}
          <span className={`inline-flex items-center gap-1 ${employee.panOnFile ? "text-success" : "text-error"}`}>
            · PAN {employee.panOnFile ? <Check size={12} aria-label="on file" /> : <X size={12} aria-label="missing" />}
            <span className="sr-only">{employee.panOnFile ? "on file" : "missing"}</span>
          </span>
        </p>
        <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-foreground-secondary">
          {lines.map(([label, text]) => (
            <div key={label} className="contents">
              <dt className="font-semibold text-foreground">{label}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <div className="mt-2 flex justify-end">
          <button type="button" onClick={() => setManaging(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-[12px] font-medium text-foreground hover:bg-background">
            <PencilLine size={13} aria-hidden="true" /> Manage {employee.name}&apos;s records
          </button>
        </div>
      </div>
      {hint && (
        <p className="flex items-start gap-2 rounded-[12px] bg-warning/10 px-3.5 py-2.5 text-[12px] text-foreground" role="note" data-testid="in-generate-hint">
          <AlertTriangle size={14} className="mt-0.5 shrink-0 text-warning" aria-hidden="true" /> {hint}
        </p>
      )}
      {managing && (
        <IndiaStatutoryFormsModal
          employee={{ id: employee.id, name: employee.name }}
          initialTab={TAB_FOR_FORM[form] || "claims"}
          onClose={() => { setManaging(false); onChanged?.(); }}
        />
      )}
    </div>
  );
}
