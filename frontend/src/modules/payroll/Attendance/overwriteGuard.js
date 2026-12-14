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
