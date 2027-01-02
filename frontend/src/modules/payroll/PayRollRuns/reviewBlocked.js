// Wording for blocked employees and a failed preview request on the run review screen (QA BUG 8 / 10).
// Plain JS (no JSX, no API imports) so scripts/run-review-blocked-validation.mjs can run it under Node.

const REASON_PREVIEW_LENGTH = 110;

// The SHORT reason for a blocked employee, from the engine's code and message (the full text stays in the readiness panel and the
// activity log). Known causes get a fixed short line; anything else is truncated. Never invents a cause: an unknown code keeps its text.
const SHORT_BY_CODE = {
  PAS_NOT_RESOLVED: "No PAS rate for the pay date",
  PAS_NEUTRAL_GRID_MISSING: "Neutral PAS grid missing (Zoiko compliance)",
  ESTABLISHMENT_INCOMPLETE: "Company setup incomplete (establishment details)",
};

export function shortReasonFor(code, message) {
  const text = String(message || "");
  if (code === "EMPLOYEE_FACTS_MISSING") {
    const m = /never assumed:\s*(.+?)\.?$/.exec(text);
    if (m) {
      const fields = m[1].split(", ").map((p) => p.trim().split(/[ (]/)[0].replace(/_/g, " ")).filter(Boolean);
      return `Missing: ${fields.join(", ")}`;
    }
    return "Employee facts missing";
  }
  if (SHORT_BY_CODE[code]) return SHORT_BY_CODE[code];
  // Italy employer setup (2026-12-07): the engine's sentences run past the preview length and were cut mid-word.
  const itScope = /no INPS contribution-rate rows configured for (CSC_\S+)/.exec(text);
  if (itScope) return `No INPS rates for ${itScope[1]} (Italy Employer Profile / Italy pack)`;
  if (text.includes("the INPS rate depends on the employer's CSC code")) return "Italy Employer Profile: CSC code not set";
  if (text.includes("income-support fund position")) return "Italy Employer Profile: income-support fund not set";
  if (text.includes("FIS applies but the employer size band")) return "Italy Employer Profile: FIS size band not set";
  const line = text || String(code || "");
  return line.length > REASON_PREVIEW_LENGTH ? `${line.slice(0, REASON_PREVIEW_LENGTH).trimEnd()}…` : line;
}

// "19 employees blocked: No PAS rate for the pay date". `summary` is the backend's blockedSummary ([{code, count, message}], most
// frequent first); falls back to a plain count when it is absent. Reasons are the SHORT lines above.
export function blockedBannerText(summary, blockedCount) {
  const groups = Array.isArray(summary) ? summary.filter((g) => g && g.count > 0) : [];
  const total = groups.length ? groups.reduce((s, g) => s + g.count, 0) : blockedCount;
  const noun = total === 1 ? "employee" : "employees";
  if (!groups.length) return `${total} ${noun} blocked and excluded from the totals.`;
  const line = (g) => shortReasonFor(g.code, g.message);
  const reasons = groups.length === 1 ? line(groups[0]) : groups.map((g) => `${line(g)} (${g.count})`).join("; ");
  return `${total} ${noun} blocked: ${reasons}. The readiness panel lists what to fix.`;
}

// The reason shown on a blocked row and in its tooltip: the short line only (full text lives in the readiness panel).
export function shortBlockedReason(row) {
  return shortReasonFor(row?.blockedReasonCode, row?.blockedReasonMessage);
}

// What to tell the user when POST /runs/preview itself fails. A bare HTTP 500 ("Something went wrong on the server")
// is the only generic case - everything else shows the server's own error code and message. The request id is added
// when the proxy sent one.
export function describePreviewFailure(err) {
  const code = err?.errorCode || null;
  const message = err?.message || "";
  const requestId = err?.requestId || null;
  const unexpected = code === "INTERNAL_SERVER_ERROR" || err?.status === 500 || /something went wrong on the server/i.test(message);
  const suffix = requestId ? ` Request ID: ${requestId}.` : "";
  if (unexpected) {
    const detail = `Something went wrong on the server (HTTP ${err?.status || 500}).${suffix}`;
    return { code, status: err?.status || 500, requestId, unexpected: true, detail, text: `Payroll calculation failed unexpectedly: ${detail}` };
  }
  if (!message) {
    const detail = `The request failed${err?.status ? ` (HTTP ${err.status})` : ""}.${suffix}`;
    return { code, status: err?.status || null, requestId, unexpected: false, detail, text: `Failed to calculate payroll preview. ${detail}` };
  }
  const detail = `${code ? `[${code}] ` : ""}${message}${suffix}`;
  return { code, status: err?.status || null, requestId, unexpected: false, detail, text: `Payroll calculation could not run: ${detail}` };
}

// Bug 16 (2026-12-16): an employee the attendance check lists as missing days is NOT "Ready" with full pay.
// Payroll is deduct-on-absence (a day with no row is paid as present), so the preview figures assume every
// missing day was worked. Until the admin override is given, such a row shows "Attendance missing", the
// recorded/expected days and no figures, and its pay is taken out of the totals. With a valid override the
// figures (what will be paid) are shown again. `missingById`: {employeeId: readiness.missing row}.
export function withAttendanceGate(rows, missingById, overrideActive, selectedIds) {
  const missing = missingById || {};
  const selected = new Set((selectedIds || []).map(String));
  return rows.map((row) => {
    const gap = missing[row.id] ?? missing[String(row.id)];
    if (!gap) return row;
    if (overrideActive && selected.has(String(row.id))) return { ...row, attendanceOverridden: true };
    return {
      ...row,
      attendanceMissing: {
        recordedDays: gap.recordedDays, expectedDays: gap.expectedDays,
        // what the server counted in its totals (blocked / not calculated rows are not in them)
        counted: !(row.blocked || row.notCalculated),
        gross: Number(row.monthlyGross) || 0, tax: Number(row.monthlyTax) || 0,
        contributions: Number(row.monthlyContributions) || 0, net: Number(row.monthlyNet) || 0,
      },
      monthlyGross: null, monthlyTax: null, monthlyContributions: null, monthlyNet: null,
      federalIncomeTax: null, stateIncomeTax: null,
    };
  });
}

// The run totals without the pay of rows withAttendanceGate held back.
export function totalsWithoutAttendanceGaps(totals, rows) {
  const held = rows.filter((r) => r.attendanceMissing?.counted).map((r) => r.attendanceMissing);
  if (!totals || !held.length) return totals;
  const minus = (value, key) => Math.round(((Number(value) || 0) - held.reduce((s, h) => s + h[key], 0)) * 100) / 100;
  return {
    ...totals,
    count: Math.max(0, (Number(totals.count) || 0) - held.length),
    totalGross: minus(totals.totalGross, "gross"),
    totalTax: minus(totals.totalTax, "tax"),
    totalContributions: minus(totals.totalContributions, "contributions"),
    totalNet: minus(totals.totalNet, "net"),
  };
}

// Merge one attendance check into what is known for this calculation: the employees it checked are
// replaced (dropped when complete), the others keep their last result, so an unticked employee still
// shows "Attendance missing". A report-only policy (not required) never holds pay back.
export function mergeAttendanceMissing(prev, checkedIds, report) {
  const next = { ...(prev || {}) };
  for (const id of checkedIds || []) delete next[id];
  if (report?.required) for (const row of report.missing || []) next[row.employeeId] = row;
  return next;
}

// Calculation status of one row while the batched preview runs (2026-12-31): Pending (waiting for its batch),
// Calculating (its batch is with the server) or Failed (its batch / the whole preview failed), instead of "Not
// calculated" for everyone while the server is still working. Returns (id) => { status, message } | null; null = the
// row has its figures, or it was not part of this calculation (an unticked employee).
//   progress: { ids, calculatingIds, failedIds } of the running preview; failedBatches: [{ ids, message }] of the
//   preview so far / the finished one; previewFailed: the whole preview failed (message = its reason).
export function calculationStatusOf({ loading, progress, failedBatches, previewFailed, failedMessage, selectedIds } = {}) {
  const failed = new Map();
  for (const batch of failedBatches || []) {
    for (const id of batch.ids || []) failed.set(String(id), batch.message || null);
  }
  if (loading) {
    for (const id of progress?.failedIds || []) if (!failed.has(String(id))) failed.set(String(id), null);
  }
  const calculating = new Set((loading ? progress?.calculatingIds || [] : []).map(String));
  const waiting = new Set((loading ? progress?.ids || [] : []).map(String));
  const selected = new Set((selectedIds || []).map(String));
  return (id) => {
    const key = String(id);
    if (failed.has(key)) return { status: "failed", message: failed.get(key) };
    if (calculating.has(key)) return { status: "calculating", message: null };
    if (waiting.has(key)) return { status: "pending", message: null };
    if (!loading && previewFailed && selected.has(key)) return { status: "failed", message: failedMessage || null };
    return null;
  };
}
