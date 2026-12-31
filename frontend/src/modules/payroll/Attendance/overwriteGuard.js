// Pure helpers for the "attendance already exists" prompt. Kept free of React
// so the wording and decision rules can be checked by a plain node script.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function monthLabel(isoDate) {
  const [y, m] = String(isoDate || "").split("-");
  const idx = Number(m) - 1;
  return MONTHS[idx] ? `${MONTHS[idx]} ${y}` : String(isoDate || "");
}

// "Jan 2026" for one month, "Jan 2026 – Mar 2026" across months.
export function rangeLabel(startDate, endDate) {
  const a = monthLabel(startDate);
  const b = monthLabel(endDate);
  return a === b ? a : `${a} – ${b}`;
}

export function conflictHeadline(summary, startDate, endDate) {
  const n = summary?.totalEmployeesWithRecords || 0;
  const days = summary?.totalExistingDays || 0;
  return `Attendance already exists for ${n} employee${n === 1 ? "" : "s"} in ${rangeLabel(startDate, endDate)} (${days} day${days === 1 ? "" : "s"}).`;
}

// What the dialog should do with a server conflict summary:
//   "none"  - nothing to overwrite and nothing blocking: save straight away
//   "block" - an approved run holds some of these days: no way forward here
//   "ask"   - existing days: let the user pick overwrite / fill empty / cancel
export function conflictDecision(summary) {
  if (!summary) return "ask";
  if (summary.blocked) return "block";
  if (!summary.hasConflicts) return "none";
  return "ask";
}

// Banner text after a save that touched days inside Draft/Review runs.
export function recalcBanner(runs) {
  const list = Array.isArray(runs) ? runs : [];
  if (!list.length) return "";
  const labels = [...new Set(list.map((r) => monthLabel(r.periodStart)))];
  return `Recalculate the ${labels.join(", ")} run — attendance changed after it was prepared.`;
}

// ── Approved / paid runs: skip only the locked employees and save the rest (2026-12-31) ──
// A day inside an Approved / Authorized / Paid / Closed run is never changed. When only some employees of a save are locked, the
// dialog offers to leave their days out and save everyone else (the server's skip_locked).
export function lockedSkipOptions(summary) {
  const rows = summary?.employees || [];
  const locked = rows.filter((e) => (e.lockedDays || 0) > 0);
  const checked = summary?.employeesChecked || 0;
  const others = Math.max(0, checked - locked.length);
  return {
    canSkip: !!summary?.blocked && locked.length > 0 && others > 0,
    lockedEmployees: locked.length,
    lockedDays: locked.reduce((n, e) => n + (e.lockedDays || 0), 0),
    otherEmployees: others,
    // Other (unlocked) employees that already have days: the admin still chooses overwrite or fill empty for them.
    othersHaveExisting: rows.some((e) => !(e.lockedDays > 0) && (e.existingDays || 0) > 0),
  };
}

// The dialog's answer -> the save options. "skip_locked:overwrite" / "skip_locked:fill_empty" skip the locked days.
export function parseOverwriteChoice(choice) {
  const [first, second] = String(choice || "").split(":");
  if (first === "skip_locked") return { mode: second === "fill_empty" ? "fill_empty" : "overwrite", skipLocked: true };
  return { mode: first === "fill_empty" ? "fill_empty" : "overwrite", skipLocked: false };
}

// After a skip_locked save: what was left out, one sentence per employee ("" when nothing was).
export function lockedSkippedNotice(result) {
  const rows = result?.lockedSkipped || [];
  if (!rows.length) return "";
  const days = rows.reduce((n, r) => n + (r.days || 0), 0);
  const head = `${days} day${days === 1 ? "" : "s"} for ${rows.length} employee${rows.length === 1 ? "" : "s"} in an approved payroll run were not saved.`;
  return [head, ...rows.map((r) => r.message)].join(" ");
}

// Preview problems: the locked days of one employee and one run become ONE line ("2026-09-15 – 2026-09-30 (22 days)") instead of a line per day.
const LOCKED_REASON = "reopen or correct the run first";
export function groupLockedProblems(problems) {
  const out = [];
  const groups = new Map();
  for (const p of problems || []) {
    if (!String(p.Reason || "").includes(LOCKED_REASON)) { out.push(p); continue; }
    const key = `${p.Employee}\u0000${p.Reason}`;
    if (!groups.has(key)) { groups.set(key, { ...p, dates: [] }); out.push(groups.get(key)); }
    groups.get(key).dates.push(p.Date);
  }
  return out.map((p) => {
    if (!p.dates) return p;
    const dates = [...p.dates].filter(Boolean).sort();
    const { dates: _omit, ...rest } = p;
    const span = dates.length > 1 ? `${dates[0]} – ${dates[dates.length - 1]}` : dates[0] || "";
    return { ...rest, Date: `${span} (${dates.length} day${dates.length === 1 ? "" : "s"})` };
  });
}

export const isLockedProblem = (p) => String(p?.Reason || "").includes(LOCKED_REASON);
