// Payslip lifecycle status — DERIVED, never a second approval layer.
// A payslip is approved and published by its payroll run (Draft → Review →
// Approved → Authorized → Paid → Closed); the payslip's own status only says
// whether its calculation succeeded (Pending / Paid / Failed / Partial).
// Distributed / Viewed / Acknowledged come later from distribution records
// (phases 4–5) and are not invented here.

export const LIFECYCLE = {
  FAILED: "Failed",
  PARTIAL: "Partial",
  GENERATED: "Generated",        // calculated in a Draft run, not yet submitted
  UNDER_REVIEW: "Under Review",  // run in Review
  APPROVED: "Approved",          // run Approved / Authorized
  PUBLISHED: "Published",        // run Paid / Closed — final, visible to the employee by email
  CANCELLED: "Cancelled",        // a published payslip withdrawn with a reason (phase 6)
  SUPERSEDED: "Superseded",      // a published payslip replaced by a later published one (phase 6)
};

export const LIFECYCLE_ORDER = [
  LIFECYCLE.GENERATED, LIFECYCLE.UNDER_REVIEW, LIFECYCLE.APPROVED, LIFECYCLE.PUBLISHED,
  LIFECYCLE.FAILED, LIFECYCLE.PARTIAL, LIFECYCLE.CANCELLED, LIFECYCLE.SUPERSEDED,
];

export const LIFECYCLE_STYLE = {
  [LIFECYCLE.GENERATED]: "bg-info/10 text-info",
  [LIFECYCLE.UNDER_REVIEW]: "bg-warning/10 text-warning",
  [LIFECYCLE.APPROVED]: "bg-primary/10 text-primary",
  [LIFECYCLE.PUBLISHED]: "bg-success/10 text-success",
  [LIFECYCLE.FAILED]: "bg-error/10 text-error",
  [LIFECYCLE.PARTIAL]: "bg-warning/10 text-warning",
  [LIFECYCLE.CANCELLED]: "bg-error/10 text-error line-through",
  [LIFECYCLE.SUPERSEDED]: "bg-surface-muted text-foreground-muted",
};

export function lifecycleOf(payslip, runStatus) {
  const status = String(payslip?.status || "");
  if (status === "Failed") return LIFECYCLE.FAILED;
  if (status === "Partial") return LIFECYCLE.PARTIAL;
  switch (runStatus) {
    case "Review": return LIFECYCLE.UNDER_REVIEW;
    case "Approved":
    case "Authorized": return LIFECYCLE.APPROVED;
    case "Paid":
    case "Closed": return LIFECYCLE.PUBLISHED;
    case "Draft": return LIFECYCLE.GENERATED;
    default:
      // Run unknown (not loaded): a Paid payslip can only belong to a Paid run.
      return status === "Paid" ? LIFECYCLE.PUBLISHED : LIFECYCLE.GENERATED;
  }
}

// Indian-style financial year label for a date (Apr–Mar) is NOT assumed: the
// financial year is the calendar year of the pay date unless the org's
// country uses April (IN) — kept simple and explicit.
export function financialYearOf(payDate, country) {
  if (!payDate) return "";
  const d = new Date(`${String(payDate).slice(0, 10)}T00:00:00`);
  if (Number.isNaN(d.getTime())) return "";
  const y = d.getFullYear();
  if (String(country || "").toUpperCase() === "IN") {
    const start = d.getMonth() >= 3 ? y : y - 1;
    return `FY ${start}-${String((start + 1) % 100).padStart(2, "0")}`;
  }
  return `FY ${y}`;
}

export function monthKey(payDate) {
  return payDate ? String(payDate).slice(0, 7) : "";
}
