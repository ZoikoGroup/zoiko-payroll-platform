// Bulk Attendance > Upload Sheet: download a template, read the filled file, check it with the server, then save the good rows.
import { useMemo, useRef, useState } from "react";
import { CheckCircle, Download, FileSpreadsheet, Upload } from "lucide-react";
import * as XLSX from "xlsx";
import { decideOvertime, describeAttendanceSaveError, getEmployeeRoster, previewAttendance } from "../../../service/payrollService";
import { parseAttendanceWorkbook } from "./uploadParser";
import { buildAttendanceTemplate } from "./uploadTemplate";
import { approvalsFromSheet, overtimeStateText, previewInBatches, problemRows, waitingMinutes } from "./attendancePreview";
import { MissingClockNote, PreviewEmployees, PreviewTotals, ProblemList } from "./PreviewTables";
import { formatMinutes } from "./overtimeView";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const YEARS = [2024, 2025, 2026, 2027, 2028];
const ROWS_SHOWN = 200;
const DECISIONS_PER_REQUEST = 2000;

const th = "px-3 py-2.5 text-left text-[10px] font-bold uppercase tracking-widest text-foreground-muted whitespace-nowrap";
const td = "px-3 py-2 text-[12px] text-foreground-muted";
const select = "rounded-[10px] border border-border bg-background px-3 py-1.5 text-[12px] font-semibold text-foreground-muted focus:outline-none focus:border-primary";
const secondary = "border border-border bg-surface-muted rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted transition-all duration-200 hover:border-primary hover:text-primary";
const IDLE = { state: "idle", done: 0, total: 0, data: null, message: "" };

function readWorkbook(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        resolve(XLSX.read(new Uint8Array(evt.target.result), { type: "array", cellDates: true }));
      } catch {
        reject(new Error("Could not read this file. Please ensure it's a valid .xlsx file."));
      }
    };
    reader.onerror = () => reject(new Error("Failed to read the file. Please try again."));
    reader.readAsArrayBuffer(file);
  });
}

// saveRecords = the page's save with the overwrite question; onSaved() refreshes the page afterwards.
export default function UploadSheet({ addToast, scope, countrySuffix, records, weeklyOffFor, isHolidayFor, saveRecords, onSaved, onReviewOvertime }) {
  const fileInputRef = useRef(null);
  const checkIdRef = useRef(0);
  const [fileName, setFileName] = useState("");
  const [parsed, setParsed] = useState([]);
  const [parseError, setParseError] = useState("");
  const [check, setCheck] = useState(IDLE);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null);
  const [mode, setMode] = useState("day");
  const [month, setMonth] = useState(new Date().getMonth());
  const [year, setYear] = useState(new Date().getFullYear());
  const [showClockChoice, setShowClockChoice] = useState(false);

  // Every row with the server's answer beside it. Only rows without any problem are saved.
  const rows = useMemo(() => {
    if (check.state !== "done") return parsed.map((r) => ({ ...r, preview: null }));
    const previews = new Map(check.data.rows.map((r) => [r.row, r]));
    const errors = new Map();
    check.data.errors.forEach((e) => errors.set(e.row, [...(errors.get(e.row) || []), { field: e.field, reason: e.reason }]));
    return parsed.map((r, i) => ({ ...r, errors: [...r.errors, ...(errors.get(i) || [])], preview: previews.get(i) || null }));
  }, [parsed, check]);
  const ready = useMemo(() => rows.filter((r) => r.errors.length === 0 && r.preview), [rows]);
  const problems = useMemo(() => problemRows(rows), [rows]);
  const badRows = rows.filter((r) => r.errors.length > 0).length;
  const noted = rows.filter((r) => r.errors.length === 0 && r.notes.length > 0).length;
  const shownRows = useMemo(() => [...rows].sort((a, b) => (b.errors.length > 0) - (a.errors.length > 0)).slice(0, ROWS_SHOWN), [rows]);

  async function checkWithServer(list) {
    const id = ++checkIdRef.current;
    const good = list.map((r, i) => (r.errors.length === 0 ? i : -1)).filter((i) => i >= 0);
    if (!good.length) { setCheck({ ...IDLE, state: "done", data: { rows: [], employees: [], totals: {}, errors: [] } }); return; }
    setCheck({ ...IDLE, state: "checking", total: 1 });
    try {
      const data = await previewInBatches(previewAttendance, good.map((i) => list[i].record), {
        source: "csv_import",
        onProgress: (done, total) => { if (id === checkIdRef.current) setCheck((c) => ({ ...c, done, total })); },
      });
      if (id !== checkIdRef.current) return;
      const own = (x) => ({ ...x, row: good[x.row] });
      setCheck({ ...IDLE, state: "done", data: { ...data, rows: data.rows.map(own), errors: data.errors.map(own) } });
    } catch (err) {
      if (id === checkIdRef.current) setCheck({ ...IDLE, state: "failed", message: describeAttendanceSaveError(err) });
    }
  }

  async function readFile(file) {
    if (!file) return;
    const id = ++checkIdRef.current;
    setFileName(file.name);
    setParseError("");
    setParsed([]);
    setCheck(IDLE);
    setResult(null);
    try {
      // Every status, so a row for an Inactive employee or one in another country gets a clear reason instead of "not found".
      const [employees, workbook] = await Promise.all([getEmployeeRoster(), readWorkbook(file)]);
      const list = parseAttendanceWorkbook(workbook, { employees, records, uploadMonth: month, uploadYear: year, weeklyOffFor, isHolidayFor, scope });
      if (id !== checkIdRef.current) return;
      setParsed(list);
      await checkWithServer(list);
    } catch (err) {
      if (id === checkIdRef.current) setParseError(err?.message || "Could not read this file. Please ensure it's a valid .xlsx file.");
    }
  }

  function reset() {
    checkIdRef.current += 1;
    setFileName("");
    setParsed([]);
    setParseError("");
    setCheck(IDLE);
    setResult(null);
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  function handleDrop(e) {
    e.preventDefault(); e.stopPropagation();
    readFile(e.dataTransfer?.files?.[0]);
  }

  // "Y" in the OT approved column: recorded after the rows are saved, for the minutes the server counted.
  async function approveFromSheet(savedRows, savedRecords) {
    const savedKeys = new Set(savedRecords.map((r) => `${r.employeeId}|${r.date}`));
    const { decisions, weekly } = approvalsFromSheet(savedRows.map((r) => ({ approved: r.overtimeApproved, preview: r.preview })), savedKeys);
    let approved = 0;
    try {
      for (let i = 0; i < decisions.length; i += DECISIONS_PER_REQUEST) {
        const part = decisions.slice(i, i + DECISIONS_PER_REQUEST);
        await decideOvertime(part, "approved in the upload sheet");
        approved += part.length;
      }
      return { approved, weekly, failed: "", minutes: decisions.reduce((n, d) => n + d.overtimeMinutes, 0) };
    } catch (err) {
      return { approved, weekly, failed: err?.message || "server error", minutes: 0 };
    }
  }

  async function handleSave() {
    if (!ready.length) { addToast?.("No valid rows to save.", "error"); return; }
    setSaving(true);
    try {
      const savedRows = ready;
      const payload = savedRows.map((r) => (r.preview.hoursFromClock ? { ...r.record, hours: r.preview.hours } : r.record));
      let saved;
      try {
        saved = await saveRecords(payload, { reason: "upload sheet overwrite", source: "csv_import" });
        if (!saved) return;                      // cancelled, or an approved run blocks it
      } catch (err) {
        const partial = err?.savedCount ? ` ${err.savedCount} of ${err.totalCount} were saved before the error.` : " Nothing was saved.";
        addToast?.(`Upload failed: ${describeAttendanceSaveError(err)}${partial}`, "error");
        if (err?.savedCount) await onSaved?.();
        return;
      }
      const overtime = await approveFromSheet(savedRows, saved.records);
      setResult({ saved: saved.saved, kept: saved.skippedExisting, skipped: saved.skippedDetails || [], problems, overtime, waiting: waitingMinutes(savedRows.map((r) => r.preview)) - overtime.minutes });
      addToast?.(`Imported ${saved.saved} attendance record(s) from sheet.${saved.skipped ? ` ${saved.skipped} skipped.` : ""}`, saved.skipped ? "warning" : "success");
      if (overtime.failed) addToast?.(`Attendance is saved, but the overtime approvals were not: ${overtime.failed}`, "error");
      await onSaved?.();
    } catch {
      addToast?.("The attendance is saved, but the screen could not be refreshed. Reload the page.", "warning");
    } finally {
      setSaving(false);
    }
  }

  async function downloadTemplate(hasClockData) {
    if (mode !== "day" && hasClockData === undefined) { setShowClockChoice(true); return; }
    setShowClockChoice(false);
    try {
      // Active employees only: the upload refuses inactive ones anyway.
      const list = await getEmployeeRoster({ status: "Active" });
      const employees = (Array.isArray(list) ? list : []).filter(scope.matches).map((e) => ({
        name: e.name || `Employee ${e.employeeCode || e.employeeId}`, code: e.employeeCode || "", dept: e.department || "",
      }));
      if (!employees.length) {
        addToast?.(`No active employees${scope.label ? ` in ${scope.label}` : ""} found (or the employee list couldn't be loaded). Add active employees before downloading the template.`, "error");
        return;
      }
      const { workbook, fileName: name } = buildAttendanceTemplate({ employees, mode, uploadMonth: month, uploadYear: year, hasClockData, countrySuffix });
      XLSX.writeFile(workbook, name);
    } catch (err) {
      addToast?.(`Couldn't build the template: ${err?.message || "the employee list failed to load"}.`, "error");
    }
  }

  const modeHint = { day: "Template for a single day", month: `Template for all days in ${MONTHS[month]} ${year}`, year: `Template for all days in ${year}` }[mode];
  const pickYear = (
    <select aria-label="Year" value={year} onChange={(e) => { setYear(Number(e.target.value)); reset(); }} className={select}>
      {YEARS.map((y) => <option key={y} value={y}>{y}</option>)}
    </select>
  );

  return (
    <div className="space-y-5" data-testid="upload-sheet">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <p className="text-[13px] text-foreground-muted">
          Download the template for the period below, fill it in and upload it here. The rows are checked against your policy before anything is saved.
        </p>
        <button type="button" onClick={() => downloadTemplate()}
          className="inline-flex flex-shrink-0 items-center justify-center gap-2 rounded-[12px] bg-info px-4 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:opacity-90">
          <Download size={15} />Download template
        </button>
      </div>

      <div className="flex items-center gap-3 flex-wrap">
        <div className="flex gap-1 bg-surface-muted rounded-[12px] p-1">
          {[["day", "Day"], ["month", "Month"], ["year", "Year"]].map(([id, text]) => (
            <button key={id} type="button" aria-pressed={mode === id} onClick={() => { setMode(id); reset(); }}
              className={`px-4 py-1.5 rounded-[10px] text-[12px] font-semibold transition-all ${mode === id ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"}`}>
              {text}
            </button>
          ))}
        </div>
        {mode === "month" && (
          <select aria-label="Month" value={month} onChange={(e) => { setMonth(Number(e.target.value)); reset(); }} className={select}>
            {MONTHS.map((name, i) => <option key={name} value={i}>{name}</option>)}
          </select>
        )}
        {mode !== "day" && pickYear}
        <span className="text-[11px] text-foreground-muted">{modeHint}</span>
      </div>

      {result ? (
        <div className="space-y-4" data-testid="upload-result">
          <div className={`flex items-center gap-3 rounded-[12px] px-4 py-3.5 text-[13px] font-semibold border ${
            result.skipped.length || result.problems.length ? "bg-warning/10 text-warning border-warning/20" : "bg-primary/10 text-primary border-primary/20"}`}>
            <CheckCircle size={18} />
            <span>
              Imported {result.saved} attendance record(s).
              {result.kept > 0 && ` ${result.kept} day(s) already recorded were kept.`}
              {result.overtime.approved > 0 && ` ${result.overtime.approved} overtime day(s) approved.`}
            </span>
          </div>
          {(result.overtime.weekly > 0 || result.overtime.failed || result.waiting > 0) && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-border bg-background px-4 py-3 text-[13px] text-foreground">
              <span>
                {result.overtime.failed ? "The overtime approvals in the sheet were not saved. Approve them in the review list."
                  : result.overtime.weekly > 0 ? "Overtime is counted per week here, so approval in the sheet does not apply. Approve it in the review list."
                  : "Some overtime still needs approval before it is paid."}
              </span>
              <button type="button" onClick={onReviewOvertime} className="text-[12px] font-semibold text-primary">Review overtime</button>
            </div>
          )}
          <ProblemList problems={[...result.problems, ...result.skipped.map((s) => ({ Sheet: "", Row: "", Employee: s.rowName || String(s.rowId || "Unknown"), Date: s.date || "", Field: "employee", Reason: s.reason }))]}
            title="Not imported" fileName={`attendance_upload_errors${countrySuffix}.xlsx`} />
          <div className="flex justify-end"><button type="button" onClick={reset} className={secondary}>Upload another file</button></div>
        </div>
      ) : (
        <>
          <div className="border-2 border-dashed border-border rounded-[18px] p-8 text-center transition-all duration-200 hover:border-info hover:bg-info/5"
            onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); }} onDrop={handleDrop}>
            <Upload size={36} className="mx-auto mb-3 text-info" />
            <p className="text-[13px] text-foreground-muted mb-4">Drag &amp; drop your attendance sheet here, or browse to upload.</p>
            <input ref={fileInputRef} type="file" accept=".xlsx,.xls,.csv" aria-label="Attendance sheet" onChange={(e) => readFile(e.target.files?.[0])}
              className="mx-auto block w-full text-[13px] text-foreground-muted file:mr-3 file:rounded-[12px] file:border-0 file:bg-info file:px-4 file:py-2 file:text-[13px] file:font-bold file:text-white file:cursor-pointer sm:w-auto" />
            {fileName && (
              <div className="mt-3 inline-flex items-center gap-2 rounded-[10px] bg-surface-muted px-3.5 py-2">
                <FileSpreadsheet size={14} className="text-info" />
                <span className="text-[13px] text-foreground">{fileName}</span>
              </div>
            )}
          </div>

          {showClockChoice && (
            <div role="dialog" aria-modal="true" aria-label="Template type" className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
              <div className="bg-surface-muted rounded-[18px] shadow-xl w-full max-w-md mx-4 p-6">
                <h3 className="text-[16px] font-bold text-foreground mb-2">Do you have Clock In &amp; Clock Out data?</h3>
                <p className="text-[13px] text-foreground-muted mb-5">Choose the template for the data you have for {mode === "month" ? `${MONTHS[month]} ` : ""}{year}. Each template has an Instructions sheet at the end.</p>
                <div className="flex flex-col gap-3">
                  <button type="button" onClick={() => downloadTemplate(true)} className="w-full rounded-[12px] border-2 border-primary bg-primary/5 px-4 py-3 text-left transition-all hover:bg-primary/10">
                    <span className="text-[13px] font-bold text-primary">Yes, I have Clock In &amp; Clock Out</span>
                    <p className="text-[12px] text-foreground-muted mt-1">One row per employee per day, with times, break, hours, status, leave type and overtime columns</p>
                    <p className="text-[11px] text-foreground-muted mt-1" data-testid="template-hint-clock">Overtime is worked out per day from the times. OT Hours can lower it; OT Approved Y approves it.</p>
                  </button>
                  <button type="button" onClick={() => downloadTemplate(false)} className="w-full rounded-[12px] border-2 border-info bg-info/5 px-4 py-3 text-left transition-all hover:bg-info/10">
                    <span className="text-[13px] font-bold text-info">No, I only have summary data</span>
                    <p className="text-[12px] text-foreground-muted mt-1">One row per employee, with day counts, hours per day and break</p>
                    <p className="text-[11px] text-foreground-muted mt-1" data-testid="template-hint-summary">Add unpaid half days and the month&apos;s overtime total; overtime is added to the last present days.</p>
                  </button>
                  <button type="button" onClick={() => setShowClockChoice(false)} className="w-full rounded-[12px] border border-border px-4 py-2.5 text-[13px] font-semibold text-foreground-muted">Cancel</button>
                </div>
              </div>
            </div>
          )}

          {parseError && <div role="alert" className="rounded-[12px] bg-error/10 px-4 py-3 text-[13px] text-error border border-error/20">{parseError}</div>}

          {check.state === "checking" && (
            <p role="status" className="text-[13px] text-foreground-muted" data-testid="upload-checking">
              Checking {parsed.length} rows with the server{check.total > 1 ? ` (${check.done} of ${check.total})` : ""}…
            </p>
          )}
          {check.state === "failed" && (
            <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-error/20 bg-error/10 px-4 py-3 text-[13px] text-error">
              <span>The rows could not be checked: {check.message} Nothing is saved.</span>
              <button type="button" onClick={() => checkWithServer(parsed)} className="text-[12px] font-semibold underline">Try again</button>
            </div>
          )}

          {check.state === "done" && (
            <div className="space-y-4" data-testid="upload-preview">
              <p className="text-[13px] text-foreground">
                <span className="font-bold text-primary">{ready.length} ready to import</span>
                {badRows > 0 && <span className="ml-2 text-error">· {badRows} with errors, not imported</span>}
                {noted > 0 && <span className="ml-2 text-warning">· {noted} to double-check</span>}
              </p>
              <PreviewTotals preview={check.data} />
              <MissingClockNote warnings={check.data.warnings} />
              <PreviewEmployees employees={check.data.employees} />
              <ProblemList problems={problems} title={`${badRows} row${badRows === 1 ? "" : "s"} with errors`} fileName={`attendance_upload_errors${countrySuffix}.xlsx`} />
              <div className="max-h-80 overflow-auto rounded-[14px] border border-border">
                <table className="min-w-full text-[13px]" data-testid="upload-rows">
                  <thead className="bg-background sticky top-0">
                    <tr>{["Row", "Employee", "Date", "In", "Out", "Hours", "Day", "Overtime", "Check"].map((h) => <th key={h} className={th}>{h}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {shownRows.map((r, i) => (
                      <tr key={i} className={r.errors.length ? "bg-error/5" : ""}>
                        <td className={td}>{r.rowNum}</td>
                        <td className="px-3 py-2 text-[12px] font-medium text-foreground">
                          {r.record.name || `ID: ${r.record.employeeId || "?"}`}
                          {r.record.employeeCode && <span className="block text-[10px] font-normal text-foreground-muted">{r.record.employeeCode}</span>}
                        </td>
                        <td className={`${td} whitespace-nowrap`}>{r.record.date || "-"}</td>
                        <td className={td}>{r.record.checkIn || "-"}</td>
                        <td className={td}>{r.record.checkOut || "-"}</td>
                        <td className={td}>{r.preview?.hours || r.record.hours || "-"}</td>
                        <td className={`${td} whitespace-nowrap`}>
                          <span className="font-bold text-foreground">{r.preview?.code || "-"}</span> {r.record.isHalfDay ? "half day" : r.record.status}
                        </td>
                        <td className={`${td} whitespace-nowrap`}>{r.preview?.overtimeMinutes ? formatMinutes(r.preview.overtimeMinutes) : "-"}{r.overtimeApproved && r.preview?.overtimeMinutes ? ", approved" : ""}</td>
                        <td className={td}>
                          {r.errors.map((e, j) => <p key={j} className="text-[11px] text-error">{e.reason}</p>)}
                          {r.notes.map((n, j) => <p key={j} className="text-[11px] text-warning">{n}</p>)}
                          {!r.errors.length && r.preview?.action === "update" && <p className="text-[11px]">Replaces the saved day</p>}
                          {!r.errors.length && r.preview?.action === "same" && <p className="text-[11px]">Already saved</p>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {rows.length > ROWS_SHOWN && <p className="text-[12px] text-foreground-muted">Showing {ROWS_SHOWN} of {rows.length} rows, errors first. Every ready row is imported.</p>}
              {check.data.employees.some((e) => e.rule.overtime.state !== "ON" && e.rule.overtime.state !== "OFF") && (
                <p className="text-[12px] text-foreground-muted">
                  Overtime columns do not apply to some employees: {[...new Set(check.data.employees.map((e) => e.rule.overtime).filter((o) => o.state !== "ON" && o.state !== "OFF").map((o) => overtimeStateText(o.state).toLowerCase()))].join(", ")}.
                </p>
              )}
            </div>
          )}

          <div className="flex justify-end gap-3 border-t border-border pt-5">
            <button type="button" onClick={reset} className={secondary}>Clear</button>
            <button type="button" onClick={handleSave} disabled={!ready.length || saving} data-testid="upload-save"
              className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white transition-all duration-200 hover:bg-primary-hover disabled:opacity-50">
              {saving ? "Saving..." : `Save ${ready.length || ""} Record(s)`}
            </button>
          </div>
        </>
      )}

      <details className="rounded-[12px] bg-info/10 border border-info/20 p-4 text-[13px] text-foreground-muted">
        <summary className="cursor-pointer text-[12px] font-bold text-info">How the columns work</summary>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Files you already use still work: headers are matched by name, in any order.</li>
          <li>Status: <strong>present</strong>, <strong>absent</strong>, <strong>leave</strong> or <strong>half day</strong>. In a sheet with day numbers as columns, leave days off blank or write <strong>off</strong>.</li>
          <li>Total Hours is calculated when both Check In and Check Out are filled. A blank break counts as 60 minutes; 0 means no break.</li>
          <li>Leave: write <strong>PL</strong> (paid), <strong>UL</strong> (unpaid), <strong>SL</strong> (sick) or <strong>CL</strong> (casual), or fill Leave Type. Leave without a type is saved as unpaid.</li>
          <li>Monthly summary: <strong>Leave</strong> is the total of Paid Leave and Unpaid Leave. Days left over have no type.</li>
          <li><strong>OT Hours</strong> (optional): blank follows your policy, 0 means no overtime that day, and a figure such as 1.5 or 1:30 caps it. It never adds hours that were not worked.</li>
          <li><strong>OT Approved (Y/N)</strong> (optional): Y approves that day{"'"}s overtime when it is saved. N or blank leaves it waiting in Review overtime. Not used where overtime is counted per week.</li>
        </ul>
      </details>
    </div>
  );
}
