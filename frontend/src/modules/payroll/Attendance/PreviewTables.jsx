// What a Bulk or Upload save will store, from the server's preview: totals, hours per employee and rows with problems.
import { useMemo, useState } from "react";
import { Download } from "lucide-react";
import * as XLSX from "xlsx";
import { formatMinutes } from "./overtimeView";
import { dayRuleText, overtimeStateText, waitingMinutes } from "./attendancePreview";

const th = "px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted whitespace-nowrap";
const td = "px-3 py-2 text-[12px] text-foreground-muted whitespace-nowrap";
const PAGE = 100;

// Bug 3 (2027-01-01): how work on a public holiday / weekly off is paid, in bulk entry. rows: [{key, name, date, kind}]; choices: {key: pay}.
export const OFF_DAY_PAY_OPTIONS = [["normal", "Normal working day"], ["ot_full", "OT – Full day"], ["ot_half", "OT – Half day"]];
export const OFF_DAY_KIND_TEXT = { holiday: "Public holiday", weekly_off: "Weekly off" };

export function OffDayPayTable({ rows, choices, all, onAll, onChoice }) {
  const [shown, setShown] = useState(PAGE);
  if (!rows.length) return null;
  const counts = rows.reduce((n, r) => { const v = choices[r.key] || all; n[v] = (n[v] || 0) + 1; return n; }, {});
  return (
    <div className="mb-4 rounded-[12px] border border-border bg-background p-3" data-testid="bulk-off-day-pay">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-[13px] font-semibold text-foreground">Holiday / weekly-off work: {rows.length} row{rows.length === 1 ? "" : "s"}</p>
          <p className="text-[11px] text-foreground-muted">{"Never deducted. Normal = nothing extra. OT – Full day = +1 day's salary, OT – Half day = +½ day's salary (needs overtime on in Policy)."}
            {" "}{OFF_DAY_PAY_OPTIONS.filter(([v]) => counts[v]).map(([v, t]) => `${counts[v]} ${t}`).join(" · ")}</p>
        </div>
        <label className="flex items-center gap-2 text-[12px] font-semibold text-foreground-muted">Set for all
          <select value={all} onChange={(e) => onAll(e.target.value)} data-testid="bulk-off-day-pay-all" className="rounded-[10px] border border-border bg-surface px-2 py-1 text-[12px] text-foreground">
            {OFF_DAY_PAY_OPTIONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
          </select>
        </label>
      </div>
      <div className="max-h-56 overflow-auto">
        <table className="w-full">
          <thead className="sticky top-0 bg-background"><tr>{["Employee", "Date", "Kind of day", "Holiday / weekly-off work"].map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-border">
            {rows.slice(0, shown).map((r) => (
              <tr key={r.key}>
                <td className={td}>{r.name}</td><td className={td}>{r.date}</td><td className={td}>{OFF_DAY_KIND_TEXT[r.kind]}</td>
                <td className={td}>
                  <select value={choices[r.key] || all} onChange={(e) => onChoice(r.key, e.target.value)} aria-label={`Holiday / weekly-off work for ${r.name} on ${r.date}`}
                    className="rounded-[8px] border border-border bg-surface px-2 py-0.5 text-[12px] text-foreground">
                    {OFF_DAY_PAY_OPTIONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > shown && <button type="button" onClick={() => setShown((n) => n + PAGE)} className="mt-2 text-[12px] font-semibold text-primary">Show more ({rows.length - shown} left)</button>}
    </div>
  );
}

export function Stat({ label, value, note }) {
  return (
    <div className="rounded-[12px] border border-border bg-background px-3.5 py-2.5">
      <p className="text-[10px] font-bold uppercase tracking-widest text-foreground-muted">{label}</p>
      <p className="mt-0.5 text-[16px] font-bold text-foreground">{value}</p>
      {note && <p className="text-[11px] text-foreground-muted">{note}</p>}
    </div>
  );
}

// "22", or "21 to 22" when employees differ.
function range(values, format = String) {
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  return lo === hi ? format(lo) : `${format(lo)} to ${format(hi)}`;
}

export function PreviewTotals({ preview }) {
  const { employees, totals, rows } = preview;
  const waiting = useMemo(() => waitingMinutes(rows), [rows]);
  if (!employees.length) return null;
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-5" data-testid="preview-totals">
      <Stat label="Employees" value={employees.length} note={`${rows.length} day${rows.length === 1 ? "" : "s"} to save`} />
      <Stat label="Working days" value={range(employees.map((e) => e.workingDays))} note="per employee in this period" />
      <Stat label="Hours per day" value={range(employees.map((e) => e.rule.expectedMinutes || e.rule.standardDayMinutes), formatMinutes)} note="from Payroll Policy" />
      <Stat label="Total working hours" value={formatMinutes(totals.workedMinutes || 0)} note="entered for all employees" />
      <Stat label="Overtime" value={formatMinutes(totals.overtimeMinutes || 0)} note={waiting ? `${formatMinutes(waiting)} needs approval` : "extra pay, on its own line"} />
    </div>
  );
}

export function PreviewEmployees({ employees }) {
  const [shown, setShown] = useState(PAGE);
  if (!employees.length) return null;
  return (
    <div>
      <div className="max-h-72 overflow-auto rounded-[12px] border border-border" data-testid="preview-employees">
        <table className="w-full">
          <thead className="sticky top-0 bg-background">
            <tr>
              {["Employee", "Working days", "Hours per day", "Expected hours", "Days to save", "Hours entered", "Overtime", "Full days", "Half days", "Absent", "Incomplete"].map((h) => <th key={h} className={th}>{h}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {employees.slice(0, shown).map((e) => (
              <tr key={e.employeeId}>
                <td className={`${td} font-medium !text-foreground`}>{e.name}{e.employeeCode ? <span className="font-normal text-foreground-muted"> {e.employeeCode}</span> : null}</td>
                <td className={td}>{e.workingDays}</td>
                <td className={td}>{formatMinutes(e.rule.expectedMinutes || e.rule.standardDayMinutes)}</td>
                <td className={td}>{formatMinutes(e.expectedMinutes || e.standardMinutes)}</td>
                <td className={td}>{e.days}</td>
                <td className={`${td} font-bold !text-foreground`}>{formatMinutes(e.totals.workedMinutes)}</td>
                <td className={td} title={e.rule.overtime.reason || undefined}>
                  {e.rule.overtime.state === "ON" ? formatMinutes(e.totals.overtimeMinutes) : overtimeStateText(e.rule.overtime.state)}
                </td>
                <td className={td}>{e.totals.P || 0}</td>
                <td className={td} title={e.rule.expectedMinutes ? dayRuleText(e.rule) : undefined}>{e.totals.HD || 0}</td>
                <td className={td}>{e.totals.A || 0}</td>
                <td className={`${td} ${e.totals.IN ? "font-bold !text-warning" : ""}`}>{e.totals.IN || 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {employees.length > shown && (
        <button type="button" onClick={() => setShown((n) => n + PAGE)} className="mt-2 text-[12px] font-semibold text-primary">Show more ({employees.length - shown} left)</button>
      )}
    </div>
  );
}

// Bug 2 (2027-01-01): the server's warnings for days with only a check-in or only a check-out. They never stop the save: the day is
// saved as Incomplete (IN) and payroll waits for the time or a Day overrides decision.
export function MissingClockNote({ warnings }) {
  const list = warnings || [];
  if (!list.length) return null;
  return (
    <div role="status" data-testid="missing-clock-note" className="rounded-[12px] border border-warning/40 bg-warning/10 px-3.5 py-2.5 text-[12px] text-foreground">
      <p className="font-bold text-warning">
        {list.length} day{list.length === 1 ? " has" : "s have"} a missing clock time. {list.length === 1 ? "It" : "They"} will be saved as Incomplete (IN):
        not paid or deducted until the time is entered or the day is decided in Attendance › Summary › Day overrides. Payroll won{"'"}t generate until then.
      </p>
      <ul className="mt-1 list-disc pl-5 text-foreground-muted">
        {list.slice(0, 10).map((w) => <li key={`${w.row}-${w.date}`}>{w.reason}</li>)}
        {list.length > 10 && <li>and {list.length - 10} more</li>}
      </ul>
    </div>
  );
}

// problems: [{ Sheet, Row, Employee, Date, Field, Reason }]. Downloaded as a workbook, so text that starts with = stays text.
export function ProblemList({ problems, fileName, title }) {
  if (!problems.length) return null;
  const download = () => {
    const wb = XLSX.utils.book_new();
    const ws = XLSX.utils.json_to_sheet(problems);
    ws["!cols"] = [{ wch: 12 }, { wch: 8 }, { wch: 26 }, { wch: 12 }, { wch: 14 }, { wch: 80 }];
    XLSX.utils.book_append_sheet(wb, ws, "Errors");
    XLSX.writeFile(wb, fileName);
  };
  return (
    <div className="rounded-[12px] border border-error/20 bg-error/5 p-3" data-testid="problem-list">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[12px] font-bold text-error">{title}</p>
        <button type="button" onClick={download} className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-error underline">
          <Download size={13} />Download error list
        </button>
      </div>
      <ul className="max-h-40 space-y-1 overflow-y-auto">
        {problems.slice(0, PAGE).map((p, i) => (
          <li key={i} className="text-[12px] text-foreground">
            <span className="font-semibold">{p.Row ? `Row ${p.Row}` : p.Employee}</span>
            {p.Row && p.Employee ? `, ${p.Employee}` : ""}{p.Date ? `, ${p.Date}` : ""}: <span className="text-foreground-muted">{p.Reason}</span>
          </li>
        ))}
        {problems.length > PAGE && <li className="text-[12px] text-foreground-muted">and {problems.length - PAGE} more in the downloaded list</li>}
      </ul>
    </div>
  );
}
