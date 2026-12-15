// Pure helpers for the overtime review list.
export const formatMinutes = (m) => {
  const h = Math.floor(m / 60);
  const r = m % 60;
  if (r && !h) return `${r} min`;
  return r ? `${h} h ${r} min` : `${h} h`;
};

export const unitLabel = (item) => (item.unit === "week" ? `Week of ${item.key}` : item.key);

// Bulk action targets: pending rows only (already-decided rows are left alone).
export const pendingDecisions = (items, selectedKeys, action) =>
  items
    .filter((i) => selectedKeys.has(rowKey(i)) && i.status === "pending")
    .map((i) => ({ employeeId: i.employeeId, unit: i.unit, key: i.key, action, overtimeMinutes: i.overtimeMinutes }));

export const rowKey = (i) => `${i.employeeId}|${i.unit}|${i.key}`;

export const statusTone = (s) => (s === "approved" ? "text-success" : s === "rejected" ? "text-error" : "text-warning");
