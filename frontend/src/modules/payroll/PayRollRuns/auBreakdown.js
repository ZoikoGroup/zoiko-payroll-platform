// Australian deduction breakdown of one employee row (QA BUG 5). Plain JS so scripts/au-deduction-breakdown-validation.mjs can run it.
//
// The server returns `auDeductionBreakdown`: [{ code, label, amount, status, basis }] built from the engine's own stored result
// (the same list the payslip uses). This turns it into display lines. No amount is calculated here, and the status
// codes are mapped to plain words so no internal value (APPLICABLE, NOT_DECLARED ...) reaches the screen.
export const AU_STATUS_TEXT = {
  APPLICABLE: "Applied",
  INCLUDED: "Included in PAYG",
  EXEMPT: "Exempt (declared)",
  NOT_DECLARED: "Not declared",
  NOT_APPLICABLE: "Not applicable",
};

export function auBreakdownLines(row, format) {
  const lines = (row?.raw || row)?.auDeductionBreakdown;
  if (!Array.isArray(lines) || !lines.length) return [];
  const money = typeof format === "function" ? format : (v) => String(v);
  return lines.map((l) => {
    const status = AU_STATUS_TEXT[l.status] || "";
    const value = l.amount == null ? status : (l.status === "APPLICABLE" ? money(l.amount) : `${money(l.amount)} (${status})`);
    return { key: l.code, label: l.label, value, basis: l.basis || "" };
  });
}
