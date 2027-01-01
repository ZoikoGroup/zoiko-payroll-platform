// Bulk Attendance: live working-day totals under the form, and the server's preview before saving.
import { useMemo } from "react";
import { MissingClockNote, PreviewEmployees, PreviewTotals, ProblemList, Stat } from "./PreviewTables";
import { formatMinutes } from "./overtimeView";
import { groupLockedProblems, isLockedProblem } from "./overwriteGuard";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const th = "px-3 py-2 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted whitespace-nowrap";
const td = "px-3 py-2 text-[12px] text-foreground-muted whitespace-nowrap";

// groups: [{ country, employees, days }] working days of the chosen period, one entry per country.
export function BulkTotals({ groups, minutesPerDay, standardDay }) {
  const employees = groups.reduce((n, g) => n + g.employees, 0);
  if (!employees) return null;
  const days = [...new Set(groups.map((g) => g.days))].sort((a, b) => a - b);
  const total = groups.reduce((n, g) => n + g.employees * g.days * minutesPerDay, 0);
  return (
    <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="bulk-totals">
      <Stat label="Working days" value={days.join(" / ")}
        note={days.length > 1 ? groups.map((g) => `${g.country || "Other"} ${g.days}`).join(", ") : "per employee in this period"} />
      <Stat label="Hours per day" value={minutesPerDay ? formatMinutes(minutesPerDay) : "—"} note={`standard day ${standardDay}`} />
      <Stat label="Hours per employee" value={minutesPerDay ? days.map((d) => formatMinutes(d * minutesPerDay)).join(" / ") : "—"} note="working days x hours per day" />
      <Stat label="Total working hours" value={minutesPerDay ? formatMinutes(total) : "—"} note={`${employees} employee${employees === 1 ? "" : "s"}`} />
    </div>
  );
}

export default function BulkPreview({ preview, records }) {
  const days = useMemo(() => {
    const byDate = new Map();
    preview.rows.forEach((r) => {
      if (!byDate.has(r.date)) byDate.set(r.date, { date: r.date, record: records[r.row], employees: 0, codes: new Set(), worked: new Set(), overtime: 0 });
      const d = byDate.get(r.date);
      d.employees += 1;
      d.codes.add(r.code);
      d.worked.add(r.workedMinutes);
      d.overtime += r.overtimeMinutes;
    });
    return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date));
  }, [preview, records]);
  // Locked days (an approved / paid run) are one line per employee and run, not one per day.
  const problems = useMemo(() => groupLockedProblems(preview.errors.map((e) => ({
    Sheet: "", Row: "", Employee: records[e.row]?.name || "", Date: records[e.row]?.date || "", Field: e.field, Reason: e.reason,
  }))), [preview, records]);
  const blockingOther = preview.errors.some((e) => e.blocking && !isLockedProblem({ Reason: e.reason }));
  const lockedOnly = !blockingOther && preview.errors.some((e) => isLockedProblem({ Reason: e.reason }));

  return (
    <div className="mt-6 space-y-4" data-testid="bulk-preview">
      <h4 className="text-[13px] font-semibold text-foreground">
        Preview: {days.length} working day{days.length === 1 ? "" : "s"}, {preview.rows.length} record{preview.rows.length === 1 ? "" : "s"}. Nothing is saved yet.
      </h4>
      <PreviewTotals preview={preview} />
      <MissingClockNote warnings={preview.warnings} />
      <ProblemList problems={problems} fileName="bulk_attendance_errors.xlsx"
        title={blockingOther ? "These days can't be saved, and the save is refused until they are left out"
          : lockedOnly ? "These employees are in an approved payroll run. Their days can't be changed: on Generate, choose \"Skip locked employees and save the rest\""
            : "These days will be skipped"} />
      <PreviewEmployees employees={preview.employees} />
      <div className="max-h-60 overflow-auto rounded-[12px] border border-border">
        <table className="w-full" data-testid="bulk-preview-days">
          <thead className="sticky top-0 bg-background">
            <tr>{["Date", "Day", "In", "Out", "Break", "Hours", "Marked", "Employees", "Overtime (all)"].map((h) => <th key={h} className={th}>{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-border">
            {days.map((d) => (
              <tr key={d.date}>
                <td className={td}>{d.date}</td>
                <td className={td}>{WEEKDAYS[new Date(`${d.date}T00:00:00`).getDay()]}</td>
                <td className={td}>{d.record.checkIn}</td>
                <td className={td}>{d.record.checkOut}</td>
                <td className={td}>{d.record.breakMinutes} min</td>
                <td className={`${td} font-bold !text-foreground`}>{[...d.worked].map(formatMinutes).join(" / ")}</td>
                <td className={`${td} font-bold !text-foreground`}>{[...d.codes].filter(Boolean).join(" / ")}</td>
                <td className={td}>{d.employees}</td>
                <td className={td}>{d.overtime ? formatMinutes(d.overtime) : "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-foreground-muted">P = full day. HD = half day (from the half-day hours to under the expected hours: half a day unpaid). A = under the half-day hours (the whole day unpaid). IN = a clock time is missing (decide it in Day overrides).</p>
    </div>
  );
}
