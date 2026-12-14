// Recorded attendance for the selected period (item 6): who already has records, shown ABOVE the entry form; employees with records sort first.
export const recordedIdSet = (summaryRows) =>
  new Set((summaryRows || []).filter((r) => Number(r.totalDays) > 0).map((r) => Number(r.employeeId)));

// Stable: employees with records for the period first, the rest keep their order.
export function sortRecordedFirst(list, recordedIds) {
  const items = Array.isArray(list) ? list : [];
  const has = (e) => (recordedIds && recordedIds.has(Number(e.employeeId)) ? 0 : 1);
  return items.map((e, i) => [e, i]).sort((a, b) => has(a[0]) - has(b[0]) || a[1] - b[1]).map(([e]) => e);
}

export const recordedRows = (summaryRows) => (summaryRows || []).filter((r) => Number(r.totalDays) > 0);

export const savedEmployeeIds = (records) => [...new Set((records || []).map((r) => Number(r.employeeId)).filter(Boolean))];
