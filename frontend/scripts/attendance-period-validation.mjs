// Item 7: attendance period presets, Custom From / To inputs, per-user memory with failing storage.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as P from "../src/modules/payroll/Attendance/periodPresets.js";
import { parseClockText, toClock12, to24h, calculateHours } from "../src/modules/payroll/Attendance/attendanceTime.js";

const today = new Date(2026, 11, 14); // Mon 14 Dec 2026
assert.deepEqual(P.presetRange("this_month", today), { start: "2026-12-01", end: "2026-12-31" });
assert.deepEqual(P.presetRange("last_month", today), { start: "2026-11-01", end: "2026-11-30" });
assert.deepEqual(P.presetRange("this_week", today), { start: "2026-12-14", end: "2026-12-20" });
assert.deepEqual(P.presetRange("this_pay_period", today), { start: "2026-12-01", end: "2026-12-31" }, "no runs -> calendar month");
const runs = [{ start: "2026-12-01", end: "2026-12-15" }, { start: "2026-11-16", end: "2026-11-30" }];
assert.deepEqual(P.presetRange("this_pay_period", today, runs), runs[0]);
assert.deepEqual(P.presetRange("last_pay_period", today, runs), runs[1], "pay periods come from payroll runs when present");
assert.equal(P.chipForRange({ start: "2026-12-01", end: "2026-12-31" }, today), "this_pay_period".replace("this_pay_period", "this_pay_period"));
assert.equal(P.chipForRange({ start: "2026-12-03", end: "2026-12-09" }, today), "custom");

// per-user memory: round trip, per-user keys, and storage that throws never breaks anything
const mem = new Map(); const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
P.savePeriod("u1", { start: "2026-11-01", end: "2026-11-30" }, store);
assert.deepEqual(P.loadSavedPeriod("u1", store), { start: "2026-11-01", end: "2026-11-30" });
assert.equal(P.loadSavedPeriod("u2", store), null);
const bad = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("quota"); } };
assert.equal(P.loadSavedPeriod("u1", bad), null); P.savePeriod("u1", { start: "a", end: "b" }, bad);
mem.set("zoiko_attendance_period_u3", "{not json"); assert.equal(P.loadSavedPeriod("u3", store), null);

// wiring
const page = readFileSync(new URL("../src/modules/payroll/Attendance/AttendancePage.jsx", import.meta.url), "utf8");
assert.ok(page.includes("<PeriodSelector") && page.includes("savePeriod(") && page.includes("loadSavedPeriod("));
assert.ok(!page.includes("TIME_RANGES.map"), "old 1W/1M/4M chips replaced");

// Records + Summary: chips, From / To inputs for Custom only. The day-by-day grid lives in Summary only.
const selector = readFileSync(new URL("../src/modules/payroll/Attendance/PeriodSelector.jsx", import.meta.url), "utf8");
assert.ok(page.includes('testId="summary-period-selector"') && page.split("<PeriodSelector").length - 1 === 2, "only Records and Summary use the selector");
assert.ok(selector.includes('{active === "custom" && <CustomRangeInputs'), "From / To inputs only for Custom");
assert.ok(!/coverage|calendar/i.test(selector) && !page.includes("<AttendanceGrid") && page.split("<SummaryTab").length - 1 === 1 && !page.includes("coverageByDay"), "one grid, in the Summary tab");
assert.ok(selector.includes("{summary !== null && <div") && page.includes("onChange={applyPeriod} summary={null} />"), "Summary shows its own cards, not a second set of figures");
assert.ok(!page.includes('testId="bulk-period-picker"') && !page.includes('data-testid="bulk-calendar"'), "Bulk has no inline calendar: plain Start/End date inputs");
assert.ok(!page.includes('type="date"\n              value={date}'), "Overview native date input replaced");
// Bulk: Single / All again (default Single)
import { resolveBulkTargetIds } from "../src/modules/payroll/Attendance/employeeSelection.js";
const roster = [{ employeeId: 1 }, { employeeId: 2 }, { employeeId: 3 }];
assert.deepEqual(resolveBulkTargetIds("all", [], roster), [1, 2, 3], "All Employees = every active employee, no list");
assert.deepEqual(resolveBulkTargetIds("single", [2, 9], roster), [2], "Single = the checked employees still active");
assert.deepEqual(resolveBulkTargetIds("single", [], roster), []);
assert.ok(page.includes('useState("single")') && page.includes("data-testid={`bulk-mode-${value}`}") && page.includes('["all", "All Employees"]') && page.includes('["single", "Selected Employees"]') && page.includes('data-testid="bulk-all-count"'));
assert.ok(page.includes("{bulkMode === \"single\" ? (") && page.includes("<EmployeeMultiSelect"), "checklist only in Single mode");

// ── Summary grid ──
import * as V from "../src/modules/payroll/Attendance/Summary/summaryView.js";
const mk = (code, extra = {}) => ({ code, workedMinutes: 0, shortMinutes: 0, halfDay: false, leaveType: null, onHoliday: false, onWeeklyOff: false, overtimeMinutes: 0, notRecorded: false, ...extra });
const dates = ["2026-11-28", "2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]; // Sat Sun Mon Tue Wed Thu
const rowsOf = [
  [mk("WO"), mk("WO"), mk("P", { workedMinutes: 570, overtimeMinutes: 90 }), mk("HD", { workedMinutes: 120 }), mk("A"), mk("H")],
  [mk("P", { workedMinutes: 480 }), mk("WO"), mk("L", { leaveType: "paid" }), mk("UL", { leaveType: "unpaid" }), mk("", { notRecorded: true }), mk("")],
];
const items = rowsOf.map((cells, i) => ({ employeeId: i + 1, employeeCode: `E${i + 1}`, name: i ? "=cmd, \"x\"" : "Asha", department: "Ops", country: i ? "AU" : "IN", rule: {}, cells, totals: V.sumCells(cells) }));
const days = dates.map((d, i) => ({ date: d, weeklyOff: i < 2, future: false, holidays: i === 5 ? [{ name: "Founders", country: "IN" }, { name: "Elsewhere", country: "AU" }] : [], totals: V.sumCells(rowsOf.map((r) => r[i])) }));
const all = { ...V.sumCells(rowsOf.flat()), workingDays: 7, expectedMinutes: 3360 };
const grid = { days, items, totals: all, total: 2, page: 1, hasMore: false };

// every figure comes from the same cells: cards = list = rows = days = weeks = months = export
const cards = Object.fromEntries(V.kpiCards({ totals: all, total: 2, chosen: 1, active: 74, periodDays: 6, start: dates[0], end: dates[5] }).map((c) => [c.id, c]));
assert.deepEqual([cards.present.value, cards.absent.value, cards.leave.value, cards.overtime.value], [3, 1, 2, "1 h 30 min"]);
assert.equal(cards.employees.note, "Selected employees: 1 of 74"); assert.equal(cards.present.note, "50% of recorded days"); assert.equal(cards.leave.note, "1 unpaid");
assert.equal(V.kpiCards({ totals: V.sumCells([]), total: 0, chosen: 0, active: 3, periodDays: 1, start: dates[0], end: dates[0] })[2].note, "No days recorded", "no division by zero");
const listed = Object.fromEntries(V.summaryList(all));
for (const count of [V.presentDays, (t) => t.A, V.leaveDays]) {
  const sum = (parts) => parts.reduce((n, t) => n + count(t), 0);
  assert.equal(count(all), sum(items.map((e) => e.totals))); assert.equal(count(all), sum(days.map((d) => d.totals)));
  for (const group of [V.weeksOf, V.monthsOf]) assert.equal(count(all), sum(items.flatMap((e) => group(days).map((g) => V.sumCells(g.indexes.map((i) => e.cells[i]))))));
}
assert.deepEqual([listed.Present, listed.Absent, listed["Leave (not deducted)"] + listed["Unpaid leave"], listed["Not recorded"]], [3, 1, 2, 1]);
assert.deepEqual(V.weeksOf(days).map((w) => [w.key, w.indexes.length]), [["2026-11-23", 2], ["2026-11-30", 4]], "weeks start on Monday");
assert.deepEqual(V.monthsOf(days).map((m) => [m.label, m.indexes.length]), [["November 2026", 3], ["December 2026", 3]]); assert.equal(V.leadingBlanks("2026-12-01"), 1);
assert.equal(V.holidayNames(days[5], "IN"), "Founders", "another country's holiday is not shown");
assert.deepEqual(["PRESENT", "LEAVE", "NR", "OT", ""].map((f) => rowsOf.flat().filter((c) => V.matchesFilter(c, f)).length), [3, 2, 1, 1, 12]);

// exports: whole grid, page by page, text that can't run as a formula
const asked = [];
const whole = await V.fetchWholeGrid(async (p) => { asked.push(p); return { ...grid, items: [items[p.page - 1]], hasMore: p.page < 2 }; }, { startDate: "a", status: "A" });
assert.ok(whole.items.length === 2 && asked.every((p) => p.status === "A" && p.pageSize === 200) && asked[1].page === 2);
const table = V.gridExportRows(whole);
assert.ok(table.slice(0, 4).every((r) => r.length === table[0].length) && table[0][4] === "2026-11-28");
assert.equal(table[1][6], "P+"); assert.equal(table[2][8], "NR"); assert.equal(table[1].at(-1), 1.5);
assert.deepEqual(table[3].slice(4, 10), [1, 0, 1, 1, 0, 0], "present that day");
const csv = V.csvText(table); assert.ok(csv.startsWith("\uFEFF") && csv.includes(`"'=cmd, ""x"""`) && !csv.includes(",=cmd"));

// editing one day keeps everything else on it
const worked = mk("P", { workedMinutes: 525, halfDay: false, record: { id: 5, status: "present", checkIn: "09:00", checkOut: "18:15", hours: "8.75", overtimeMinutes: 30, notes: "late bus", bonus: "25.00" } });
let form = V.editForm(worked); assert.equal(form.breakMinutes, 30, "break worked out from the saved hours");
assert.equal(V.changeForm(form, "notes", "x").hours, "8.75", "hours stay until a time is changed");
form = V.changeForm(form, "checkOut", "17:15"); assert.equal(form.hours, "7.75");
const sent = V.editedRecord(items[0], "2026-12-01", worked, form);
assert.ok(sent.bonus === 25 && sent.rewards === 0 && sent.notes === "late bus" && sent.hours === "7.75" && sent.breakMinutes === 30 && !("overtimeMinutes" in sent));
assert.equal(V.editForm(mk("P", { record: { status: "present", checkIn: "09:00", checkOut: "06:00", hours: "8" } })).breakMinutes, 60, "times that don't fit the hours: usual break");
const leave = V.editedRecord(items[0], "2026-12-01", worked, { ...form, status: "leave", leaveType: "sick", isHalfDay: true });
assert.deepEqual([leave.leaveType, leave.isHalfDay, leave.hours, leave.checkIn], ["sick", false, "0", null]);
const gone = mk("A", { record: { status: "absent", checkIn: "09:00", checkOut: "18:00", hours: "0" } });
assert.equal(V.changeForm({ ...V.editForm(gone) }, "status", "present").hours, "8");
assert.ok(V.formProblem({ status: "present", checkIn: "09:00", checkOut: "", hours: "8" }, mk("")) && V.formProblem({ status: "present", hours: "" }, mk("")) && V.formProblem({ status: "present", hours: "25" }, mk("")));
assert.equal(V.formProblem({ status: "absent", hours: "" }, mk("")), ""); assert.equal(V.formProblem(V.editForm(worked), worked), "");
assert.ok(V.editBlocked({ date: "2026-12-20", future: true }, mk(""), true, "2026-12-15").includes("future") && V.editBlocked(days[3], worked, false, "2026-12-15").includes("switched off") && V.editBlocked(days[5], mk(""), true, "2026-12-15").includes("not employed"));
assert.equal(V.editBlocked(days[3], worked, true, "2026-12-15"), "");
assert.ok(page.includes("saveRecord={saveSummaryDay}") && page.includes('saveWithOverwriteGuard([record], { reason: "summary day edit" })'), "an edit goes through the overwrite and approved-run checks");
const parts = ["SummaryTab", "AttendanceGrid", "EmployeeCalendar", "CellDetails"].map((n) => readFileSync(new URL(`../src/modules/payroll/Attendance/Summary/${n}.jsx`, import.meta.url), "utf8")).join("");
assert.ok(!/\blate\b/i.test(parts) && parts.split("getAttendanceGrid(").length - 1 === 1, "no late label; one request feeds everything");
// Clock boxes: typed 12-hour hh:mm + ONE AM/PM selector (no browser time picker with a hidden "--" AM/PM part).
assert.deepEqual(parseClockText("9"), { time: "09:00", period: null });
assert.deepEqual(parseClockText("09:00"), { time: "09:00", period: null });
assert.deepEqual(parseClockText("0930"), { time: "09:30", period: null });
assert.deepEqual(parseClockText("7.15 pm"), { time: "07:15", period: "PM" });
assert.deepEqual(parseClockText("19:00"), { time: "07:00", period: "PM" });
assert.deepEqual(parseClockText("00:30"), { time: "12:30", period: "AM" });
for (const bad of ["", "25:00", "9:75", "13pm", "abc", "9:0"]) assert.equal(parseClockText(bad), null, bad);
assert.deepEqual(toClock12("19:00", "AM"), { time: "07:00", period: "PM" }, "a saved 24-hour time shows as PM");
assert.deepEqual(toClock12("07:00", "PM"), { time: "07:00", period: "PM" });
assert.equal(toClock12("", "AM"), null);
assert.equal(to24h("07:00", "PM"), "19:00");
assert.equal(calculateHours("09:00", "07:00", 0, "AM", "PM"), "10h 0m", "9 AM to 7 PM is 10 hours");
const clock = readFileSync(new URL("../src/modules/payroll/Attendance/ClockTimeInput.jsx", import.meta.url), "utf8");
assert.ok(!page.includes('type="time"'), "no browser time pickers on the attendance page");
assert.equal(page.split("<ClockTimeInput").length - 1, 4, "bulk and per-employee clock in / out use the one control");
assert.ok(clock.includes('type="text"') && clock.includes('placeholder="hh:mm"') && clock.split("<select").length - 1 === 1, "one AM/PM selector");
assert.ok(page.includes("Clock in is missing or not a valid time") && page.includes("Clock out is missing or not a valid time"));
// Summary of a period with no saved attendance (2026-12-31): no rows from today's unsaved Records grid, so the table and
// exports always match the cards; the empty message names the period.
{
  const start = page.indexOf("const employeeAttendanceSummary = useMemo(");
  const body = page.slice(start, page.indexOf("}, [summaryRows, summaryError]);", start));
  assert.ok(start > 0 && body.length > 0, "summary rows depend only on the server rows");
  assert.ok(!body.includes("visibleRecords") && !body.includes("totalDays: 1"), "no fallback to today's unsaved grid");
  assert.ok(page.includes("No attendance saved for {formatDisplayDate(periodRange.start)}"), "empty message names the period");
}
// Bug 2 (2027-01-01): a day with only a check-in or only a check-out is IN (Incomplete): its own code, card, list line, export column,
// popup text, preview warning and Day overrides / run-panel notice.
{
  const inc = mk("IN", { missingClock: "check_out", record: { status: "present", checkIn: "09:00", checkOut: null, hours: null } });
  const t = V.sumCells([inc, mk("P", { workedMinutes: 480 })]);
  assert.equal(t.IN, 1); assert.equal(V.recordedDays(t), 2, "an incomplete day is a recorded day");
  assert.ok(V.CODES.some((c) => c.code === "IN" && c.label === "Incomplete (clock time missing)"));
  const ids = (totals) => V.kpiCards({ totals, total: 1, chosen: 0, active: 1, periodDays: 2, start: dates[0], end: dates[1] }).map((c) => c.id);
  assert.ok(ids(t).includes("incomplete") && !ids(V.sumCells([mk("P")])).includes("incomplete"), "the Incomplete card shows only when there is one");
  assert.equal(Object.fromEntries(V.summaryList(t))["Incomplete (clock time missing)"], 1);
  assert.ok(V.cellTitle({ name: "Ravi" }, { date: "2026-10-22" }, inc).includes("Check-out missing"));
  const rows = V.gridExportRows({ days: [{ date: "2026-10-22", totals: t }], items: [{ employeeCode: "E1", name: "Ravi", cells: [inc], totals: t }], totals: t });
  assert.ok(rows[0].includes("Incomplete") && rows[1].includes("IN") && rows.slice(0, 2).every((r) => r.length === rows[0].length), "export has an Incomplete column (full name); the day cell keeps IN");
  const { mergePreviews } = await import("../src/modules/payroll/Attendance/attendancePreview.js");
  const merged = mergePreviews([[4, 7]], [{ rows: [], employees: [], totals: {}, errors: [], warnings: [{ row: 1, date: "2026-10-22", reason: "x" }] }]);
  assert.deepEqual(merged.warnings.map((w) => w.row), [7], "preview warnings keep the caller's row positions");
  const read = (f) => readFileSync(new URL(`../src/modules/payroll/${f}`, import.meta.url), "utf-8");
  assert.ok(read("Attendance/PreviewTables.jsx").includes("export function MissingClockNote") && read("Attendance/BulkPreview.jsx").includes("<MissingClockNote")
    && read("Attendance/UploadSheet.jsx").includes("<MissingClockNote"), "bulk and upload previews warn about a missing clock time");
  assert.ok(read("Attendance/ShortDaysReview.jsx").includes('data-testid="short-days-missing-clock"') && read("Attendance/ShortDaysReview.jsx").includes("Not decided (payroll waits)"));
  const panel = read("PayRollRuns/AttendanceReadinessPanel.jsx");
  assert.ok(panel.includes("Missing clock times — payroll can't run") && panel.includes('data-testid="readiness-clock-table"') && panel.includes("clockDays > 0"),
    "the run panel blocks and lists days with a missing clock time");
}
// Bug 3 (2027-01-01, refactored): work on a public holiday / weekly off is HW / WW: its own codes, card and list lines, hours on working days
// shown apart. How it is paid (Normal / OT - Full day / OT - Half day) is chosen in manual entry, clock in/out and Summary only; the upload
// keeps such rows as Normal. Totals columns use full names; the day cells keep the short codes.
{
  const hw = mk("HW", { workedMinutes: 480, offDayWork: "holiday", record: { status: "present", hours: "8", offDayPay: "ot_full" } });
  const t = V.sumCells([hw, mk("P", { workedMinutes: 480 })]);
  assert.equal(t.HW, 1); assert.equal(t.offDayMinutes, 480); assert.equal(V.workingDayMinutes(t), 480, "working-day hours leave out holiday work");
  assert.ok(["HW", "WW"].every((c) => V.CODES.some((x) => x.code === c)));
  assert.ok(V.matchesFilter(hw, "OFFDAY") && !V.matchesFilter(hw, "PRESENT"), "holiday work has its own filter, not Present");
  const cards = V.kpiCards({ totals: t, total: 1, chosen: 0, active: 1, periodDays: 2, start: dates[0], end: dates[1] });
  assert.ok(cards.some((c) => c.id === "offday" && c.filter === "OFFDAY"), "the Holiday / off-day work card shows when there is some");
  assert.equal(Object.fromEntries(V.summaryList(t))["Worked on a holiday"], 1);
  assert.equal(V.offDayPayOf(hw), "ot_full"); assert.equal(V.OFF_DAY_PAY_MARK[V.offDayPayOf(hw)], "OT 1");
  assert.equal(V.offDayPayOf(mk("P", { workedMinutes: 480 })), null, "a working day has no holiday-work pay");
  assert.equal(V.editForm(hw).offDayPay, "ot_full");
  const item = { employeeId: 7, name: "A", rule: {} };
  assert.equal(V.editedRecord(item, dates[0], hw, { ...V.editForm(hw), offDayPay: "ot_half" }).offDayPay, "ot_half", "Summary saves the choice");
  assert.ok(!("offDayPay" in V.editedRecord(item, dates[0], mk("P", { record: { status: "present", hours: "8" } }), V.editForm(mk("P", {})))),
    "a working day never sends it");
  const rows = V.gridExportRows({ days: [], items: [], totals: { ...t, employees: 1 } });
  assert.ok(rows[0].includes("Holiday work") && rows[0].includes("Weekly-off work") && rows[0].includes("Hours worked") && !rows[0].includes("HW"),
    "export totals have full column names");
  const read = (f) => readFileSync(new URL(`../src/modules/payroll/${f}`, import.meta.url), "utf-8");
  assert.ok(!read("Attendance/ShortDaysReview.jsx").includes("holiday-work-section"), "Day overrides no longer lists holiday work");
  assert.ok(!read("PayrollPolicy/LeaveOvertimeTab.jsx").includes("holiday-work-pay") && !read("PayrollPolicy/PayrollPolicyPage.jsx").includes("holidayWorkPay"),
    "no Policy default for holiday work");
  assert.ok(read("Attendance/Summary/CellDetails.jsx").includes('data-testid="cell-off-day-pay"'), "Summary: the choice in the day window");
  assert.ok(read("Attendance/Summary/AttendanceGrid.jsx").includes('"Weekly-off work"') && read("Attendance/Summary/AttendanceGrid.jsx").includes("cell-off-day-ot"),
    "grid: full column names and the OT 1 / OT ½ mark");
  const page = read("Attendance/AttendancePage.jsx");
  assert.ok(page.includes('data-testid="clock-off-day-pay"') && page.includes("<OffDayPayTable"), "clock in/out and manual entry: the choice");
  assert.ok(read("Attendance/uploadTemplate.js").includes("Set OT in Summary") && !read("Attendance/uploadTemplate.js").includes("skipped automatically"),
    "the upload instructions say where OT is set");
  assert.ok(read("Attendance/uploadParser.js").includes("record.offDayWork") && !read("Attendance/uploadParser.js").includes("offDayPay"),
    "the upload keeps a worked holiday row, with no OT choice");
}
console.log("attendance period validation passed");
