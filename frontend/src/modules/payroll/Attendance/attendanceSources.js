// Policy -> Integrations -> Attendance switches that gate entry points (the API enforces the same rules). Zoiko Time and Biometric are not live,
// so they never count as an enabled source. A missing integration row means the shipped default (ON).
export const SOURCE_KEYS = { manual: "manual_attendance", csvImport: "csv_import" };

export function attendanceSourceFlags(integrations) {
  const list = Array.isArray(integrations) ? integrations : [];
  const on = (key) => {
    const row = list.find((i) => i && i.category === "attendance" && i.providerKey === key);
    return row ? Boolean(row.enabled) : true;
  };
  return { manual: on(SOURCE_KEYS.manual), csvImport: on(SOURCE_KEYS.csvImport) };
}

export const noAttendanceSource = (flags) => !flags.manual && !flags.csvImport;

// Bulk Attendance holds both the generator (Manual) and Upload Sheet (CSV Import), so it stays while either is on.
export function visibleAttendanceTabs(tabs, flags) {
  return tabs.filter((t) => t.id !== "bulk" || flags.manual || flags.csvImport);
}

export const NO_SOURCE_BANNER = "No attendance source is enabled — turn one on in Payroll Policy → Integrations.";
export const MANUAL_OFF_NOTE = "Manual attendance is disabled in Payroll Policy → Integrations.";
export const CSV_OFF_NOTE = "Upload Sheet is switched off. Turn on CSV Import in Payroll Policy → Integrations to use it.";
