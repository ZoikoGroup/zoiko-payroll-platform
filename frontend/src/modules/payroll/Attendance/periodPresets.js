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
