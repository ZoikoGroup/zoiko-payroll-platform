// South Africa statutory profile: the default "Effective from" and the open-run warning. Plain JS (no JSX, no API) so scripts/za-profile-ui-validation.mjs
// can run it under Node. A profile saved with an effective date AFTER a pay period's pay date does not cover that period (the engine reads the version in
// force on the pay date), so the default is the later of the employee's joining date and the start of the current tax year (1 March), never "today".

const pad = (n) => String(n).padStart(2, "0");
const iso = (y, m, d) => `${y}-${pad(m)}-${pad(d)}`;
const isoOf = (v) => (v ? String(v).slice(0, 10) : "");

/** 1 March of the South African tax year that contains `today` (a Date). */
export function currentTaxYearStart(today = new Date()) {
  const y = today.getFullYear();
  return iso(today.getMonth() + 1 >= 3 ? y : y - 1, 3, 1);
}

/** The later of the joining date and the current tax-year start (ISO strings compare correctly). */
export function defaultEffectiveFrom(joiningDate, today = new Date()) {
  const start = currentTaxYearStart(today);
  const joined = isoOf(joiningDate);
  return joined && joined > start ? joined : start;
}

const CLOSED = ["Paid", "Closed", "Cancelled", "Rejected"];

/** Open runs (not yet Paid / Closed) whose pay date falls BEFORE `effectiveFrom`: the new version would not be in force for them. */
export function runsNotCovered(effectiveFrom, runs) {
  const eff = isoOf(effectiveFrom);
  if (!eff) return [];
  return (Array.isArray(runs) ? runs : []).filter((r) => {
    const pay = isoOf(r.payDate || r.pay_date);
    return pay && pay < eff && !CLOSED.includes(r.status);
  });
}
