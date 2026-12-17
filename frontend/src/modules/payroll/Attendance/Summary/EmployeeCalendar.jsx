// One employee's days as month calendars, each with its own totals.
import { formatMinutes } from "../overtimeView";
import { cellTitle, codeOf, leadingBlanks, matchesFilter, monthsOf, shortCounts, sumCells, toneOf } from "./summaryView";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function EmployeeCalendar({ item, days, filter, onOpen }) {
  return (
    <div className="flex flex-wrap gap-6" data-testid="employee-calendar">
      {monthsOf(days).map((month) => {
        const t = sumCells(month.indexes.map((i) => item.cells[i]));
        return (
          <section key={month.key} aria-label={`${item.name}, ${month.label}`} className="w-full max-w-[440px]">
            <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-3">
              <h4 className="text-[13px] font-bold text-foreground">{month.label}</h4>
              <p className="text-[11px] text-foreground-muted">{shortCounts(t)} · {formatMinutes(t.workedMinutes)}{t.overtimeMinutes ? ` · OT ${formatMinutes(t.overtimeMinutes)}` : ""}</p>
            </div>
            <div className="grid grid-cols-7 gap-1">
              {WEEKDAYS.map((d) => <span key={d} aria-hidden="true" className="text-center text-[10px] font-bold text-foreground-muted">{d}</span>)}
              {Array.from({ length: leadingBlanks(days[month.indexes[0]].date) }, (_, i) => <span key={`b${i}`} />)}
              {month.indexes.map((i) => {
                const cell = item.cells[i];
                const code = codeOf(cell);
                return (
                  <button key={i} type="button" title={cellTitle(item, days[i], cell)} aria-label={cellTitle(item, days[i], cell)} onClick={() => onOpen(item.employeeId, days[i].date)}
                    className={`relative min-h-[44px] rounded-[8px] px-1 py-1 text-center focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${toneOf(code)} ${matchesFilter(cell, filter) ? "" : "opacity-30"}`}>
                    <span className="block text-[10px] font-medium opacity-80">{Number(days[i].date.slice(8))}</span>
                    <span className="block text-[12px] font-bold">{code || "–"}</span>
                    {cell.overtimeMinutes > 0 && <span aria-hidden="true" className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-primary" />}
                  </button>
                );
              })}
            </div>
          </section>
        );
      })}
    </div>
  );
}
