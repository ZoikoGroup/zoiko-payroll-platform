// Summary: who was present, absent or on leave, day by day. One server response feeds the cards, list, grid, calendar and exports.
import { useEffect, useMemo, useState } from "react";
import { ChevronDown, Download, X } from "lucide-react";
import * as XLSX from "xlsx";
import { downloadAttendanceGridPdf, getAttendanceGrid } from "../../../../service/payrollService";
import { safeSheetName } from "../attendanceTime";
import EmployeeMultiSelect from "../EmployeeMultiSelect";
import { distinctValues, pruneSelection } from "../employeeSelection";
import { daysBetween } from "../periodPresets";
import AttendanceGrid, { EmployeeCards, Legend } from "./AttendanceGrid";
import CellDetails from "./CellDetails";
import EmployeeCalendar from "./EmployeeCalendar";
import { CODES, FILTER_LABELS, GRID_PAGE_SIZE, MAX_CHOSEN, MAX_GRID_DAYS, csvText, fetchWholeGrid, gridExportRows, kpiCards, recordedDays, summaryList } from "./summaryView";

const button = "inline-flex items-center gap-1.5 rounded-[12px] border border-border bg-surface px-3 py-2 text-[12px] font-semibold text-foreground-muted hover:border-primary hover:text-primary disabled:opacity-50";
const select = "rounded-[12px] border border-border bg-surface px-3 py-2 text-[12px] font-semibold text-foreground focus:outline-none focus:border-primary";
const panel = "rounded-[18px] border border-border bg-surface p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)]";
const VIEWS = [["day", "Day"], ["week", "Week"], ["month", "Month"]];
const typeLabel = (v) => v.replace(/[_-]+/g, " ").replace(/^./, (c) => c.toUpperCase());

function saveBlob(content, type, name) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// employees: active employees of the country chosen at the top of the page. saveRecord(record) resolves true once saved.
export default function SummaryTab({ range, employees, country, countryLabel, countrySuffix, manualOn, refreshKey, saveRecord, addToast, onReviewOvertime, onReviewShortDays, onOpenBulk }) {
  const [chosenIds, setChosenIds] = useState([]);
  const [picking, setPicking] = useState(false);
  const [department, setDepartment] = useState("");
  const [employmentType, setEmploymentType] = useState("");
  const [status, setStatus] = useState("");
  const [views, setViews] = useState({ one: "calendar", many: "day" }); // remembered separately: one employee opens as a calendar
  const [paging, setPaging] = useState({ key: "", page: 1 });
  const [answer, setAnswer] = useState({ key: "", grid: null, error: "" });
  const [tick, setTick] = useState(0);
  const [openDay, setOpenDay] = useState(null); // { employeeId, date }
  const [exporting, setExporting] = useState("");

  const ids = useMemo(() => pruneSelection(chosenIds, employees), [chosenIds, employees]);
  const departments = useMemo(() => distinctValues(employees, "department"), [employees]);
  const types = useMemo(() => [...new Set(distinctValues(employees, "employmentType").map((t) => t.trim().toLowerCase().replace(/[- ]/g, "_")))], [employees]);
  const periodDays = daysBetween(range.start, range.end);
  const tooLong = periodDays > MAX_GRID_DAYS;
  const tooMany = ids.length > MAX_CHOSEN;
  // Everything the server filters by; the exports send exactly the same.
  const params = useMemo(() => ({
    startDate: range.start, endDate: range.end, country,
    ...(ids.length ? { employeeIds: ids } : {}),
    ...(department ? { department } : {}),
    ...(employmentType ? { employmentType } : {}),
    ...(status ? { status } : {}),
  }), [range.start, range.end, country, ids, department, employmentType, status]);
  const filterKey = JSON.stringify(params);
  const page = paging.key === filterKey ? paging.page : 1;
  const key = `${filterKey}|${page}|${refreshKey}|${tick}`;
  useEffect(() => {
    if (tooLong || tooMany) return undefined;
    let cancelled = false;
    getAttendanceGrid({ ...JSON.parse(filterKey), page, pageSize: GRID_PAGE_SIZE })
      .then((grid) => { if (!cancelled) setAnswer({ key, filterKey, grid, error: "" }); })
      .catch((err) => { if (!cancelled) setAnswer({ key, filterKey, grid: null, error: err?.message || "The server did not answer." }); });
    return () => { cancelled = true; };
  }, [key, filterKey, page, tooLong, tooMany]);

  const loading = answer.key !== key;
  const { grid, error } = answer;
  const viewFor = grid?.total === 1 ? "one" : "many";
  const view = views[viewFor];
  const toggleStatus = (next) => setStatus((s) => (s === next ? "" : next));
  const filtered = ids.length > 0 || department || employmentType || status;
  const clearFilters = () => { setChosenIds([]); setDepartment(""); setEmploymentType(""); setStatus(""); };
  const opened = openDay && grid ? { item: grid.items.find((e) => e.employeeId === openDay.employeeId), index: grid.days.findIndex((d) => d.date === openDay.date) } : null;
  const onOpen = useMemo(() => (employeeId, date) => setOpenDay({ employeeId, date }), []);

  async function exportAs(kind) {
    setExporting(kind);
    const name = `attendance_summary${countrySuffix}_${range.start}_to_${range.end}`;
    try {
      if (kind === "PDF") await downloadAttendanceGridPdf(params, `${name}.pdf`);
      else {
        const all = await fetchWholeGrid(getAttendanceGrid, params);
        const rows = gridExportRows(all);
        if (kind === "CSV") saveBlob(csvText(rows), "text/csv;charset=utf-8", `${name}.csv`);
        else {
          const wb = XLSX.utils.book_new();
          const about = [["Period", `${range.start} to ${range.end}`], ["Country", countryLabel || "All countries"], ["Employees", all.total],
            ...(status ? [["Only employees with", FILTER_LABELS[status]]] : []), ...summaryList(all.totals), [], ["Code", "Meaning"], ...CODES.map((c) => [c.code, c.label]), ["+", "Overtime that day"]];
          const summary = XLSX.utils.aoa_to_sheet(about);
          summary["!cols"] = [{ wch: 38 }, { wch: 30 }];
          const sheet = XLSX.utils.aoa_to_sheet(rows);
          sheet["!cols"] = rows[0].map((h, i) => ({ wch: i < 4 ? [14, 28, 18, 9][i] : h.length > 10 ? 14 : /^\d/.test(h) ? 11 : 6 }));
          XLSX.utils.book_append_sheet(wb, summary, "Summary");
          XLSX.utils.book_append_sheet(wb, sheet, safeSheetName("Attendance grid"));
          XLSX.writeFile(wb, `${name}.xlsx`);
        }
      }
      addToast?.(`Exported the attendance summary as ${kind}.`, "success");
    } catch (err) {
      addToast?.(`The ${kind} export failed: ${err?.message || "server error"}`, "error");
    } finally {
      setExporting("");
    }
  }

  const notice = tooLong ? `This view shows at most ${MAX_GRID_DAYS} days. The chosen period has ${periodDays}: choose a shorter one.`
    : tooMany ? `Choose at most ${MAX_CHOSEN} employees, or use the Department and Type filters instead.` : "";

  return (
    <div className="space-y-4" data-testid="summary-tab">
      <div className={`${panel} space-y-3`}>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" aria-expanded={picking} onClick={() => setPicking((v) => !v)} className={button} data-testid="summary-employees">
            {ids.length ? `Selected employees: ${ids.length} of ${employees.length}` : `All employees (${employees.length})`}<ChevronDown size={14} className={picking ? "rotate-180" : ""} />
          </button>
          {departments.length > 1 && <select aria-label="Filter by department" value={department} onChange={(e) => setDepartment(e.target.value)} className={select}><option value="">All departments</option>{departments.map((d) => <option key={d}>{d}</option>)}</select>}
          {types.length > 1 && <select aria-label="Filter by employee type" value={employmentType} onChange={(e) => setEmploymentType(e.target.value)} className={select}><option value="">All employee types</option>{types.map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}</select>}
          {filtered && <button type="button" onClick={clearFilters} className="text-[12px] font-semibold text-foreground-muted underline">Clear filters</button>}
          <span className="ml-auto flex flex-wrap items-center gap-2">
            <button type="button" data-testid="summary-review-overtime" onClick={() => onReviewOvertime(range.end)} className="text-[12px] font-semibold text-primary">Review overtime</button>
            {onReviewShortDays && <button type="button" data-testid="summary-review-short-days" onClick={() => onReviewShortDays(range.end)} className="text-[12px] font-semibold text-primary">Day overrides</button>}
            {["Excel", "CSV", "PDF"].map((kind) => <button key={kind} type="button" onClick={() => exportAs(kind)} disabled={Boolean(exporting || notice) || !grid?.total} className={button}><Download size={13} />{exporting === kind ? "Preparing…" : kind}</button>)}
          </span>
        </div>
        {picking && <EmployeeMultiSelect employees={employees} value={ids} onChange={setChosenIds} />}
        {status && (
          <p className="flex flex-wrap items-center gap-2 text-[12px] text-foreground" data-testid="summary-status-filter">
            Showing only employees with at least one <strong>{FILTER_LABELS[status]}</strong> day. All figures below are for these employees.
            <button type="button" onClick={() => setStatus("")} className="inline-flex items-center gap-1 rounded-full bg-primary/10 px-2 py-0.5 font-semibold text-primary"><X size={11} />Clear</button>
          </p>
        )}
      </div>

      {notice ? <p role="status" className="rounded-[12px] border border-warning/30 bg-warning/10 px-4 py-3 text-[13px] text-foreground" data-testid="summary-notice">{notice}</p>
        : error && !loading ? (
          <div role="alert" className={`${panel} text-center`} data-testid="summary-error">
            <p className="text-[13px] font-semibold text-error">Could not load the attendance summary: {error}</p>
            <button type="button" onClick={() => setTick((n) => n + 1)} className={`${button} mt-3`}>Try again</button>
          </div>
        ) : !grid ? <Skeleton />
          : (
            <div className={`space-y-4 ${loading ? "pointer-events-none opacity-50" : ""}`} aria-busy={loading}>
              <div className={`grid grid-cols-2 gap-3 md:grid-cols-4 ${["xl:grid-cols-7", "xl:grid-cols-8", "xl:grid-cols-9"][(grid.totals.IN ? 1 : 0) + ((grid.totals.HW || 0) + (grid.totals.WW || 0) ? 1 : 0)]}`} data-testid="summary-cards">
                {kpiCards({ totals: grid.totals, total: grid.total, chosen: ids.length, active: employees.length, periodDays, start: range.start, end: range.end }).map((c) => <Card key={c.id} card={c} active={Boolean(status) && status === c.filter} onFilter={toggleStatus} />)}
              </div>
              {grid.total === 0 ? (
                <div className={`${panel} text-center text-[13px] text-foreground-muted`} data-testid="summary-empty">{filtered ? "No employees match these filters." : "There are no employees for this period."}</div>
              ) : (
                <>
                  {recordedDays(grid.totals) === 0 && (
                    <div className={`${panel} flex flex-wrap items-center justify-between gap-3 text-[13px] text-foreground-muted`} data-testid="summary-no-records">
                      No attendance records for this period. Generate them in Bulk Attendance.
                      <button type="button" onClick={onOpenBulk} className={button}>Open Bulk Attendance</button>
                    </div>
                  )}
                  <div className={`${panel} space-y-3`}>
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <Legend totals={grid.totals} filter={status} onFilter={toggleStatus} />
                      <div role="group" aria-label="View" className="hidden rounded-[12px] border border-border p-1 md:flex">
                        {[...(grid.total === 1 ? [["calendar", "Calendar"]] : []), ...VIEWS].map(([id, text]) => (
                          <button key={id} type="button" aria-pressed={view === id} onClick={() => setViews((v) => ({ ...v, [viewFor]: id }))} className={`rounded-[9px] px-3 py-1 text-[12px] font-semibold ${view === id ? "bg-primary text-white" : "text-foreground-muted hover:text-foreground"}`}>{text}</button>
                        ))}
                      </div>
                    </div>
                    <div className="hidden md:block">
                      {view === "calendar" ? (
                        <><h3 className="mb-3 text-[15px] font-bold text-foreground">{grid.items[0].name}</h3><EmployeeCalendar item={grid.items[0]} days={grid.days} filter={status} onOpen={onOpen} /></>
                      ) : <AttendanceGrid grid={grid} view={view} filter={status} onOpen={onOpen} />}
                    </div>
                    <div className="md:hidden"><EmployeeCards grid={grid} filter={status} onOpen={onOpen} /></div>
                    {grid.total > GRID_PAGE_SIZE && (
                      <div className="flex items-center justify-between text-[12px] text-foreground-muted" data-testid="summary-paging">
                        <span>Employees {(grid.page - 1) * GRID_PAGE_SIZE + 1} to {Math.min(grid.page * GRID_PAGE_SIZE, grid.total)} of {grid.total}. Totals cover all {grid.total}.</span>
                        <span className="flex gap-2">
                          <button type="button" disabled={page <= 1} onClick={() => setPaging({ key: filterKey, page: page - 1 })} className={button}>Previous</button>
                          <button type="button" disabled={!grid.hasMore} onClick={() => setPaging({ key: filterKey, page: page + 1 })} className={button}>Next</button>
                        </span>
                      </div>
                    )}
                  </div>
                  <div className={panel} data-testid="summary-list">
                    <h3 className="mb-2 text-[15px] font-bold text-foreground">Attendance Summary</h3>
                    <dl className="grid gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
                      {summaryList(grid.totals).map(([name, value]) => (
                        <div key={name} className="flex items-center justify-between gap-3 border-b border-border py-2"><dt className="text-[12px] text-foreground-muted">{name}</dt><dd className="text-[14px] font-bold text-foreground">{value}</dd></div>
                      ))}
                    </dl>
                    <p className="mt-2 text-[11px] text-foreground-muted">Days and hours added up for every employee in view. Payroll uses the saved status and hours; overtime is paid as its own earning.</p>
                  </div>
                </>
              )}
            </div>
          )}

      {opened?.item && opened.index >= 0 && (
        <CellDetails key={`${openDay.employeeId}|${openDay.date}`} item={opened.item} otBlocked={opened.item.offDayOtBlocked || ""} day={grid.days[opened.index]} cell={opened.item.cells[opened.index]} manualOn={manualOn}
          onSave={saveRecord} onClose={() => setOpenDay(null)} onReviewOvertime={(date) => { setOpenDay(null); onReviewOvertime(date); }} />
      )}
    </div>
  );
}

function Card({ card, active, onFilter }) {
  const body = (
    <>
      <p className="text-[10px] font-bold uppercase tracking-widest text-foreground-muted">{card.label}</p>
      <p className={`mt-0.5 text-[18px] font-bold ${card.tone || "text-foreground"}`}>{card.value}</p>
      <p className="text-[11px] text-foreground-muted">{card.note}</p>
    </>
  );
  const box = "flex flex-col items-start rounded-[12px] border bg-surface px-3.5 py-2.5 text-left";
  if (!card.filter) return <div data-testid={`summary-card-${card.id}`} className={`${box} border-border`}>{body}</div>;
  return <button type="button" data-testid={`summary-card-${card.id}`} aria-pressed={active} title={`Show only employees with ${FILTER_LABELS[card.filter]} days`} onClick={() => onFilter(card.filter)} className={`${box} ${active ? "border-primary ring-2 ring-primary/20" : "border-border hover:border-primary"}`}>{body}</button>;
}

function Skeleton() {
  return (
    <div className="animate-pulse space-y-4" role="status" aria-label="Loading attendance summary" data-testid="summary-loading">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">{Array.from({ length: 7 }, (_, i) => <div key={i} className="h-[74px] rounded-[12px] bg-surface-muted" />)}</div>
      <div className="h-80 rounded-[18px] bg-surface-muted" />
    </div>
  );
}
