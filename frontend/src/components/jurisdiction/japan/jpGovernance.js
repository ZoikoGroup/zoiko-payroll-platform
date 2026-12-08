// Every Japan pack change needs its source (evidence register S1-S17) and a reason.
export function governanceProblem(value) {
  if (!value.sourceRef) return "Choose the source document this value comes from.";
  if (!String(value.reason || "").trim()) return "Give the reason for the change.";
  return null;
}
