import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { getShortDays, decideShortDays } from "../../../service/payrollService";
import { formatMinutes } from "./overtimeView";
import { DAY_RESULT_LABELS } from "./attendancePreview";

// Day overrides (half-day rule, 2026-12-31): payroll deducts automatically from the hours worked (minimum to under the expected hours =
// half a day unpaid; under the minimum = the whole day unpaid). This list shows those days; an admin can change one to full day, half
// day or unpaid leave. Clearing the override brings the rule back. Days in an approved run are locked.
export const SHORT_DAY_CHOICES = [
  { value: "full", label: "Full day", hint: "Paid in full" },
  { value: "half", label: "Half day", hint: "Half of the day's salary deducted" },
  { value: "unpaid", label: "Unpaid leave", hint: "The whole day deducted" },
];

function monthBounds(ym) {
  const [y, m] = ym.split("-").map(Number);
  const last = new Date(y, m, 0).getDate();
  return { startDate: `${ym}-01`, endDate: `${ym}-${String(last).padStart(2, "0")}` };
}

const keyOf = (i) => `${i.employeeId}|${i.date}`;

export default function ShortDaysReview({ addToast, startMonth, onClose }) {
  const now = new Date();
  const [month, setMonth] = useState(startMonth || `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const { startDate, endDate } = useMemo(() => monthBounds(month), [month]);
  const [result, setResult] = useState({ key: null, data: { items: [], pending: 0, choiceRequired: false } });
  const [reloadTick, setReloadTick] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const fetchKey = `${startDate}|${endDate}|${reloadTick}`;
  const loading = result.key !== fetchKey;
  const data = result.data;

  useEffect(() => {
    let cancelled = false;
    getShortDays(startDate, endDate)
      .then((d) => { if (!cancelled) { setResult({ key: fetchKey, data: d }); setSelected(new Set()); } })
      .catch((err) => {
        if (cancelled) return;
        setResult({ key: fetchKey, data: { items: [], pending: 0, choiceRequired: false } });
        addToast?.(`Could not load the days: ${err?.message || "server error"}`, "error");
      });
    return () => { cancelled = true; };
  }, [startDate, endDate, fetchKey, addToast]);

  const open = useMemo(() => data.items.filter((i) => !i.locked), [data.items]);
  const toggle = (i) => setSelected((prev) => { const n = new Set(prev); const k = keyOf(i); if (n.has(k)) n.delete(k); else n.add(k); return n; });

  async function choose(items, choice) {
    if (!items.length) return;
    setBusy(true);
    try {
      await decideShortDays(items.map((i) => ({ employeeId: i.employeeId, date: i.date, choice })), reason.trim() || undefined);
      const label = SHORT_DAY_CHOICES.find((c) => c.value === choice)?.label || "Choice";
      addToast?.(`${label}: ${items.length} day${items.length === 1 ? "" : "s"} saved. Recalculate open runs to apply it.`, "success");
      setReloadTick((t) => t + 1);
    } catch (err) {
      addToast?.(`Could not save the override: ${err?.message || "server error"}`, "error");
    } finally {
      setBusy(false);
    }
  }
  const chosen = data.items.filter((i) => selected.has(keyOf(i)));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Day overrides">
    <div className="max-h-[88vh] w-full max-w-4xl space-y-4 overflow-auto rounded-[18px] bg-surface p-6 shadow-xl" data-testid="short-days-review">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[16px] font-bold text-foreground">Day overrides</h3>
          <p className="text-[12px] text-foreground-muted">
            Days deducted automatically from the hours worked: from the half-day hours to under the expected hours is a half day (half a day
            unpaid); under the half-day hours is absent (the whole day unpaid). Change a day only when it should be paid differently.
          </p>
        </div>
        <button type="button" autoFocus onClick={onClose} aria-label="Close" className="rounded-[10px] p-1.5 text-foreground-muted hover:text-foreground"><X size={18} /></button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        {SHORT_DAY_CHOICES.map((c) => (
          <button key={c.value} type="button" disabled={busy || chosen.length === 0} title={c.hint} data-testid={`short-days-bulk-${c.value}`}
            onClick={() => choose(chosen, c.value)}
            className="rounded-[12px] border border-border px-3 py-2 text-[13px] font-semibold text-foreground disabled:opacity-50">{c.label} for selected</button>
        ))}
        <button type="button" disabled={busy || open.length === 0} onClick={() => setSelected(new Set(open.filter((i) => !i.choice).map(keyOf)))}
          className="text-[12px] font-semibold text-primary disabled:opacity-50">Select all not changed ({open.filter((i) => !i.choice).length})</button>
        <input type="month" aria-label="Month" value={month} onChange={(e) => e.target.value && setMonth(e.target.value)}
          className="rounded-[12px] border border-border bg-background px-3 py-2 text-[13px]" />
      </div>
      <input type="text" maxLength={500} aria-label="Reason (optional)" placeholder="Reason (optional, kept with the override)" value={reason}
        onChange={(e) => setReason(e.target.value)} className="w-full rounded-[12px] border border-border bg-background px-3 py-2 text-[13px]" />
      {loading ? <p className="text-[13px] text-foreground-muted">Loading days…</p> : data.items.length === 0 ? (
        <p className="text-[13px] text-foreground-muted">No half days or absent days from hours worked in this month. (The hours come from Policy → Employee Categories → Working hours come from.)</p>
      ) : (
        <div className="overflow-auto rounded-[12px] border border-border">
          <table className="w-full text-[13px]">
            <thead className="bg-surface-muted text-left text-[11px] uppercase tracking-widest text-foreground-muted">
              <tr><th className="p-2 w-8" /><th className="p-2">Employee</th><th className="p-2">Day</th><th className="p-2">Worked</th><th className="p-2">Rule result</th><th className="p-2">Paid as</th></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.items.map((i) => (
                <tr key={keyOf(i)} data-testid="short-day-row">
                  <td className="p-2"><input type="checkbox" aria-label={`Select ${i.employeeName} ${i.date}`} disabled={i.locked} checked={selected.has(keyOf(i))} onChange={() => toggle(i)} /></td>
                  <td className="p-2 font-medium text-foreground">{i.employeeName}<span className="text-foreground-muted"> {i.employeeCode}</span></td>
                  <td className="p-2">{i.date}</td>
                  <td className="p-2 font-semibold">{formatMinutes(i.workedMinutes)}</td>
                  <td className="p-2" title={i.rule || undefined}>{DAY_RESULT_LABELS[i.result] || "—"}<span className="block text-[11px] text-foreground-muted">{i.unpaidDays ? `${i.unpaidDays} day unpaid` : "Paid"}</span></td>
                  <td className="p-2">
                    {i.locked ? (
                      <span className="text-foreground-muted" title="This day is in an approved run">{SHORT_DAY_CHOICES.find((c) => c.value === i.choice)?.label || "As the rule"} · locked</span>
                    ) : (
                      <select aria-label={`Paid as for ${i.employeeName} ${i.date}`} disabled={busy} value={i.choice || ""}
                        onChange={(e) => choose([i], e.target.value || null)}
                        className={`rounded-[10px] border px-2 py-1 text-[12px] ${i.choice ? "border-primary text-primary" : "border-border"}`}>
                        <option value="">As the rule ({DAY_RESULT_LABELS[i.result]?.toLowerCase() || "rule"})</option>
                        {SHORT_DAY_CHOICES.map((c) => <option key={c.value} value={c.value}>{c.label} – {c.hint}</option>)}
                      </select>
                    )}
                    {i.reason && <span className="block text-[11px] text-foreground-muted">{i.reason}</span>}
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
