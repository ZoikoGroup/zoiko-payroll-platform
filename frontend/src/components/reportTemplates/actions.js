// Approve / Delete availability and the Overview's required metadata for a
// report template. Plain JS (no JSX) so scripts/report-template-ui-validation.mjs
// can evaluate it under Node. The server still enforces every rule; these only
// decide what the UI offers.

// backend service._EDITABLE_TEMPLATE_STATUSES — the only statuses
// set_report_template_approver accepts (a released version's approval is its
// release evidence and is never replaced) and hard_delete_report_template allows.
export const PRE_RELEASE_STATUSES = ["Draft", "Review", "Approved"];

// Approve applies only before release (re-approving an Approved version is allowed).
export const canApprove = (template) => Boolean(template && PRE_RELEASE_STATUSES.includes(template.status));

// { allowed, reason, confirmMessage } for the Delete button.
export function deleteState(template) {
  if (!template) return { allowed: false, reason: null, confirmMessage: null };
  const label = `"${template.name}" v${template.version}`;
  if (PRE_RELEASE_STATUSES.includes(template.status)) {
    const base = `Permanently delete ${label}? This cannot be undone, and is refused if reports were generated from it.`;
    return {
      allowed: true, reason: null,
      confirmMessage: template.status === "Approved"
        ? `${base} It is Approved: its approval record${template.approvedById ? ` (user #${template.approvedById})` : ""} will be lost.`
        : base,
    };
  }
  if (template.status === "Superseded") {
    return { allowed: false, confirmMessage: null,
      reason: "Superseded versions are kept as version history and cannot be deleted." };
  }
  return { allowed: false, confirmMessage: null,
    reason: `${template.status} templates cannot be deleted — create and activate a new version first, then supersede this one.` };
}

// Confirmation text before superseding `template`, or null when no warning is
// needed. Superseded is final and organizations only see Published / Active
// versions, so superseding the only live version with nothing to take over
// removes the form from every organization (2026-12-30, Bahamas C10).
export function supersedeWarning(template, versions = []) {
  if (!template || !["Published", "Active"].includes(template.status)) return null;
  const others = (versions || []).filter((v) => v.id !== template.id);
  if (others.some((v) => ["Published", "Active"].includes(v.status))) return null;
  const label = `"${template.name}" v${template.version}`;
  const waiting = others.find((v) => ["Draft", "Review", "Approved"].includes(v.status));
  const next = waiting
    ? `Approve, publish and activate v${waiting.version} first, then supersede this one.`
    : "Create and activate the new version first. Superseded is final and cannot be undone.";
  return `${label} is the only live version of this form. Superseding it removes the form from every organization's Reports page. ${next} Supersede anyway?`;
}

// Required metadata on the Overview (empty = "Missing"); reconciliation
// tolerance is optional — empty means an exact match is required.
export const REQUIRED_FIELDS = [
  { key: "regulatoryAuthority", label: "Regulatory Authority" },
  { key: "sourceReferences", label: "Source References" },
  { key: "changeSummary", label: "Change Summary" },
];
const empty = (v) => v === null || v === undefined || String(v).trim() === "";

export function missingRequiredFields(template) {
  return REQUIRED_FIELDS.filter((f) => empty(template?.[f.key])).map((f) => f.label);
}

export function toleranceLabel(template) {
  const v = template?.reconciliationTolerance;
  return empty(v) ? "Exact match" : String(v);
}
