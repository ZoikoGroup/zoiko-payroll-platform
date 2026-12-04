import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";
import { getPayrollReadiness } from "../../../service/payrollService";

// What is still missing before payroll can run for this country and pay period (GET /api/payroll/readiness, read only). Every
// item says where to fix it; items only Zoiko can supply are shown as "Waiting on Zoiko compliance". The run itself re-checks on
// the server, so this panel explains early; it is not the enforcement.

function FixLink({ fix, navigate }) {
  if (!fix) return null;
  if (fix.available && fix.path) {
    return (
      <button type="button" onClick={() => navigate(fix.path)} className="font-semibold text-primary underline-offset-2 hover:underline">
        Fix it here: {fix.where}
      </button>
    );
  }
  return <span className="text-foreground-muted">{fix.where}{fix.who ? ` (${fix.who})` : ""}</span>;
}

function Section({ title, tone, children }) {
  const cls = tone === "zoiko" ? "border-info/30 bg-info/5" : "border-warning/30 bg-warning/5";
  return (
    <div className={`rounded-[12px] border px-3 py-2.5 ${cls}`}>
      <p className="text-[12px] font-bold text-foreground">{title}</p>
      <ul className="mt-1.5 space-y-1.5 text-[12px] text-foreground">{children}</ul>
    </div>
  );
}

export default function PayrollReadinessPanel({ country, periodStart, periodEnd, payDate, employeeIds }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const idsKey = (employeeIds || []).join(",");

  useEffect(() => {
    if (!country || !periodStart || !periodEnd) return undefined;
    let cancelled = false;
    getPayrollReadiness({ country, periodStart, periodEnd, payDate })
      .then((d) => { if (!cancelled) { setData(d); setError(""); } })
      .catch((e) => { if (!cancelled) setError(e?.message || "the server did not respond"); })
      ;
    return () => { cancelled = true; };
  }, [country, periodStart, periodEnd, payDate]);

  if (!data && !error) {
    return (
      <div className="flex items-center gap-2 rounded-[14px] border border-border bg-surface-muted px-4 py-3 text-[13px] text-foreground-muted">
        <Loader2 size={14} className="animate-spin text-info" /> Checking what payroll needs…
      </div>
    );
  }
  if (error) return <p className="text-[12px] text-error">Could not check payroll readiness: {error}</p>;
  if (!data) return null;

  const selected = new Set((employeeIds || []).map(String));
  const employeeFindings = (data.employees || []).filter((f) => !idsKey || selected.has(String(f.employeeId)));
  const pack = data.pack || [];
  const org = data.org || [];
  const excluded = data.excluded || [];
  const byEmployee = {};
  employeeFindings.forEach((f) => { (byEmployee[f.employeeId] = byEmployee[f.employeeId] || { name: f.employeeName, items: [] }).items.push(f); });
  const clean = !pack.length && !org.length && !employeeFindings.length;

  return (
    <div className="space-y-2" data-testid="payroll-readiness-panel">
      {clean ? (
        <div className="flex items-start gap-2 rounded-[14px] border border-primary/20 bg-primary/5 px-4 py-3">
          <CheckCircle2 size={16} className="mt-0.5 flex-shrink-0 text-primary" />
          <p className="text-[13px] text-foreground">Nothing is missing: payroll can run for {country} in this period.</p>
        </div>
      ) : (
        <div className="flex items-start gap-2 text-[13px] font-semibold text-warning">
          <AlertTriangle size={15} className="mt-0.5 flex-shrink-0" /> Payroll for {country} is not ready: fix the items below before calculating.
        </div>
      )}
      {pack.length > 0 && (
        <Section title="Waiting on Zoiko compliance" tone="zoiko">
          {pack.map((f) => (
            <li key={f.key}><span className="font-semibold">{f.label}</span>: {f.reason}
              <span className="block text-foreground-muted">Zoiko compliance team supplies this; nothing for you to enter.</span></li>
          ))}
        </Section>
      )}
      {org.length > 0 && (
        <Section title="Your organization setup" tone="org">
          {org.map((f) => (
            <li key={f.key}><span className="font-semibold">{f.label}</span>: {f.reason}
              <span className="block"><FixLink fix={f.fix} navigate={navigate} /></span></li>
          ))}
        </Section>
      )}
      {Object.keys(byEmployee).length > 0 && (
        <Section title={`Employees with missing payroll data (${Object.keys(byEmployee).length})`} tone="org">
          {Object.entries(byEmployee).map(([id, e]) => (
            <li key={id}><span className="font-semibold">{e.name}</span>
              <ul className="ml-4 list-disc">
                {e.items.map((f) => (
                  <li key={f.key}>{f.label}: {f.reason} <FixLink fix={f.fix} navigate={navigate} /></li>
                ))}
              </ul>
            </li>
          ))}
        </Section>
      )}
      {excluded.length > 0 && (
        <Section title={`Not in this run (${excluded.length})`} tone="org">
          {excluded.map((x) => <li key={x.employeeId}><span className="font-semibold">{x.employeeName}</span>: {x.message}</li>)}
        </Section>
      )}
    </div>
  );
}
