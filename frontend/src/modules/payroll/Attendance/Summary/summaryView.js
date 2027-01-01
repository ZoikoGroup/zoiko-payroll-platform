// What the Summary tab shows, worked out from the server's attendance grid. Cards, list, grid, calendar and exports all read the same response.
import { parseYmd, ymd } from "../periodPresets.js";
import { formatMinutes } from "../overtimeView.js";
import { calculateDecimalHours, toLocalDateStr } from "../attendanceTime.js";

export const MAX_GRID_DAYS = 92; // the server's limit
export const GRID_PAGE_SIZE = 50;
export const MAX_CHOSEN = 500;
const EXPORT_PAGE_SIZE = 200;

// Day codes in the order the legend shows them. `tone` is the one place their colours are set.
export const CODES = [
  { code: "P", label: "Present", tone: "bg-success/15 text-success" },
  { code: "HD", label: "Half day", tone: "bg-success/5 text-success ring-1 ring-inset ring-success/50" },
  { code: "A", label: "Absent", tone: "bg-error/15 text-error" },
  // Bug 2 (2027-01-01): only a check-in or only a check-out. Not paid or deducted until the time is entered or Day overrides decides it.
  { code: "IN", label: "Incomplete (clock time missing)", tone: "bg-warning/20 text-warning ring-1 ring-inset ring-warning/60" },
  { code: "L", label: "Leave (not deducted)", tone: "bg-info/15 text-info" },
  { code: "UL", label: "Unpaid leave", tone: "bg-warning/15 text-warning" },
  { code: "H", label: "Holiday", tone: "bg-category-teal/10 text-category-teal" },
  { code: "WO", label: "Weekly off", tone: "bg-foreground-muted/10 text-foreground-muted" },
  // Bug 3 (2027-01-01): hours worked on a public holiday / weekly off. Never deducted; paid as set on the day: normal, OT full day or OT half day.
  { code: "HW", label: "Worked on a holiday", tone: "bg-category-teal/20 text-category-teal ring-1 ring-inset ring-category-teal/60" },
  { code: "WW", label: "Worked on a weekly off", tone: "bg-foreground-muted/15 text-foreground ring-1 ring-inset ring-border-strong" },
  { code: "NR", label: "Not recorded", tone: "text-foreground-muted ring-1 ring-inset ring-border-strong" },
];
const BY_CODE = new Map(CODES.map((c) => [c.code, c]));
// Full column names for the totals (grid, Excel / CSV export); the day cells keep the short codes.
export const FULL_NAMES = { P: "Present", HD: "Half day", A: "Absent", IN: "Incomplete", L: "Leave", UL: "Unpaid leave", H: "Holiday", WO: "Weekly off",
  HW: "Holiday work", WW: "Weekly-off work", NR: "Not recorded" };
// How work on a public holiday / weekly off is paid (Bug 3): set in manual entry, clock in/out and here in Summary.
export const OFF_DAY_PAY = [["normal", "Normal working day"], ["ot_full", "OT – Full day"], ["ot_half", "OT – Half day"]];
export const OFF_DAY_PAY_TEXT = { normal: "Normal working day (nothing extra)", ot_full: "OT – Full day (+1 day's salary)", ot_half: "OT – Half day (+½ day's salary)" };
export const OFF_DAY_PAY_MARK = { ot_full: "OT 1", ot_half: "OT ½" };
export const offDayPayOf = (cell) => (cell?.offDayWork ? cell.record?.offDayPay || "normal" : null);
export const toneOf = (code) => BY_CODE.get(code)?.tone || "text-foreground-muted";

// Status filters the server accepts: one code, a card's group of codes, or overtime.
export const FILTER_LABELS = { PRESENT: "present", LEAVE: "leave", OFFDAY: "holiday / off-day work", OT: "overtime", ...Object.fromEntries(CODES.map((c) => [c.code, c.label.toLowerCase()])) };
const GROUPS = { PRESENT: ["P", "HD"], LEAVE: ["L", "UL"], OFFDAY: ["HW", "WW"] };

export const codeOf = (cell) => cell?.code || (cell?.notRecorded ? "NR" : "");
export const matchesFilter = (cell, filter) => !filter || (filter === "OT" ? cell.overtimeMinutes > 0 : (GROUPS[filter] || [filter]).includes(codeOf(cell)));

export const presentDays = (t) => t.P + t.HD;
export const leaveDays = (t) => t.L + t.UL;
export const offDayWorkDays = (t) => (t.HW || 0) + (t.WW || 0);
// Hours on working days only: the part worked on holidays / weekly offs is shown on its own.
export const workingDayMinutes = (t) => (t.workedMinutes || 0) - (t.offDayMinutes || 0);
export const recordedDays = (t) => presentDays(t) + t.A + (t.IN || 0) + leaveDays(t);
export const attendancePercent = (t) => (recordedDays(t) ? Math.round((presentDays(t) / recordedDays(t)) * 100) : null);

// Same sums as the server's row totals, for part of a row (one week or month).
export function sumCells(cells) {
  const t = { ...Object.fromEntries(CODES.map((c) => [c.code, 0])), workedMinutes: 0, overtimeMinutes: 0, offDayMinutes: 0 };
  cells.forEach((c) => {
    const code = codeOf(c);
    if (code) t[code] += 1;
    t.workedMinutes += c.workedMinutes || 0;
    if (c.offDayWork) t.offDayMinutes += c.workedMinutes || 0;
    t.overtimeMinutes += c.overtimeMinutes || 0;
  });
  return t;
}

export const shortCounts = (t) => [[presentDays(t), "P"], [t.A, "A"], [leaveDays(t), "L"]].filter(([n]) => n).map(([n, c]) => `${n}${c}`).join(" ") || "–";

const weekdayIndex = (iso) => (parseYmd(iso).getDay() + 6) % 7; // Monday first
const fmt = (iso, options) => parseYmd(iso).toLocaleDateString("en-GB", options);
export const dayName = (iso) => fmt(iso, { weekday: "short" });
export const shortDate = (iso) => fmt(iso, { day: "numeric", month: "short" });
export const longDate = (iso) => fmt(iso, { weekday: "long", day: "numeric", month: "long", year: "numeric" });

// [{ key, label, indexes }]: the period's days grouped by week (Monday first) or calendar month.
function groupDays(days, keyOf, labelOf) {
  const groups = [];
  days.forEach((d, i) => {
    const key = keyOf(d.date);
    if (groups.at(-1)?.key !== key) groups.push({ key, label: labelOf(key, d.date), indexes: [] });
    groups.at(-1).indexes.push(i);
  });
  return groups;
}
const mondayOf = (iso) => { const d = parseYmd(iso); d.setDate(d.getDate() - weekdayIndex(iso)); return ymd(d); };
export const weeksOf = (days) => groupDays(days, mondayOf, (key) => `Week of ${shortDate(key)}`);
export const monthsOf = (days) => groupDays(days, (iso) => iso.slice(0, 7), (_, iso) => fmt(iso, { month: "long", year: "numeric" }));
export const leadingBlanks = (iso) => weekdayIndex(iso);

// Holidays of the employee's own country, or with no country.
export const holidayNames = (day, country) => (day.holidays || []).filter((h) => !h.country || !country || h.country === country).map((h) => h.name).join(", ");

export function cellTitle(item, day, cell) {
  const code = codeOf(cell);
  const parts = [`${item.name}, ${longDate(day.date)}`, day.future ? "not reached yet" : BY_CODE.get(code)?.label || "not employed on this day"];
  if (cell.missingClock) parts.push(MISSING_CLOCK_TEXT[cell.missingClock]);
  if (cell.workedMinutes) parts.push(`${formatMinutes(cell.workedMinutes)} worked`);
  if (cell.overtimeMinutes) parts.push(`${formatMinutes(cell.overtimeMinutes)} overtime`);
  if (code === "H" || cell.onHoliday) parts.push(holidayNames(day, item.country));
  if (cell.offDayWork) parts.push(OFF_DAY_PAY_TEXT[offDayPayOf(cell)]);
  return parts.filter(Boolean).join(", ");
}

export const MISSING_CLOCK_TEXT = { check_out: "Check-out missing", check_in: "Check-in missing" };

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

// chosen: employees picked in the selector (0 = all); active: active employees in the chosen country.
export function kpiCards({ totals: t, total, chosen, active, periodDays, start, end }) {
  const pct = attendancePercent(t);
  return [
    { id: "period", label: "Period", value: plural(periodDays, "day"), note: `${shortDate(start)} to ${shortDate(end)}` },
    { id: "employees", label: "Employees", value: total, note: chosen ? `Selected employees: ${chosen} of ${active}` : `Total active employees: ${active}` },
    { id: "present", label: "Present", value: presentDays(t), filter: "PRESENT", tone: "text-success", note: pct === null ? "No days recorded" : `${pct}% of recorded days` },
    { id: "absent", label: "Absent", value: t.A, filter: "A", tone: "text-error", note: "days" },
    ...(t.IN ? [{ id: "incomplete", label: "Incomplete", value: t.IN, filter: "IN", tone: "text-warning", note: "clock time missing: see Day overrides" }] : []),
    { id: "leave", label: "Leave", value: leaveDays(t), filter: "LEAVE", tone: "text-info", note: t.UL ? `${t.UL} unpaid` : "days" },
    { id: "hours", label: "Hours worked", value: formatMinutes(workingDayMinutes(t)), note: `on working days, of ${formatMinutes(t.expectedMinutes || 0)} expected` },
    ...(offDayWorkDays(t) ? [{ id: "offday", label: "Holiday / off-day work", value: formatMinutes(t.offDayMinutes || 0), filter: "OFFDAY", tone: "text-category-teal",
      note: `${plural(offDayWorkDays(t), "day")}: open a day to pay it as OT (full or half day)` }] : []),
    { id: "overtime", label: "Overtime", value: formatMinutes(t.overtimeMinutes), filter: "OT", tone: "text-foreground", note: "extra pay, own line" },
  ];
}

// The compact "Attendance Summary" list; also the first sheet of the Excel export.
export const summaryList = (t) => [
  ["Working days", t.workingDays || 0],
  ["Present", presentDays(t)],
  ["of which half day", t.HD],
  ["Absent", t.A],
  ["Incomplete (clock time missing)", t.IN || 0],
  ["Leave (not deducted)", t.L],
  ["Unpaid leave", t.UL],
  ["Holidays", t.H],
  ["Weekly offs", t.WO],
  ["Worked on a holiday", t.HW || 0],
  ["Worked on a weekly off", t.WW || 0],
  ["Not recorded", t.NR],
  ["Hours worked (working days)", formatMinutes(workingDayMinutes(t))],
  ["Holiday / off-day work hours", formatMinutes(t.offDayMinutes || 0)],
  ["Expected hours", formatMinutes(t.expectedMinutes || 0)],
  ["Overtime hours", formatMinutes(t.overtimeMinutes)],
];

// ── Exports ──

// Every matching employee: the same request as the screen, page after page. Totals come from the server, so they match the cards.
export async function fetchWholeGrid(getGrid, params) {
  const first = await getGrid({ ...params, page: 1, pageSize: EXPORT_PAGE_SIZE });
  const items = [...first.items];
  for (let page = 2, more = first.hasMore; more; page += 1) {
    const next = await getGrid({ ...params, page, pageSize: EXPORT_PAGE_SIZE });
    items.push(...next.items);
    more = next.hasMore && next.items.length > 0;
  }
  return { ...first, items };
}

const hours = (minutes) => Math.round((minutes / 60) * 100) / 100;
const COUNT_HEADERS = [...CODES.map((c) => FULL_NAMES[c.code]), "Hours worked", "Overtime hours"];
const countsRow = (t) => [...CODES.map((c) => t[c.code]), hours(t.workedMinutes), hours(t.overtimeMinutes)];

// Rows for Excel and CSV: employees x dates, then the per-day totals.
export function gridExportRows(grid) {
  const lead = ["Employee Code", "Employee Name", "Department", "Country"];
  const dayTotals = (label, count) => ["", label, "", "", ...grid.days.map((d) => count(d.totals))];
  return [
    [...lead, ...grid.days.map((d) => d.date), ...COUNT_HEADERS],
    ...grid.items.map((e) => [e.employeeCode || "", e.name || "", e.department || "", e.country || "",
      ...e.cells.map((c) => codeOf(c) + (c.overtimeMinutes ? "+" : "")), ...countsRow(e.totals)]),
    [...dayTotals("Present that day / totals", presentDays), ...countsRow(grid.totals)],
    dayTotals("Absent that day", (t) => t.A),
    dayTotals("On leave that day", leaveDays),
  ];
}

// A name that starts with = + - or @ would run as a formula when the CSV is opened in Excel.
export function csvText(rows) {
  const cell = (v) => {
    const s = typeof v === "string" && /^[=+\-@\t\r]/.test(v) ? `'${v}` : String(v ?? "");
    return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
  };
  return "﻿" + rows.map((r) => r.map(cell).join(",")).join("\r\n");
}

// ── Editing one day ──

const toMinutes = (time) => { const [h, m] = String(time || "").split(":").map(Number); return Number.isFinite(h) && Number.isFinite(m) ? h * 60 + m : null; };
const USUAL_BREAK = 60;
const LONGEST_BREAK = 240;

// The break is not stored: it is what is left between the clock times and the saved hours.
export function savedBreak(record) {
  const from = toMinutes(record?.checkIn);
  const to = toMinutes(record?.checkOut);
  const worked = Number(record?.hours);
  if (from === null || to === null || !(worked > 0)) return USUAL_BREAK;
  const left = (to >= from ? to - from : to - from + 1440) - Math.round(worked * 60);
  return left >= 0 && left <= LONGEST_BREAK ? left : USUAL_BREAK;
}

export function editForm(cell) {
  const r = cell.record;
  return {
    status: r?.status || "present", leaveType: cell.leaveType || "paid", checkIn: r?.checkIn || "", checkOut: r?.checkOut || "",
    breakMinutes: savedBreak(r), hours: r?.hours ?? "", isHalfDay: Boolean(cell.halfDay), notes: r?.notes || "",
    offDayPay: offDayPayOf(cell) || "normal",
  };
}

// Saved hours stay as they are until a time or the break is changed.
export function changeForm(form, field, value) {
  const next = { ...form, [field]: value };
  const timesChanged = ["checkIn", "checkOut", "breakMinutes"].includes(field) || (field === "status" && !(Number(form.hours) > 0));
  if (timesChanged && next.checkIn && next.checkOut) {
    next.hours = String(calculateDecimalHours(next.checkIn, next.checkOut, next.breakMinutes));
  }
  return next;
}

export function formProblem(form, cell) {
  if (form.status !== "present") return "";
  if (Boolean(form.checkIn) !== Boolean(form.checkOut)) return "Enter both clock times, or leave both blank.";
  const value = String(form.hours ?? "").trim();
  if (!value && cell.record?.status === "present" && !Number(cell.record.hours)) return ""; // was saved without hours before
  const n = Number(value);
  return !value || !(n > 0 && n <= 24) ? "Enter clock times or hours above 0, up to 24." : "";
}

// The save carries everything the day already had, so editing one thing never clears another. An overtime change made earlier stays: it is not sent.
export function editedRecord(item, date, cell, form) {
  const present = form.status === "present";
  return {
    employeeId: item.employeeId,
    name: item.name,
    date,
    status: form.status,
    leaveType: form.status === "leave" ? form.leaveType : null,
    isHalfDay: present && form.isHalfDay,
    checkIn: present ? form.checkIn || null : null,
    checkOut: present ? form.checkOut || null : null,
    breakMinutes: Number(form.breakMinutes) || 0,
    hours: present ? String(form.hours ?? "") : "0",
    rewards: Number(cell.record?.rewards) || 0,
    bonus: Number(cell.record?.bonus) || 0,
    otherCompensation: Number(cell.record?.otherCompensation) || 0,
    notes: form.notes,
    // Bug 3: only sent for work on a public holiday / weekly off; the server saves any other day as normal.
    ...(cell.offDayWork ? { offDayPay: present ? form.offDayPay || "normal" : "normal" } : {}),
  };
}

// Why this day can't be edited here ("" = it can).
export function editBlocked(day, cell, manualOn, today = toLocalDateStr(new Date())) {
  if (day.future || day.date > today) return "Attendance can't be recorded for a future date.";
  if (!manualOn) return "Manual attendance is switched off in Payroll Policy → Integrations.";
  if (!codeOf(cell)) return "This employee was not employed on this day.";
  return "";
}
