// Overtime UI: policy rate section, the overtime card in Bulk, the sheet's OT columns, the review list, run-preview earning line.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DEFAULT_LEAVE_DAYS, OWN_OVERTIME_COUNTRIES, workingDaysMismatch, cleanOvertimeRates, overtimeExample, overtimeMissing, overtimeRateProblem, ratePlaces } from "../src/modules/payroll/PayrollPolicy/policyMath.js";
import { formatMinutes, pendingDecisions, rowKey } from "../src/modules/payroll/Attendance/overtimeView.js";
import { approvalsFromSheet, categoryName, thresholdText, overtimeCardView, overtimeOverride, overtimeRateText, previewBatches, previewInBatches, problemRows, waitingMinutes } from "../src/modules/payroll/Attendance/attendancePreview.js";
import { overtimeApprovedCell, overtimeCellMinutes, parseAttendanceWorkbook } from "../src/modules/payroll/Attendance/uploadParser.js";
import { weeklyOffLabel, weeklyOffResolver } from "../src/modules/payroll/Attendance/weeklyOff.js";
import { buildAttendanceTemplate } from "../src/modules/payroll/Attendance/uploadTemplate.js";
import * as XLSX from "xlsx";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
const pol = read("../src/modules/payroll/PayrollPolicy/PayrollPolicyPage.jsx") + read("../src/modules/payroll/PayrollPolicy/LeaveOvertimeTab.jsx");
const att = read("../src/modules/payroll/Attendance/AttendancePage.jsx");
const runs = read("../src/modules/payroll/PayRollRuns/RunsTable.jsx");
const svc = read("../src/service/payrollService.js");

assert.ok(pol.includes('data-testid="overtime-rate"') && pol.includes("Overtime payment rate per hour") && pol.includes("overtimeHourlyRates: cleanOvertimeRates(overtimeHourlyRates)"));
for (const gone of ["overtimeMultiplier", "overtimeBasis", "overtimeBase", "overtimeTier2", "Counted per", "Hourly rate taken from", "MULTIPLIER_CHOICES", "Custom overtime multiplier"]) {
  assert.ok(!pol.includes(gone), `removed from the Policy screen: ${gone}`);
}
assert.ok(pol.includes("policy.overtimeRateCurrencies") && pol.includes("getCurrencySymbol(currency)"), "one rate per payroll currency, from the server, with its symbol");
assert.ok(pol.includes('data-testid="overtime-law-countries"'), "countries paid at their legal multiplier are named");
assert.ok(pol.includes("overtimeIncomeTax: overtimeIncomeTax !== false"), "the switch is saved");
assert.ok(pol.includes('data-testid="overtime-income-tax"') && pol.includes("rule.overtimeIncomeTax !== false") && pol.includes("onChange({ overtimeIncomeTax: v })"), "income tax on overtime switch, on by default");
{
  // Plan C (2026-12-29): one switch on Employee Categories ("Working hours come from"); Leave & Overtime only says where overtime starts.
  const hours = read("../src/modules/payroll/PayrollPolicy/WorkingHoursCard.jsx") + read("../src/modules/payroll/PayrollPolicy/policyMath.js");
  assert.ok(hours.includes("HOURS_SOURCES") && hours.includes('"category_hours"') && hours.includes("onOvertime({ thresholdSource: s.value })"), "working hours: standard day or employee categories");
  assert.ok(hours.includes('data-testid="hours-source-notice"') && hours.includes("shorterCategories("), "notice when a category runs shorter than the standard day");
  assert.ok(pol.includes('data-testid="overtime-threshold"') && pol.includes('data-testid="overtime-starts-after"') && pol.includes("Change it in Employee Categories")
    && !pol.includes("THRESHOLD_CHOICES") && !pol.includes("<StandardDayEditor"), "Leave & Overtime: one line, no picker, no standard day card");
}
assert.ok(pol.includes("Also count weekly overtime") && pol.includes("onChange({ weeklyOvertimeEnabled: v })") && pol.includes("never paid twice"), "weekly overtime switch, off by default");
assert.ok(pol.includes('thresholdSource: thresholdSource === "category_hours" ? "category_hours" : "standard_day"') && pol.includes("weeklyOvertimeEnabled: weeklyOvertimeEnabled === true"), "both settings are saved");
{
  const sd = read("../src/modules/payroll/Attendance/ShortDaysReview.jsx");
  const sum = readFileSync(new URL("../src/modules/payroll/Attendance/Summary/SummaryTab.jsx", import.meta.url), "utf8");
  const runs = read("../src/modules/payroll/PayRollRuns/RunsTable.jsx") + read("../src/modules/payroll/PayRollRuns/RunDetailPage.jsx");
  assert.ok(['value: "full"', 'value: "half"', 'value: "unpaid"'].every((c) => sd.includes(c)) && sd.includes("decideShortDays(") && sd.includes("As the rule (") && sd.includes("DAY_RESULT_LABELS[i.result]"), "day overrides: full / half / unpaid per day, none = the rule's own result");
  assert.ok(sd.includes("i.locked") && sd.includes("Reason (optional"), "locked days cannot change; the reason is optional");
  assert.ok(sum.includes('data-testid="summary-review-short-days"') && att.includes("<ShortDaysReview"), "opened from Summary");
  assert.ok(runs.includes('data-testid="short-days-note"') && runs.includes("shortDaysNote: e.shortDaysNote"), "the run review warns about short days without a choice");
  assert.ok(!runs.includes("hoursShortNote") && runs.includes("shortDaysNote: e.shortDaysNote"), "the run review names the deducted days; the old never-deducted line is gone");
  assert.ok(!pol.includes("short-day-choice-required") && !pol.includes("shortDayChoiceRequired"), "half-day rule: deductions are automatic, nothing waits for a choice before approval");
  assert.ok(svc.includes("/api/payroll/attendance/short-days") && svc.includes("/api/payroll/attendance/short-days/decisions"));
}
assert.ok(pol.includes("never include overtime") && pol.includes('data-testid="overtime-tax-warning"'), "contributions note and legal warning");
assert.ok(!att.includes('id: "overtime"') && att.includes("<OvertimeReview") && att.includes("<OvertimeCard") && readFileSync(new URL("../src/modules/payroll/Attendance/Summary/SummaryTab.jsx", import.meta.url), "utf8").includes('data-testid="summary-review-overtime"'), "review opens from the Bulk card and from Summary, not from a tab");
assert.ok(att.includes('data-testid="records-overtime"') && att.includes('"Overtime Hours": overtime'), "Records shows and exports overtime");
assert.ok(svc.includes('"/api/payroll/overtime/decisions"') && svc.includes('"/api/payroll/overtime"'));
assert.ok(runs.includes('data-testid="overtime-line"') && runs.includes("emp.overtimeLabel"), "run preview shows its own overtime line");
const detail = read("../src/modules/payroll/PayRollRuns/RunDetailPage.jsx");
assert.ok(detail.includes("monthlyExtra: Number(e.overtime) || 0") && runs.includes("Number(emp.monthlyGross) - (Number(emp.overtime) || 0)") && runs.includes("fmtCurrencyLocal(grossShown, empFmt)"),
  "overtime is shown in Extra / Benefits after the regular monthly gross, never twice");

assert.equal(formatMinutes(150), "2 h 30 min");
const items = [
  { employeeId: 1, unit: "day", key: "2026-01-05", status: "pending", overtimeMinutes: 120 },
  { employeeId: 1, unit: "day", key: "2026-01-06", status: "approved", overtimeMinutes: 60 },
];
const sel = new Set(items.map(rowKey));
assert.deepEqual(pendingDecisions(items, sel, "approve"), [{ employeeId: 1, unit: "day", key: "2026-01-05", action: "approve", overtimeMinutes: 120 }], "bulk approve touches pending rows only");

// Policy > Leave & Overtime: the live example is payroll's own sum (hours x rate, rounded once), and a missing rate is named by currency.
assert.deepEqual(overtimeExample({ rate: "250", currency: "INR" }), { rate: 250, hours: 5, amount: 1250 }, "spec example: 5 h x 250 = 1,250");
assert.equal(overtimeExample({ rate: "250.50", currency: "INR", hours: 2.5 }).amount, 626.25);
assert.equal(overtimeExample({ rate: "1500", currency: "JPY", hours: 0.5 + 1 / 60 }).amount, 775);
for (const bad of ["", null, "0", "-1", "x", "12.345"]) assert.equal(overtimeExample({ rate: bad, currency: "INR" }), null, String(bad));
assert.deepEqual([ratePlaces("INR"), ratePlaces("jpy"), ratePlaces("GBP")], [2, 0, 2]);
for (const ok of ["250", "250.5", "250.50", "1,250.75", " 12 ", "1000000"]) assert.equal(overtimeRateProblem(ok, "INR"), null, ok);
for (const [bad, cur, msg] of [["-5", "INR", /numbers only/], ["0", "INR", /more than 0/], ["abc", "INR", /numbers only/], ["1e3", "INR", /numbers only/],
  ["12.345", "INR", /2 decimal/], ["10.5", "JPY", /whole amount/], ["1000001", "INR", /too high/]]) assert.match(overtimeRateProblem(bad, cur), msg, bad);
assert.equal(overtimeRateProblem("", "INR"), null, "blank = no rate");
assert.deepEqual(cleanOvertimeRates({ inr: "1,250.50", GBP: "", JPY: " 1500 " }), { INR: "1250.50", JPY: "1500" });
const currencies = [{ currency: "INR", countries: ["IN"], lawCountries: [] }, { currency: "ZAR", countries: [], lawCountries: ["ZA"] }, { currency: "GBP", countries: ["UK"], lawCountries: [] }];
assert.deepEqual(overtimeMissing({ enabled: true, overtimeHourlyRates: { INR: "250" } }, currencies), ["GBP"], "ZA follows its law, so ZAR needs no rate");
assert.deepEqual(overtimeMissing({ enabled: true, overtimeHourlyRates: { INR: "250", GBP: "12" } }, currencies), []);
assert.deepEqual(overtimeMissing({ enabled: false }, currencies), [], "nothing is missing while overtime is off");
assert.equal(overtimeRateText({ rateSource: "organisation", currency: "INR", hourlyRate: "250.00" }), "\u20B9250 per hour");
assert.equal(overtimeRateText({ rateSource: "organisation", currency: "GBP", hourlyRate: "12.50" }), "\u00A312.5 per hour");
assert.equal(overtimeRateText({ rateSource: "country law", multiplier: "1.5" }), "1.5x (country law)");
assert.ok(pol.includes("last 120 days") && pol.includes('data-testid="overtime-not-set"') && pol.includes('data-testid="overtime-example"'));

// Facts shown on the screen are the server's.
const managed = read("../../backend/app/modules/payroll/overtime.py").match(/COUNTRY_MANAGED = \{([\s\S]*?)\n\}/)[1];
assert.deepEqual([...managed.matchAll(/^ {4}"([A-Z]{2})":/gm)].map((m) => m[1]).sort(), [...OWN_OVERTIME_COUNTRIES].sort());
const totals = read("../../backend/app/modules/payroll/service.py").match(/_DEFAULT_LEAVE_TOTALS = (\{.*?\})/)[1];
assert.deepEqual(JSON.parse(totals), DEFAULT_LEAVE_DAYS);

// Attendance phase 6: a category's working days against the weekly off days; the upload dialog explains each template.
assert.equal(workingDaysMismatch({ workingDays: 5 }, null), null, "5 days and each country's 2-day weekend agree");
assert.equal(workingDaysMismatch({ workingDays: 5 }, [5, 6]), null);
assert.ok(workingDaysMismatch({ workingDays: 6 }, null).includes("leaves 5"), "6 days against a 2-day weekend is pointed out");
assert.ok(workingDaysMismatch({ workingDays: 5 }, [6]).includes("leave 6") && workingDaysMismatch({ workingDays: 5 }, [6]).includes("Integrations › Attendance"));
assert.equal(workingDaysMismatch({ workingDays: 0 }, [5, 6]), null, "no fixed schedule: nothing to compare");
{
  const cats = read("../src/modules/payroll/PayrollPolicy/EmployeeCategoriesTab.jsx");
  const upl = read("../src/modules/payroll/Attendance/UploadSheet.jsx");
  assert.ok(cats.includes("category-days-mismatch-") && pol.includes("weeklyOffDays={Array.isArray(view.attendanceWeeklyOffDays)"), "the warning sits on each category card");
  assert.ok(cats.includes("Day overrides") && cats.includes("half a day unpaid") && cats.includes("weekly overtime is on") && !cats.includes("payroll does not use it"), "help text says what each number now does");
  assert.ok(cats.includes("<WorkingHoursCard") && cats.includes("category-daily-locked-") && cats.includes('data-testid="weekly-off-location"'), "switch on top, daily hours greyed on the standard day");
  assert.ok(upl.includes('data-testid="template-hint-clock"') && upl.includes('data-testid="template-hint-summary"') && upl.includes("Instructions sheet"));
}

// ── Overtime card: what is shown and what a generated row carries ──
const rule = (overtime, extra = {}) => ({ country: "IN", standardDayMinutes: 480, overtime: { state: "ON", basis: "daily", dailyThresholdMinutes: 480, weeklyThresholdMinutes: null, rateSource: "organisation", currency: "INR", hourlyRate: "250.00", minimumMinutes: 30, approvalRequired: true, ...overtime }, ...extra });
const view = (groups, workedMinutes, minutes = null) => overtimeCardView({ groups, workedMinutes, minutes });
let v = view([rule()], 540);
assert.deepEqual([v.state, v.suggested, v.counted, v.belowMinimum, v.approvalRequired], ["on", 60, 60, false, true]);
assert.equal(overtimeOverride(v, true), null, "untouched = counted automatically, as payroll does today");
assert.equal(overtimeOverride(v, false), 0, "switched off for this run = no overtime");
assert.equal(overtimeOverride(view([rule()], 540, 45), true), 45, "lowered");
assert.deepEqual([view([rule()], 540, 600).counted, overtimeOverride(view([rule()], 540, 600), true)], [60, null], "never above the time worked");
assert.equal(view([rule()], 500).belowMinimum, true, "20 minutes is under the policy minimum of 30");
assert.equal(view([rule()], null).suggested, 0, "no clock times yet");
assert.equal(view([rule({ basis: "weekly", dailyThresholdMinutes: null, weeklyThresholdMinutes: 2400 })], 500).belowMinimum, false, "a week is not judged by one day");
for (const [state, shown] of [["OFF", "off"], ["RULE_NOT_CONFIGURED", "not_set"], ["COUNTRY_MANAGED", "managed"]]) {
  v = view([rule({ state })], 540);
  assert.equal(v.state, shown);
  assert.equal(overtimeOverride(v, false), undefined, `${state}: nothing is sent, so a saved value is kept`);
}
v = view([rule(), rule({}, { country: "AU" }), rule({ state: "COUNTRY_MANAGED" }, { country: "SA" }), rule({ rateSource: "country law", multiplier: "1.25", hourlyRate: undefined, currency: "AED" }, { country: "AE" })], 540);
assert.deepEqual([v.managed, v.rules.map((r) => r.countries)], [["SA"], [["IN", "AU"], ["AE"]]], "one line per different rule");
// Attendance phase 5: the Bulk card names where overtime starts and points short days to their review.
{
  const pt = rule({ dailyThresholdMinutes: 240, thresholdLabel: "Part Time expected hours" }, { category: "part_time", minimumMinutes: 120 });
  const ft = rule({ thresholdLabel: "Standard working day" }, { category: "full_time", minimumMinutes: 240 });
  assert.equal(thresholdText(pt.overtime), "4 h (Part Time expected hours)");
  assert.deepEqual([view([pt], 360).suggested, view([pt], 360).startsAfter], [120, "4 h (Part Time expected hours)"], "6 h on a 4 h category: 2 h extra");
  // Half-day rule (2026-12-31): Part Time 4 h / 2 h minimum, Full Time 8 h / 4 h minimum, 10 min grace.
  const hours = (g, expectedMinutes, minimumMinutes) => ({ ...g, expectedMinutes, minimumMinutes, graceMinutes: 10 });
  const pth = hours(pt, 240, 120), fth = hours(ft, 480, 240);
  assert.deepEqual(view([pth, fth], 180).dayResults.map((c) => [c.category, c.result]), [["part_time", "half"], ["full_time", "below_minimum"]], "3 h: half day for Part Time, absent for Full Time");
  assert.deepEqual(view([fth], 470).dayResults.map((c) => c.result), ["full"], "7 h 50 is a full day within the 10 min grace");
  assert.deepEqual(view([fth], 300).dayResults.map((c) => c.result), ["half"], "5 h: from the minimum to under the expected hours");
  assert.deepEqual(view([fth], null).dayResults, [], "no clock times: nothing judged yet");
  assert.equal(view([fth], 300).dayResults[0].rule, "Full day: 8 h or more (10 min grace) · Half day: 4 h to under 8 h · Under 4 h: absent", "the same sentence the server sends");
  assert.equal(categoryName("part_time"), "Part Time");
  const card = read("../src/modules/payroll/Attendance/OvertimeCard.jsx");
  assert.ok(card.includes('testId="day-result-note"') && card.includes("Day overrides") && card.includes("view.startsAfter") && card.includes("thresholdText(r)"));
}

// ── Preview requests: an employee is never split, and the answers keep the caller's row numbers ──
const recs = [1, 2, 1, 3, 2, 1].map((employeeId, i) => ({ employeeId, date: `2026-01-0${i + 1}`, status: "present", hours: "8" }));
assert.deepEqual(previewBatches(recs, 3), [[0, 2, 5], [1, 4, 3]]);
const asked = [];
const fake = async (records, opts) => {
  asked.push(opts);
  return { rows: records.map((r, row) => ({ row, employeeId: r.employeeId, date: r.date })), employees: [{ employeeId: records[0].employeeId, name: `E${records[0].employeeId}` }],
    totals: { P: records.length }, errors: [{ row: 0, field: "date", reason: "x" }] };
};
const many = Array.from({ length: 2300 }, (_, i) => ({ employeeId: (i % 23) + 1, date: `2026-01-${String((i % 28) + 1).padStart(2, "0")}`, status: "present" }));
const merged = await previewInBatches(fake, many, { source: "csv_import" });
assert.equal(asked.length, 3);
assert.ok(asked.every((o) => o.periodStart === "2026-01-01" && o.periodEnd === "2026-01-28" && o.source === "csv_import"), "every request counts the same period");
assert.ok(merged.rows.length === 2300 && merged.totals.P === 2300 && merged.rows.every((r, i) => r.row === i && r.employeeId === many[i].employeeId && r.date === many[i].date));

// ── "OT hours" and "OT approved (Y/N)" columns ──
assert.deepEqual(["", null, "0", "1.5", 2, "1:30", " 2:05 "].map(overtimeCellMinutes), [null, null, 0, 90, 120, 90, 125]);
for (const bad of ["abc", "-1", "25", "1:75"]) assert.ok(Number.isNaN(overtimeCellMinutes(bad)), bad);
assert.deepEqual(["Y", "yes", 1, "n", "", undefined, "maybe"].map(overtimeApprovedCell), [true, true, true, false, false, false, null]);

// ── Weekly off days follow each employee's country (bug 23: Saudi Arabia = Fri + Sat), as the payroll attendance check ──
{
  const offFor = weeklyOffResolver(null, { default: [5, 6], byCountry: { SA: [4, 5] } });
  assert.deepEqual([offFor("SA"), offFor("sa"), offFor("IN"), offFor("")], [[5, 6], [5, 6], [0, 6], [0, 6]]);
  assert.deepEqual(weeklyOffResolver([4, 5], null)("IN"), [5, 6], "a weekend saved on the Payroll Policy applies to everyone");
  assert.deepEqual(weeklyOffResolver(undefined, undefined)("SA"), [5, 6], "before the policy loads, the fallback table already knows Saudi Arabia");
  assert.equal(weeklyOffLabel(offFor, ["SA"]), "Fri & Sat");
  assert.equal(weeklyOffLabel(offFor, ["IN", "SA"]), "Sat & Sun: IN; Fri & Sat: SA");
  const team = [{ employeeId: 7, employeeCode: "S1", name: "Ahmed Al-Harbi", employeeStatus: "Active", countryCode: "SA" },
                { employeeId: 8, employeeCode: "I1", name: "Asha Rao", employeeStatus: "Active", countryCode: "IN" }];
  const sheet = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(sheet, XLSX.utils.aoa_to_sheet([["Employee Name", "Employee ID", "Total Working Days", "Present Days", "Leave Days", "Absent Days", "Check In", "Check Out", "Break (min)"],
    ["Ahmed Al-Harbi", "S1", 22, 22, 0, 0, "09:00", "17:00", 60], ["Asha Rao", "I1", 22, 22, 0, 0, "09:00", "17:00", 60]]), "Attendance");
  const rows = parseAttendanceWorkbook(sheet, { employees: team, records: [], uploadMonth: 8, uploadYear: 2026, weeklyOffFor: offFor, isHolidayFor: () => false,
    scope: { country: "", matches: () => true, label: "" } });
  const datesOf = (id) => rows.filter((r) => r.record.employeeId === id).map((r) => r.record.date);
  const sa = datesOf(7), india = datesOf(8);
  assert.equal(sa.length, 22, "Saudi September 2026 has 22 working days");
  assert.ok(["2026-09-06", "2026-09-13", "2026-09-20", "2026-09-27"].every((d) => sa.includes(d)), "Saudi Sundays are working days");
  assert.ok(!sa.includes("2026-09-04") && !sa.includes("2026-09-05"), "Saudi Friday and Saturday are off");
  assert.ok(india.includes("2026-09-04") && !india.includes("2026-09-06"), "India keeps Sat + Sun");
}

const employees = [{ employeeId: 1, employeeCode: "E1", name: "Asha Rao", employeeStatus: "Active", countryCode: "IN" }, { employeeId: 2, employeeCode: "E2", name: "Ben Lee", employeeStatus: "Inactive", countryCode: "IN" }];
const parse = (wb) => parseAttendanceWorkbook(wb, { employees, records: [], uploadMonth: 0, uploadYear: 2026, weeklyOffDays: [0, 6], isHolidayFor: () => false, scope: { country: "", matches: () => true, label: "" } });
const book = (aoa) => { const wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(aoa), "Attendance"); return wb; };
const old = ["Employee Name", "Employee ID", "Date (YYYY-MM-DD)", "Check In", "Check Out", "Status", "Break (min)"];
let parsed = parse(book([old, ["Asha Rao", "E1", "2026-01-05", "09:00", "19:00", "present", 60]]));
assert.equal(parsed[0].errors.length, 0, "a template from before the OT columns still works");
assert.ok(parsed[0].record.hours === "9" && !("overtimeMinutes" in parsed[0].record) && parsed[0].overtimeApproved === false, "no OT column: nothing about overtime is sent");
const withOt = [...old, "OT Hours", "OT Approved (Y/N)"];
const line = (date, ...rest) => ["Asha Rao", "E1", date, "09:00", "19:00", ...rest];
parsed = parse(book([withOt, line("2026-01-05", "present", 60, 0.5, "Y"), line("2026-01-06", "present", 60, "", "N"), line("2026-01-07", "present", 60, "abc", "maybe"),
  line("2026-01-08", "absent", 60, 1, ""), line("05/13/20x6", "present", 60, "", ""), ["Ben Lee", "E2", "2026-01-05", "", "", "leave", 60, "", ""], ["Asha Rao", "E1", "2026-01-09", "", "", "", "", "", ""]]));
assert.deepEqual([parsed[0].record.overtimeMinutes, parsed[0].overtimeApproved, parsed[1].record.overtimeMinutes, parsed[1].overtimeApproved], [30, true, undefined, false]);
assert.deepEqual(parsed[2].errors.map((e) => e.field), ["OT hours", "OT approved"]);
assert.ok(!("overtimeMinutes" in parsed[3].record) && parsed[3].notes.length === 1, "overtime on an absent day is ignored and said so");
assert.deepEqual(parsed[4].errors.map((e) => e.field), ["date"], "a bad date is one bad row, not a refused file");
assert.ok(/Inactive/.test(parsed[5].errors[0].reason) && parsed[5].notes.some((n) => /unpaid/.test(n)));
assert.ok(parsed[6].errors.length === 0 && parsed[6].notes[0].includes("read as present"), "an empty row is pointed out");
assert.deepEqual(problemRows(parsed)[0], { Sheet: "Attendance", Row: 4, Employee: "Asha Rao", Date: "2026-01-07", Field: "OT hours", Reason: '"abc" is not a number of hours. Use 1.5 or 1:30' });

// Every template the page builds is read back by the parser.
const people = [{ name: "Asha Rao", code: "E1", dept: "Ops" }];
for (const [mode, hasClockData, rows] of [["day", undefined, 1], ["month", true, 31], ["year", true, 365]]) {
  const t = buildAttendanceTemplate({ employees: people, mode, uploadMonth: 0, uploadYear: 2026, hasClockData, countrySuffix: "" });
  const back = parse(t.workbook);
  assert.equal(back.length, rows, mode);
  assert.ok(back.every((r) => r.errors.length === 0 && r.record.employeeId === 1), mode);
  assert.ok(Object.keys(XLSX.utils.sheet_to_json(t.workbook.Sheets[t.workbook.SheetNames[0]], { defval: "" })[0]).join().endsWith("OT Hours,OT Approved (Y/N)"), "the new columns come last");
}
const summary = buildAttendanceTemplate({ employees: people, mode: "month", uploadMonth: 0, uploadYear: 2026, hasClockData: false, countrySuffix: "_in" });
assert.equal(summary.fileName, "attendance_template_jan_2026_summary_in.xlsx");
XLSX.utils.sheet_add_aoa(summary.workbook.Sheets.Jan, [[20, "", "", "", 2, 8, 60]], { origin: "E5" });
parsed = parse(summary.workbook);
assert.deepEqual([parsed.filter((r) => r.record.status === "present").length, parsed.filter((r) => r.record.status === "absent").length], [20, 2], "summary template unchanged");

// Break 0 is no break; a leave code keeps its type; the summary's Paid and Unpaid Leave columns are read.
parsed = parse(book([old, ["Asha Rao", "E1", "2026-01-05", "09:00", "17:00", "present", 0], ["Asha Rao", "E1", "2026-01-06", "09:00", "18:00", "present", ""]]));
assert.deepEqual(parsed.map((r) => [r.record.breakMinutes, r.record.hours]), [[0, "8"], [60, "8"]]);
const dayNumbers = Array.from({ length: 31 }, (_, i) => String(i + 1));
parsed = parse(book([["Employee Name", "Employee ID", ...dayNumbers], ["Asha Rao", "E1", "P", "PL", "UL", "SL", "leave", "half day", "A", ...Array(24).fill("")]]));
assert.deepEqual(parsed.map((r) => r.record.leaveType), [null, "paid", "unpaid", "sick", null, null, null]);
assert.ok(parsed[4].notes[0].includes("unpaid") && !parsed[1].notes.length);
const leaveSheet = (...counts) => {
  const t = buildAttendanceTemplate({ employees: people, mode: "month", uploadMonth: 0, uploadYear: 2026, hasClockData: false, countrySuffix: "" });
  XLSX.utils.sheet_add_aoa(t.workbook.Sheets.Jan, [[10, ...counts, 1, 8, 0]], { origin: "E5" });
  const rows = parse(t.workbook);
  const n = (type) => rows.filter((r) => r.record.status === "leave" && r.record.leaveType === type).length;
  return [n("paid"), n("unpaid"), n(null), rows.some((r) => r.errors.length > 0)];
};
assert.deepEqual(leaveSheet(2, 1, ""), [2, 1, 0, false]);
assert.deepEqual(leaveSheet(2, 1, 3), [2, 1, 0, false], "Leave is the total, not extra days");
assert.deepEqual(leaveSheet("", "", 3), [0, 0, 3, false], "only Leave filled: as before");
assert.equal(leaveSheet(2, 2, 3)[3], true, "a total below its parts is an error, never a guess");

// ── Summary sheet (attendance phase 4): Half Days (unpaid), Overtime Hours (month), OT Approved, the Total Working Days check ──
const sumSheet = (cells, header) => {
  const t = buildAttendanceTemplate({ employees: people, mode: "month", uploadMonth: 0, uploadYear: 2026, hasClockData: false, countrySuffix: "" });
  // D Total Working Days | E Present | F Paid | G Unpaid | H Leave | I Absent | J Hours per Day | K Break | L Half Days | M OT month | N OT Approved
  XLSX.utils.sheet_add_aoa(t.workbook.Sheets.Jan, [cells], { origin: "D5" });
  if (header) XLSX.utils.sheet_add_aoa(t.workbook.Sheets.Jan, [[header]], { origin: "J4" });
  return { t, rows: parse(t.workbook) };
};
{
  const { t, rows } = sumSheet([21, 18, "", "", "", 2, 8, 60, 1, 12, "Y"]);
  assert.equal(t.workbook.SheetNames.at(-1), "Instructions", "every template ends with the how-to sheet, which is never read as attendance");
  const head = XLSX.utils.sheet_to_json(t.workbook.Sheets.Jan, { header: 1 })[3];
  assert.deepEqual(head.slice(9), ["Hours per Day", "Fixed Break (min)", "Half Days (unpaid)", "Overtime Hours (month)", "OT Approved (Y/N)"]);
  assert.ok(rows.every((r) => r.errors.length === 0) && rows.every((r) => !r.notes.length), "the counts add up to Total Working Days: no note");
  const half = rows.filter((r) => r.record.isHalfDay);
  assert.ok(half.length === 1 && half[0].record.status === "leave" && half[0].record.leaveType === "unpaid", "a half day is half a day of unpaid leave");
  const present = rows.filter((r) => r.record.status === "present");
  assert.equal(present.length, 18);
  const ot = present.filter((r) => r.record.overtimeMinutes);
  assert.deepEqual(ot.map((r) => [r.record.hours, r.record.overtimeMinutes, r.overtimeApproved]), [["14", 360, true], ["14", 360, true]], "12 h of monthly overtime on the last 2 present days, approved");
  assert.ok(present.slice(0, 16).every((r) => r.record.hours === "8" && !r.overtimeApproved));
}
{
  const { rows } = sumSheet([20, 18, "", "", "", 2, 8, 60, 1, "", ""]);
  assert.ok(rows[0].notes.some((n) => n.includes("Total Working Days is 20")) && rows.every((r) => r.errors.length === 0), "a count mismatch is a note, never a guess");
  assert.ok(sumSheet(["", 18, "", "", "", "", "", 60, "", 3, ""]).rows[0].errors.some((e) => e.reason.includes("needs Hours per Day")), "overtime needs hours per day");
  assert.ok(sumSheet(["", 18, "", "", "", "", 8, 60, "", "abc", ""]).rows[0].errors.some((e) => e.field === "OT hours"));
  assert.ok(sumSheet(["", 18, "", "", "", "", 8, 60, "", 2, "maybe"]).rows[0].errors.some((e) => e.field === "OT approved"));
  const older = sumSheet(["", 5, "", "", "", "", 7.5, 60, "", "", ""], "Total Hours").rows;
  assert.ok(older.every((r) => r.record.hours === "7.5"), "the older Total Hours heading still means hours per day");
  const small = sumSheet(["", 18, "", "", "", "", 8, 60, "", "8:15", ""]).rows.filter((r) => r.record.overtimeMinutes);
  assert.deepEqual(small.map((r) => r.record.overtimeMinutes), [248, 247], "8 h 15 is split evenly over 2 days, never a tiny leftover the minimum would drop");
}

// ── "Y" approves the minutes the server counted, only for saved rows and only where overtime is counted per day ──
const unit = (o) => ({ employeeId: 1, date: "2026-01-05", overtimeUnits: [{ unit: "day", key: "2026-01-05", minutes: 60, status: "pending", approvedMinutes: 0, ...o }] });
const saved = new Set(["1|2026-01-05"]);
assert.deepEqual(approvalsFromSheet([{ approved: true, preview: unit() }], saved).decisions, [{ employeeId: 1, unit: "day", key: "2026-01-05", action: "approve", overtimeMinutes: 60 }]);
assert.deepEqual(approvalsFromSheet([{ approved: false, preview: unit() }, { approved: true, preview: unit({ status: "not_required" }) }, { approved: true, preview: unit({ status: "approved", approvedMinutes: 60 }) }], saved), { decisions: [], weekly: 0 });
assert.equal(approvalsFromSheet([{ approved: true, preview: unit() }], new Set()).decisions.length, 0, "a day that was not written is not approved");
assert.deepEqual(approvalsFromSheet([{ approved: true, preview: unit({ unit: "week" }) }], saved), { decisions: [], weekly: 1 });
assert.equal(waitingMinutes([unit(), unit({ status: "approved", approvedMinutes: 45 }), unit({ status: "rejected" }), {}]), 75);

const up = read("../src/modules/payroll/Attendance/UploadSheet.jsx");
assert.ok(up.indexOf("await saveRecords(") < up.indexOf("await approveFromSheet(savedRows") && up.includes("<ProblemList"), "approvals only after the save; errors can be downloaded");
assert.ok(up.includes("r.errors.length === 0 && r.preview"), "only rows the server accepted are saved");
console.log("overtime validation passed");
