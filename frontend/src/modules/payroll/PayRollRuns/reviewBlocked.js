// Wording for blocked employees and a failed preview request on the run review screen (QA BUG 8 / 10).
// Plain JS (no JSX, no API imports) so scripts/run-review-blocked-validation.mjs can run it under Node.

const REASON_PREVIEW_LENGTH = 110;

// "13 employees blocked: France PAS rate not available (...)". `summary` is the backend's blockedSummary
// ([{code, count, message}], most frequent first); falls back to a plain count when it is absent.
export function blockedBannerText(summary, blockedCount) {
  const groups = Array.isArray(summary) ? summary.filter((g) => g && g.count > 0) : [];
  const total = groups.length ? groups.reduce((s, g) => s + g.count, 0) : blockedCount;
  const noun = total === 1 ? "employee" : "employees";
  if (!groups.length) return `${total} ${noun} blocked and excluded from the totals.`;
  const reasons = groups.length === 1
    ? groups[0].message || groups[0].code
    : groups.map((g) => `${g.message || g.code} (${g.count})`).join("; ");
  return `${total} ${noun} blocked: ${reasons}`;
}

// The reason shown on a blocked row: short, with the full text available as a tooltip.
export function shortBlockedReason(row) {
  const text = row?.blockedReasonMessage || row?.blockedReasonCode || "";
  return text.length > REASON_PREVIEW_LENGTH ? `${text.slice(0, REASON_PREVIEW_LENGTH).trimEnd()}\u2026` : text;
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
