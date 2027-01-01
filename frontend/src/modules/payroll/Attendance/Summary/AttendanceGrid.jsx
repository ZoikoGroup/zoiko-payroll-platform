// Employees x days. Day view: every day; Week view: days grouped by week with a subtotal; Month view: one row of totals, opened for the days.
import { Fragment, memo, useMemo, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { formatMinutes } from "../overtimeView";
import EmployeeCalendar from "./EmployeeCalendar";
import { CODES, OFF_DAY_PAY_MARK, cellTitle, codeOf, dayName, leaveDays, matchesFilter, offDayPayOf, presentDays, shortCounts, sumCells, toneOf, weeksOf } from "./summaryView";

const head = "sticky top-0 z-10 bg-surface-muted px-1 py-2 text-center text-[10px] font-bold text-foreground-muted whitespace-nowrap border-b border-border";
const nameCell = "sticky left-0 z-10 bg-surface px-3 py-1.5 text-left min-w-[190px] max-w-[230px] border-r border-border";
const num = "px-2 py-1.5 text-center text-[12px] text-foreground whitespace-nowrap";
// Full column names (the day cells keep their short codes, with the full name on hover).
const TOTALS = [["Present", presentDays, "Present days, half days included"], ["Absent", (t) => t.A, "Absent days"],
  ["Leave", leaveDays, "Leave days, paid and unpaid"], ["Holiday", (t) => t.H, "Holidays"], ["Weekly off", (t) => t.WO, "Weekly off days"],
  ["Holiday work", (t) => t.HW || 0, "Days worked on a public holiday"], ["Weekly-off work", (t) => t.WW || 0, "Days worked on a weekly off"],
  ["Not recorded", (t) => t.NR, "Working days with nothing saved"],
  ["Hours worked", (t) => formatMinutes(t.workedMinutes), "Hours worked"], ["Overtime hours", (t) => formatMinutes(t.overtimeMinutes), "Overtime hours"]];
const dayColumns = (days) => [{ key: "all", label: "", indexes: days.map((_, i) => i) }];

// Arrow keys, Home and End move between days; Enter or Space opens the day (a normal button).
function moveFocus(e) {
  const at = e.target.closest?.("[data-cell]");
  if (!at) return;
  const [r, c] = at.dataset.cell.split("-").map(Number);
  const to = { ArrowLeft: [r, c - 1], ArrowRight: [r, c + 1], ArrowUp: [r - 1, c], ArrowDown: [r + 1, c] }[e.key];
  const row = e.currentTarget.querySelectorAll(`[data-cell^="${r}-"]`);
  const next = to ? e.currentTarget.querySelector(`[data-cell="${to.join("-")}"]`) : e.key === "Home" ? row[0] : e.key === "End" ? row[row.length - 1] : null;
  if (!next) return;
  e.preventDefault();
  next.focus();
  next.scrollIntoView({ block: "nearest", inline: "center" });
}

const Row = memo(function Row({ item, row, days, groups, subtotals, filter, onOpen }) {
  return (
    <tr className="border-b border-border">
      <EmployeeName item={item} />
      {groups.map((g) => (
        <Fragment key={g.key}>
          {g.indexes.map((i) => {
            const cell = item.cells[i];
            const code = codeOf(cell);
            return (
              <td key={i} className="p-0.5 text-center">
                <button type="button" data-cell={`${row}-${i}`} tabIndex={row === 0 && i === 0 ? 0 : -1} title={cellTitle(item, days[i], cell)} aria-label={cellTitle(item, days[i], cell)}
                  onClick={() => onOpen(item.employeeId, days[i].date)}
                  className={`relative h-7 w-8 rounded-[6px] text-[11px] font-bold focus:outline-none focus-visible:ring-2 focus-visible:ring-primary ${toneOf(code)} ${matchesFilter(cell, filter) ? "" : "opacity-30"}`}>
                  {code}
                  {cell.overtimeMinutes > 0 && <span aria-hidden="true" className="absolute right-0.5 top-0.5 h-1.5 w-1.5 rounded-full bg-primary" />}
                  {OFF_DAY_PAY_MARK[offDayPayOf(cell)] && <span aria-hidden="true" data-testid="cell-off-day-ot" className="absolute -bottom-1 left-1/2 -translate-x-1/2 whitespace-nowrap rounded bg-primary px-0.5 text-[7px] leading-[10px] text-white">{OFF_DAY_PAY_MARK[offDayPayOf(cell)]}</span>}
                </button>
              </td>
            );
          })}
          {subtotals && <td className="border-x border-border bg-surface-muted px-2 text-center text-[11px] font-semibold text-foreground whitespace-nowrap">{shortCounts(sumCells(g.indexes.map((i) => item.cells[i])))}</td>}
        </Fragment>
      ))}
      {TOTALS.map(([label, of]) => <td key={label} className={num}>{of(item.totals)}</td>)}
    </tr>
  );
});

function EmployeeName({ item, children }) {
  return (
    <th scope="row" className={nameCell}>
      <span className="flex items-center gap-1.5">
        {children}
        <span className="min-w-0">
          <span className="block truncate text-[13px] font-semibold text-foreground" title={item.name}>{item.name}</span>
          <span className="block truncate text-[11px] font-normal text-foreground-muted">{[item.employeeCode, item.department].filter(Boolean).join(" · ")}</span>
        </span>
      </span>
    </th>
  );
}

const totalHeads = TOTALS.map(([label, , title]) => <th key={label} scope="col" title={title} className={`${head} px-2`}>{label}</th>);

export default function AttendanceGrid({ grid, view, filter, onOpen }) {
  const { days, items, totals } = grid;
  const groups = useMemo(() => (view === "week" ? weeksOf(days) : dayColumns(days)), [view, days]);
  if (view === "month") return <MonthTable grid={grid} filter={filter} onOpen={onOpen} />;
  const subtotals = view === "week";
  const footer = [["Present", presentDays], ["Absent", (t) => t.A], ["Leave", leaveDays]];
  return (
    <div className="max-h-[70vh] overflow-auto rounded-[12px] border border-border" onKeyDown={moveFocus} data-testid="attendance-grid">
      <table className="border-separate border-spacing-0">
        <caption className="sr-only">Attendance by employee and day. Use the arrow keys to move between days and Enter to open one.</caption>
        <thead>
          {subtotals && (
            <tr>
              <th className="sticky left-0 z-10 border-r border-border bg-surface-muted" />
              {groups.map((g) => <th key={g.key} scope="colgroup" colSpan={g.indexes.length + 1} className="border-x border-border bg-surface-muted px-2 pt-2 text-[11px] font-bold text-foreground whitespace-nowrap">{g.label}</th>)}
              <th colSpan={TOTALS.length} className="bg-surface-muted" />
            </tr>
          )}
          <tr>
            <th scope="col" className={`${head} !text-left !px-3 !z-20 left-0 border-r`}>Employee</th>
            {groups.map((g) => (
              <Fragment key={g.key}>
                {g.indexes.map((i) => {
                  const d = days[i];
                  const holiday = d.holidays.map((h) => (h.country ? `${h.name} (${h.country})` : h.name)).join(", ");
                  return (
                    <th key={d.date} scope="col" title={holiday || (d.weeklyOff ? "Weekly off" : undefined)} className={`${head} ${d.weeklyOff ? "opacity-70" : ""} ${holiday ? "!text-category-teal" : ""}`}>
                      <span className="block font-medium">{dayName(d.date).slice(0, 2)}</span>
                      <span className="block text-[12px]">{Number(d.date.slice(8))}</span>
                    </th>
                  );
                })}
                {subtotals && <th scope="col" className={`${head} border-x px-2`}>Week</th>}
              </Fragment>
            ))}
            {totalHeads}
          </tr>
        </thead>
        <tbody>
          {items.map((item, r) => <Row key={item.employeeId} item={item} row={r} days={days} groups={groups} subtotals={subtotals} filter={filter} onOpen={onOpen} />)}
        </tbody>
        <tfoot data-testid="grid-day-totals">
          {footer.map(([label, of], n) => (
            <tr key={label} className="bg-surface-muted">
              <th scope="row" className={`${nameCell} !bg-surface-muted text-[12px] font-bold text-foreground`}>{label}, all {totals.employees}</th>
              {groups.map((g) => (
                <Fragment key={g.key}>
                  {g.indexes.map((i) => <td key={i} className={`${num} !px-0 font-semibold`}>{days[i].future ? "" : of(days[i].totals)}</td>)}
                  {subtotals && <td className={`${num} border-x border-border font-bold`}>{g.indexes.reduce((sum, i) => sum + of(days[i].totals), 0)}</td>}
                </Fragment>
              ))}
              {TOTALS.map(([key, total]) => <td key={key} className={`${num} font-bold`}>{n === 0 ? total(totals) : ""}</td>)}
            </tr>
          ))}
        </tfoot>
      </table>
    </div>
  );
}

function MonthTable({ grid, filter, onOpen }) {
  const [open, setOpen] = useState(null);
  return (
    <div className="max-h-[70vh] overflow-auto rounded-[12px] border border-border" data-testid="attendance-month-table">
      <table className="w-full border-separate border-spacing-0">
        <thead><tr><th scope="col" className={`${head} !text-left !px-3 !z-20 left-0 border-r`}>Employee</th>{totalHeads}</tr></thead>
        <tbody>
          {grid.items.map((item) => {
            const shown = open === item.employeeId;
            const Icon = shown ? ChevronDown : ChevronRight;
            return (
              <Fragment key={item.employeeId}>
                <tr>
                  <EmployeeName item={item}>
                    <button type="button" aria-expanded={shown} aria-label={`${shown ? "Hide" : "Show"} days for ${item.name}`} onClick={() => setOpen(shown ? null : item.employeeId)} className="rounded p-1 text-primary"><Icon size={15} /></button>
                  </EmployeeName>
                  {TOTALS.map(([label, of]) => <td key={label} className={num}>{of(item.totals)}</td>)}
                </tr>
                {shown && <tr><td colSpan={TOTALS.length + 1} className="border-b border-border bg-background p-4"><EmployeeCalendar item={item} days={grid.days} filter={filter} onOpen={onOpen} /></td></tr>}
              </Fragment>
            );
          })}
        </tbody>
        <tfoot>
          <tr className="bg-surface-muted">
            <th scope="row" className={`${nameCell} !bg-surface-muted text-[12px] font-bold text-foreground`}>Total, all {grid.totals.employees}</th>
            {TOTALS.map(([label, of]) => <td key={label} className={`${num} font-bold`}>{of(grid.totals)}</td>)}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

// Phones: one card per employee, opened for the calendar.
export function EmployeeCards({ grid, filter, onOpen }) {
  const [open, setOpen] = useState(null);
  return (
    <ul className="space-y-2" data-testid="attendance-cards">
      {grid.items.map((item) => {
        const shown = open === item.employeeId || grid.total === 1;
        return (
          <li key={item.employeeId} className="rounded-[12px] border border-border bg-surface p-3">
            <button type="button" aria-expanded={shown} onClick={() => setOpen(shown ? null : item.employeeId)} className="flex w-full items-center justify-between gap-3 text-left">
              <span className="min-w-0">
                <span className="block truncate text-[14px] font-semibold text-foreground">{item.name}</span>
                <span className="block text-[12px] text-foreground-muted">{shortCounts(item.totals)} · {formatMinutes(item.totals.workedMinutes)}{item.totals.overtimeMinutes ? ` · OT ${formatMinutes(item.totals.overtimeMinutes)}` : ""}</span>
              </span>
              <ChevronDown size={16} className={`shrink-0 text-foreground-muted transition-transform ${shown ? "rotate-180" : ""}`} />
            </button>
            {shown && <div className="mt-3"><EmployeeCalendar item={item} days={grid.days} filter={filter} onOpen={onOpen} /></div>}
          </li>
        );
      })}
    </ul>
  );
}

export function Legend({ totals, filter, onFilter }) {
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Legend: choose a code to filter" data-testid="attendance-legend">
      {CODES.map((c) => (
        <button key={c.code} type="button" aria-pressed={filter === c.code} onClick={() => onFilter(c.code)}
          className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-1 text-[11px] text-foreground-muted ${filter === c.code ? "border-primary bg-primary/10" : "border-border hover:border-primary"}`}>
          {c.label} <span className={`min-w-[22px] rounded-[5px] px-1 text-center font-bold ${c.tone}`}>{c.code}</span> <strong className="text-foreground">{totals[c.code]}</strong>
        </button>
      ))}
      <span className="inline-flex items-center gap-1.5 px-2 py-1 text-[11px] text-foreground-muted"><span className="h-1.5 w-1.5 rounded-full bg-primary" />overtime that day · OT 1 / OT ½ = holiday work paid as a full / half day</span>
    </div>
  );
}
