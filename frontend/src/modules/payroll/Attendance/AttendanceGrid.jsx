import { useMemo } from "react";
import { CELL_CLASS, CELL_LETTER, addDays, buildGrid, daysBetween } from "./periodPresets";

export const MAX_GRID_DAYS = 62;

// Employees x days. First column sticky; cells colour-coded P / A / L; blank = nothing recorded. Long periods are not drawn (the table above stays).
export default function AttendanceGrid({ rows, range, loading }) {
  const n = daysBetween(range.start, range.end);
  const grid = useMemo(() => buildGrid(rows), [rows]);
  if (n > MAX_GRID_DAYS) {
    return <p className="text-[12px] text-foreground-muted" data-testid="grid-too-long">The day-by-day grid shows up to {MAX_GRID_DAYS} days; pick a shorter period to see it.</p>;
  }
  if (loading) return <p className="text-[12px] text-foreground-muted">Loading day-by-day records…</p>;
  if (!grid.length) return null;
  const days = Array.from({ length: n }, (_, i) => addDays(range.start, i));
  return (
    <div className="overflow-x-auto rounded-[12px] border border-border" data-testid="attendance-grid">
      <table className="min-w-full border-separate border-spacing-0 text-[11px]">
        <thead>
          <tr>
            <th className="sticky left-0 z-10 border-b border-border bg-surface px-3 py-2 text-left font-bold uppercase tracking-widest text-foreground-muted">Employee</th>
            {days.map((d) => <th key={d} className="border-b border-border px-1 py-2 text-center font-semibold text-foreground-muted">{Number(d.slice(8))}</th>)}
          </tr>
        </thead>
        <tbody>
          {grid.map((e) => (
            <tr key={e.id}>
              <td className="sticky left-0 z-10 whitespace-nowrap border-b border-border bg-surface px-3 py-1.5 font-medium text-foreground">{e.name}</td>
              {days.map((d) => {
                const c = e.cells[d];
                const st = c?.status || "";
                return (
                  <td key={d} title={c ? `${d}: ${st}${c.hours ? ` · ${c.hours} h` : ""}` : `${d}: no record`}
                    className={`border-b border-border px-1 py-1.5 text-center font-bold ${CELL_CLASS[st] || CELL_CLASS[""]}`}>
                    {CELL_LETTER[st] || "·"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
