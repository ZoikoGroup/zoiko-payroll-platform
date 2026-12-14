// Pure helpers behind the Bulk Attendance employee multi-select.

// Active employees only: attendance can't be recorded for anyone else.
export function selectableEmployees(roster) {
  return (roster || []).filter((e) => !e.employeeStatus || e.employeeStatus === "Active");
}

export function filterEmployees(list, { query = "", department = "", country = "", employmentType = "" } = {}) {
  const q = String(query).trim().toLowerCase();
  return (list || []).filter((e) => {
    if (department && (e.department || "") !== department) return false;
    if (country && (e.countryCode || "") !== country) return false;
    if (employmentType && (e.employmentType || "") !== employmentType) return false;
    if (!q) return true;
    return String(e.name || "").toLowerCase().includes(q) || String(e.employeeCode || "").toLowerCase().includes(q);
  });
}

export function distinctValues(list, key) {
  return [...new Set((list || []).map((e) => e[key]).filter(Boolean))].sort();
}

// Selected ids that still exist in the active list (drops anyone who left).
export function pruneSelection(selectedIds, list) {
  const live = new Set((list || []).map((e) => Number(e.employeeId)));
  return [...selectedIds].filter((id) => live.has(Number(id))).map(Number);
}

export function selectAllFiltered(selectedIds, filtered) {
  const next = new Set((selectedIds || []).map(Number));
  filtered.forEach((e) => next.add(Number(e.employeeId)));
  return [...next];
}

export function toggleSelected(selectedIds, id) {
  const n = Number(id);
  const set = new Set((selectedIds || []).map(Number));
  if (set.has(n)) set.delete(n); else set.add(n);
  return [...set];
}

export const selectedLabel = (count) => `${count} selected`;

// Bulk targets: "all" = every active employee on screen (no list); "single" = the checked employees only.
export function resolveBulkTargetIds(mode, selectedIds, activeEmployees) {
  if (mode === "all") return (activeEmployees || []).map((e) => Number(e.employeeId));
  return pruneSelection(selectedIds || [], activeEmployees || []);
}
