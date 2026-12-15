import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, Clock, Loader2, RefreshCw } from "lucide-react";
import { getPayrollReadiness } from "../../../service/payrollService";

// What is still missing before payroll can run for this country and pay period (GET /api/payroll/readiness, read only), grouped by TASK:
// one card per cause with a count, a short reason and the action that fixes it; the affected employees are collapsed underneath. Items
// only Zoiko can supply are shown as "Waiting on Zoiko compliance" (information only). The run re-checks everything on the server, so
// this panel explains early; it is not the enforcement.
//
// `onAction(task, action)` handles the actions that open a tool (bulk_edit, fill_sheet, pas_import); link actions navigate here. A button
// whose action the host did not provide a handler for is not shown, so the panel never offers something that is not there.

const HANDLED_HERE = new Set(["link"]);

function TaskCard({ task, onAction, navigate }) {
  const [open, setOpen] = useState(false);
  const zoiko = task.kind === "zoiko";
  const tone = zoiko ? "border-info/30 bg-info/5" : "border-warning/30 bg-warning/5";
  const title = zoiko
    ? `Waiting on Zoiko compliance: ${task.label}`
    : task.kind === "company"
      ? `Company setup: ${task.count} detail${task.count === 1 ? "" : "s"} missing`
      : `${task.count} employee${task.count === 1 ? "" : "s"}: ${task.short.charAt(0).toLowerCase()}${task.short.slice(1)}`;
  const actions = (task.actions || []).filter((a) => HANDLED_HERE.has(a.kind) || typeof onAction === "function");
  return (
    <li className={`rounded-[12px] border px-3 py-2.5 ${tone}`} data-testid={`task-${task.key}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 text-[12px] font-bold text-foreground">
            {zoiko ? <Clock size={13} className="text-info" aria-hidden="true" /> : <AlertTriangle size={13} className="text-warning" aria-hidden="true" />}
            {title}
          </p>
          {task.kind === "company" && task.fields?.length > 0 && (
            <p className="mt-0.5 text-[12px] text-foreground-muted">Missing: {task.fields.map((f) => f.replace(/_/g, " ")).join(", ")}</p>
          )}
          {zoiko && <p className="mt-0.5 text-[12px] text-foreground-muted">The Zoiko compliance team supplies this; nothing for you to enter.</p>}
          {task.kind === "employees" && task.label && <p className="mt-0.5 text-[11px] text-foreground-muted">{task.label}</p>}
        </div>
        {actions.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {actions.map((a) => (
              <button
                key={a.kind + a.label}
                type="button"
                onClick={() => (a.kind === "link" ? navigate(a.path) : onAction(task, a))}
                className="rounded-[10px] border border-primary/40 bg-surface px-2.5 py-1 text-[11px] font-bold text-primary hover:bg-primary/10"
              >
                {a.label}
              </button>
            ))}
          </div>
        )}
      </div>
      {task.employees?.length > 0 && (
        <div className="mt-1.5">
          <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open}
            className="flex items-center gap-1 text-[11px] font-semibold text-foreground-muted hover:text-foreground">
            {open ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" />}
            Show employees ({task.employees.length})
          </button>
          {open && (
            <ul className="mt-1 max-h-48 space-y-0.5 overflow-y-auto pl-4 text-[12px] text-foreground">
              {task.employees.map((e) => (
                <li key={e.employeeId}>
                  <span className="font-semibold">{e.name}</span>{e.code ? <span className="text-foreground-muted"> ({e.code})</span> : null}
                  <span className="text-foreground-muted">: {e.short}</span>
                  {e.fillInPath && (
                    <button type="button" onClick={() => navigate(e.fillInPath)} data-testid={`fill-in-${e.employeeId}`}
                      className="ml-2 font-semibold text-primary underline">Fill in</button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </li>
  );
}

export default function PayrollReadinessPanel({ country, periodStart, periodEnd, payDate, employeeIds, onAction, refreshKey = 0, onStatus }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const idsKey = (employeeIds || []).join(",");

  useEffect(() => {
    if (!country || !periodStart || !periodEnd) return undefined;
    let cancelled = false;
    getPayrollReadiness({ country, periodStart, periodEnd, payDate })
      .then((d) => { if (!cancelled) { setData(d); setError(""); onStatus?.("ready"); } })
      .catch((e) => { if (!cancelled) { setError(e?.message || "the server did not respond"); onStatus?.("error"); } });
    return () => { cancelled = true; };
  }, [country, periodStart, periodEnd, payDate, refreshKey, attempt, onStatus]);

  function tryAgain() {
    setData(null);
    setError("");
    onStatus?.("checking");
    setAttempt((n) => n + 1);
  }

  if (!data && !error) {
    return (
      <div className="flex items-center gap-2 rounded-[14px] border border-border bg-surface-muted px-4 py-3 text-[13px] text-foreground-muted">
        <Loader2 size={14} className="animate-spin text-info" /> Checking what payroll needs…
      </div>
    );
  }
  if (error) {
    return (
      <div role="alert" data-testid="readiness-error" className="flex flex-col gap-2 rounded-[14px] border border-error/30 bg-error/5 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-[13px] text-error">Could not check payroll readiness: {error}</p>
        <button type="button" onClick={tryAgain} className="inline-flex items-center gap-1.5 text-[13px] font-semibold text-error">
          <RefreshCw size={13} aria-hidden="true" /> Try again
        </button>
      </div>
    );
  }
  if (!data) return null;

  const selected = new Set((employeeIds || []).map(String));
  const scoped = (data.tasks || []).map((t) => (t.kind === "employees" && idsKey
    ? { ...t, employees: t.employees.filter((e) => selected.has(String(e.employeeId))), count: t.employees.filter((e) => selected.has(String(e.employeeId))).length }
    : t)).filter((t) => t.kind !== "employees" || t.count > 0);
  const notices = scoped.filter((t) => t.kind === "notice");           // advance warnings: shown, never counted as a task left
  const mine = scoped.filter((t) => t.kind !== "zoiko" && t.kind !== "notice");
  const zoiko = scoped.filter((t) => t.kind === "zoiko");
  const excluded = data.excluded || [];
  const clean = mine.length === 0 && zoiko.length === 0;
  const progressText = mine.length
    ? `${mine.length} task${mine.length === 1 ? "" : "s"} left before ${data.country} payroll can run`
    : zoiko.length ? `Nothing left for you to do; waiting on Zoiko compliance (${zoiko.length})` : "";

  return (
    <div className="space-y-2" data-testid="payroll-readiness-panel">
      {data.testPack?.inUse && (
        <div role="status" data-testid="readiness-test-pack" className="rounded-[12px] border border-red-700/40 bg-red-700/10 px-3 py-2 text-[12px] font-semibold text-red-700">
          TEST pack in use ({data.testPack.packId}): {data.testPack.message}
        </div>
      )}
      {clean ? (
        <div className="flex items-start gap-2 rounded-[14px] border border-primary/20 bg-primary/5 px-4 py-3">
          <CheckCircle2 size={16} className="mt-0.5 flex-shrink-0 text-primary" />
          <p className="text-[13px] text-foreground">Statutory and employee data is complete for {data.country} in this period. (Attendance is checked separately below.)</p>
        </div>
      ) : (
        <p className="flex items-center gap-2 text-[13px] font-semibold text-warning" data-testid="readiness-progress">
          <AlertTriangle size={15} className="flex-shrink-0" /> {progressText}
        </p>
      )}
      {scoped.length > 0 && (
        <ul className="space-y-2">
          {[...mine, ...zoiko].map((t) => <TaskCard key={`${t.key}-${t.severity}`} task={t} onAction={onAction} navigate={navigate} />)}
        </ul>
      )}
      {notices.length > 0 && (
        <ul className="space-y-2" data-testid="readiness-warnings" aria-label="Warnings">
          {notices.map((t) => (
            <li key={t.key} className="rounded-[12px] border border-warning/30 bg-warning/5 px-3 py-2.5" data-testid={`warning-${t.key}`}>
              <p className="flex items-start gap-1.5 text-[12px] text-foreground">
                <AlertTriangle size={13} className="mt-0.5 flex-shrink-0 text-warning" aria-hidden="true" />
                <span><span className="font-bold">Warning: </span>{t.reason}</span>
              </p>
            </li>
          ))}
        </ul>
      )}
      {excluded.length > 0 && (
        <div className="rounded-[12px] border border-warning/30 bg-warning/5 px-3 py-2.5">
          <p className="text-[12px] font-bold text-foreground">Not in this run ({excluded.length})</p>
          <ul className="mt-1 text-[12px] text-foreground">
            {excluded.map((x) => <li key={x.employeeId}><span className="font-semibold">{x.employeeName}</span>: {x.message}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
