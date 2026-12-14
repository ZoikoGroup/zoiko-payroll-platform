// Attendance period selection (item 7): pure helpers, no React. A period is { start, end } as "YYYY-MM-DD"; the Records tab stores it as
// (filterStartDate, timeRange = days) so every existing loader keeps working unchanged.
const pad = (n) => String(n).padStart(2, "0");
export const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const parseYmd = (s) => new Date(`${s}T00:00:00`);
export const daysBetween = (a, b) => Math.round((parseYmd(b) - parseYmd(a)) / 86400000) + 1;
export const addDays = (s, n) => { const d = parseYmd(s); d.setDate(d.getDate() + n); return ymd(d); };

export const PERIOD_CHIPS = [
  { id: "this_pay_period", label: "This pay period" },
  { id: "last_pay_period", label: "Last pay period" },
  { id: "this_month", label: "This month" },
  { id: "last_month", label: "Last month" },
  { id: "this_week", label: "This week" },
  { id: "custom", label: "Custom" },
];

// payPeriods: optional [{start,end}] taken from payroll runs (newest first); without them a pay period is the calendar month.
export function presetRange(id, today = new Date(), payPeriods = []) {
  const y = today.getFullYear(), m = today.getMonth();
  const month = (offset) => ({ start: ymd(new Date(y, m + offset, 1)), end: ymd(new Date(y, m + offset + 1, 0)) });
  const t = ymd(today);
  if (id === "this_month") return month(0);
  if (id === "last_month") return month(-1);
  if (id === "this_week") {
    const dow = (today.getDay() + 6) % 7; // Monday first
    const start = addDays(t, -dow);
    return { start, end: addDays(start, 6) };
  }
  if (id === "this_pay_period" || id === "last_pay_period") {
    const runs = (payPeriods || []).filter((p) => p?.start && p?.end).sort((a, b) => (a.start < b.start ? 1 : -1));
    if (runs.length) {
      const idx = runs.findIndex((p) => p.start <= t && t <= p.end);
      const cur = idx >= 0 ? idx : 0;
      const pick = id === "this_pay_period" ? runs[cur] : runs[cur + 1];
      if (pick) return { start: pick.start, end: pick.end };
    }
    return month(id === "this_pay_period" ? 0 : -1);
  }
  return null;
}

// Which chip (if any) a range matches, so the highlighted chip always reflects the real range.
export function chipForRange(range, today = new Date(), payPeriods = [], maxDate = null) {
  if (!range) return "custom";
  for (const c of PERIOD_CHIPS) {
    if (c.id === "custom") continue;
    let r = presetRange(c.id, today, payPeriods);
    if (r && maxDate && r.end > maxDate) r = { start: r.start > maxDate ? maxDate : r.start, end: maxDate };
    if (r && r.start === range.start && r.end === range.end) return c.id;
  }
  return "custom";
}

// Month grid for the calendar: weeks (Monday first) of {date, inMonth} cells.
export function monthGrid(year, month) {
  const first = new Date(year, month, 1);
  const lead = (first.getDay() + 6) % 7;
  const total = Math.ceil((lead + new Date(year, month + 1, 0).getDate()) / 7) * 7;
  const cells = [];
  for (let i = 0; i < total; i++) {
    const d = new Date(year, month, 1 - lead + i);
    cells.push({ date: ymd(d), inMonth: d.getMonth() === month });
  }
  const weeks = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

// Range selection by two clicks: first click starts, second completes (earlier/later order is normalised); a click after a complete range restarts.
export function nextSelection(sel, clicked) {
  if (!sel || sel.end) return { start: clicked, end: null };
  return clicked < sel.start ? { start: clicked, end: sel.start } : { start: sel.start, end: clicked };
}

// Coverage heatmap: per day, how many of `totalEmployees` have a record. level 0 (none) .. 4 (everyone).
export function coverageByDay(rows, totalEmployees) {
  const per = new Map();
  for (const r of rows || []) {
    const d = String(r.date || "").slice(0, 10);
    if (!d) continue;
    if (!per.has(d)) per.set(d, new Set());
    per.get(d).add(String(r.employeeId));
  }
  const out = {};
  for (const [d, set] of per) {
    const ratio = totalEmployees > 0 ? Math.min(1, set.size / totalEmployees) : 0;
    out[d] = { count: set.size, level: ratio === 0 ? 0 : ratio < 0.34 ? 1 : ratio < 0.67 ? 2 : ratio < 1 ? 3 : 4 };
  }
  return out;
}

// Records grid: employees x days with one status per cell.
export function buildGrid(rows) {
  const byEmp = new Map();
  for (const r of rows || []) {
    const id = String(r.employeeId);
    if (!byEmp.has(id)) byEmp.set(id, { id, name: r.employeeName || r.name || id, cells: {} });
    byEmp.get(id).cells[String(r.date).slice(0, 10)] = { status: String(r.status || "").toLowerCase(), hours: r.hours, leaveType: r.leaveType || null };
  }
  return [...byEmp.values()].sort((a, b) => String(a.name).localeCompare(String(b.name)));
}
export const CELL_CLASS = {
  present: "bg-success/15 text-success", absent: "bg-error/15 text-error", leave: "bg-warning/20 text-warning", "": "bg-surface-muted text-foreground-muted",
};
export const CELL_LETTER = { present: "P", absent: "A", leave: "L" };

// Last period per user, remembered in localStorage; every access is try/catch (private mode / quota / disabled storage never breaks the page).
const storageKey = (userKey) => `zoiko_attendance_period_${userKey || "anon"}`;
export function loadSavedPeriod(userKey, storage = (typeof window !== "undefined" ? window.localStorage : null)) {
  try {
    const v = JSON.parse(storage?.getItem(storageKey(userKey)) || "null");
    if (v && /^\d{4}-\d{2}-\d{2}$/.test(v.start) && /^\d{4}-\d{2}-\d{2}$/.test(v.end) && v.start <= v.end) return { start: v.start, end: v.end };
  } catch { /* ignore */ }
  return null;
}
export function savePeriod(userKey, range, storage = (typeof window !== "undefined" ? window.localStorage : null)) {
  try { storage?.setItem(storageKey(userKey), JSON.stringify({ start: range.start, end: range.end })); } catch { /* ignore */ }
}

// One grid-cell edit as an attendance record for the normal save path (conflict check + overwrite dialog + audit happen there).
export function cellEditRecord(employee, date, status, existing, standardDayMinutes = 480) {
  const hours = status === "present" ? String(existing?.hours && Number(existing.hours) > 0 ? existing.hours : Math.round((standardDayMinutes / 60) * 100) / 100) : "0";
  return {
    employeeId: employee.id, name: employee.name, date, status, hours,
    leaveType: status === "leave" ? (existing?.leaveType || null) : null,
    isHalfDay: false, breakMinutes: 0, rewards: 0, bonus: 0, otherCompensation: 0,
  };
}
