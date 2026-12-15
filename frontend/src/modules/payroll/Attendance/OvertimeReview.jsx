import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { getOvertime, decideOvertime } from "../../../service/payrollService";
import { formatMinutes, unitLabel, pendingDecisions, rowKey, statusTone } from "./overtimeView";

// Opened from Bulk Attendance and Summary: every day/week of overtime the attendance shows, with approve / reject (and bulk approve).
function monthBounds(ym) {
  const [y, m] = ym.split("-").map(Number);
  const last = new Date(y, m, 0).getDate();
  return { startDate: `${ym}-01`, endDate: `${ym}-${String(last).padStart(2, "0")}` };
}

// startMonth: "YYYY-MM" shown first (blank = this month).
export default function OvertimeReview({ addToast, startMonth, onClose }) {
  const now = new Date();
  const [month, setMonth] = useState(startMonth || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const { startDate, endDate } = useMemo(() => monthBounds(month), [month]);
  const [result, setResult] = useState({ key: null, data: { items: [], blocked: [] } });
  const [reloadTick, setReloadTick] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const fetchKey = `${startDate}|${endDate}|${reloadTick}`;
  const loading = result.key !== fetchKey;
  const data = result.data;

  useEffect(() => {
    let cancelled = false;
    getOvertime(startDate, endDate)
      .then((d) => { if (!cancelled) { setResult({ key: fetchKey, data: d }); setSelected(new Set()); } })
      .catch((err) => {
        if (cancelled) return;
        setResult({ key: fetchKey, data: { items: [], blocked: [] } });
        addToast?.(`Could not load overtime: ${err?.message || "server error"}`, "error");
      });
    return () => { cancelled = true; };
  }, [startDate, endDate, fetchKey, addToast]);

  const pending = useMemo(() => data.items.filter((i) => i.status === "pending"), [data.items]);
  const toggle = (i) => setSelected((prev) => { const n = new Set(prev); const k = rowKey(i); if (n.has(k)) n.delete(k); else n.add(k); return n; });

  async function act(decisions, verb) {
    if (!decisions.length) return;
    setBusy(true);
    try {
      await decideOvertime(decisions);
      addToast?.(`${verb} ${decisions.length} overtime entr${decisions.length === 1 ? "y" : "ies"}.`, "success");
      setReloadTick((t) => t + 1);
    } catch (err) {
      addToast?.(`Could not save the decision: ${err?.message || "server error"}`, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Review overtime">
    <div className="max-h-[88vh] w-full max-w-4xl space-y-4 overflow-auto rounded-[18px] bg-surface p-6 shadow-xl" data-testid="overtime-review">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[16px] font-bold text-foreground">Review overtime</h3>
          <p className="text-[12px] text-foreground-muted">Where approval is needed, only approved overtime is paid.</p>
        </div>
        <button type="button" autoFocus onClick={onClose} aria-label="Close" className="rounded-[10px] p-1.5 text-foreground-muted hover:text-foreground"><X size={18} /></button>
      </div>
      {data.blocked.map((b) => (
        <div key={b.country} className="rounded-[12px] bg-warning/10 border border-warning/30 px-4 py-3 text-[13px] text-foreground">{b.reason}</div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        <button disabled={busy || selected.size === 0} onClick={() => act(pendingDecisions(data.items, selected, "approve"), "Approved")}
          className="bg-primary text-white rounded-[12px] px-4 py-2 text-[13px] font-bold disabled:opacity-50">Approve selected</button>
        <button disabled={busy || selected.size === 0} onClick={() => act(pendingDecisions(data.items, selected, "reject"), "Rejected")}
          className="border border-error text-error rounded-[12px] px-4 py-2 text-[13px] font-semibold disabled:opacity-50">Reject selected</button>
        <button disabled={busy || pending.length === 0} onClick={() => setSelected(new Set(pending.map(rowKey)))}
          className="text-[12px] font-semibold text-primary disabled:opacity-50">Select all pending ({pending.length})</button>
        <input type="month" aria-label="Month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)}
          className="rounded-[12px] border border-border bg-background px-3 py-2 text-[13px]" />
      </div>
      {loading ? <p className="text-[13px] text-foreground-muted">Loading overtime…</p> : data.items.length === 0 ? (
        <p className="text-[13px] text-foreground-muted">No overtime in this period. (Overtime must be enabled in Policy → Leave &amp; Overtime and a rate set.)</p>
      ) : (
        <div className="overflow-auto rounded-[12px] border border-border">
          <table className="w-full text-[13px]">
            <thead className="bg-surface-muted text-left text-[11px] uppercase tracking-widest text-foreground-muted">
              <tr><th className="p-2 w-8" /><th className="p-2">Employee</th><th className="p-2">Day / week</th><th className="p-2">Worked</th><th className="p-2">Overtime</th><th className="p-2">Status</th><th className="p-2" /></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.items.map((i) => (
                <tr key={rowKey(i)}>
                  <td className="p-2"><input type="checkbox" aria-label={`Select ${i.employeeName} ${unitLabel(i)}`} disabled={i.status !== "pending"} checked={selected.has(rowKey(i))} onChange={() => toggle(i)} /></td>
                  <td className="p-2 font-medium text-foreground">{i.employeeName}<span className="text-foreground-muted"> {i.employeeCode}</span></td>
                  <td className="p-2">{unitLabel(i)}</td>
                  <td className="p-2">{formatMinutes(i.workedMinutes)}</td>
                  <td className="p-2 font-semibold">{formatMinutes(i.overtimeMinutes)}</td>
                  <td className={`p-2 font-semibold ${statusTone(i.status)}`}>{i.approvalRequired ? i.status : "paid without approval"}</td>
                  <td className="p-2 text-right whitespace-nowrap">
                    {i.status === "pending" && (
                      <>
                        <button disabled={busy} onClick={() => act([{ employeeId: i.employeeId, unit: i.unit, key: i.key, action: "approve", overtimeMinutes: i.overtimeMinutes }], "Approved")} className="text-[12px] font-semibold text-primary mr-3">Approve</button>
                        <button disabled={busy} onClick={() => act([{ employeeId: i.employeeId, unit: i.unit, key: i.key, action: "reject", overtimeMinutes: 0 }], "Rejected")} className="text-[12px] font-semibold text-error">Reject</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
    </div>
  );
}
