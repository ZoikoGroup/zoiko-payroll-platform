import { useEffect, useRef } from "react";
import { recordedRows } from "./recordedAttendance";

// Who already has attendance for the selected period (days / hours), above the entry form. `highlightIds` marks rows just saved.
export default function RecordedAttendanceSection({ rows, periodLabel, loading, highlightIds = [], scrollKey = 0, onShowAll }) {
  const ref = useRef(null);
  const list = recordedRows(rows);
  useEffect(() => {
    if (scrollKey > 0 && ref.current && typeof ref.current.scrollIntoView === "function") ref.current.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [scrollKey]);
  const marked = new Set(highlightIds.map(Number));
  const shown = list.slice(0, 8);
  return (
    <section ref={ref} data-testid="recorded-attendance" className="rounded-[18px] border border-border bg-surface p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[15px] font-bold text-foreground">Recorded attendance <span className="font-normal text-foreground-muted">· {periodLabel}</span></h3>
        {list.length > shown.length && onShowAll && (
          <button type="button" onClick={onShowAll} className="text-[12px] font-semibold text-primary">Show all {list.length}</button>
        )}
      </div>
      {loading ? (
        <p className="text-[13px] text-foreground-muted">Loading recorded attendance…</p>
      ) : list.length === 0 ? (
        <p className="text-[13px] text-foreground-muted" data-testid="recorded-empty">No attendance recorded for this period yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-border text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
                <th className="py-2 pr-4">Employee</th><th className="py-2 pr-4 text-center">Days</th><th className="py-2 pr-4 text-center">Present</th><th className="py-2 text-center">Hours</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {shown.map((r) => (
                <tr key={r.employeeId} data-testid="recorded-row" data-highlight={marked.has(Number(r.employeeId)) ? "true" : "false"}
                  className={marked.has(Number(r.employeeId)) ? "bg-success/10 transition-colors" : ""}>
                  <td className="py-2 pr-4 font-medium text-foreground">{r.name}</td>
                  <td className="py-2 pr-4 text-center">{r.totalDays}</td>
                  <td className="py-2 pr-4 text-center">{r.present}</td>
                  <td className="py-2 text-center">{Number(r.totalHours || 0).toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
