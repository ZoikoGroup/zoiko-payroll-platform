// Pay periods for the run wizard. The wizard stores ONE thing — the schedule
// and which of its periods is selected — and both dates come from that period,
// so start and end can never belong to different periods. The server checks the
// same rules again (service.py: _validate_run_schedule_period and
// enforce_run_period_not_future). All dates are "YYYY-MM-DD" strings: they
// compare correctly as text and carry no timezone.

export const PERIOD_NOT_ENDED = "This pay period has not ended yet";

const PERIOD_DAYS = { Weekly: 7, "Bi-Weekly": 14 };
const pad2 = (n) => String(n).padStart(2, "0");
const iso = (y, m, d) => `${y}-${pad2(m)}-${pad2(d)}`;
const lastDay = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();

function parts(day) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(day || ""));
  return match ? match.slice(1).map(Number) : null;
}

export function addDays(day, count) {
  const [y, m, d] = parts(day);
  return new Date(Date.UTC(y, m - 1, d + count)).toISOString().slice(0, 10);
}

// Weekly and Bi-Weekly periods start on a day the employer chooses; the other
// schedules follow the calendar and are picked from a list.
export const startsOnAnyDay = (schedule) => schedule in PERIOD_DAYS;

// Today in the organization's own timezone (UTC when it has none), like the server.
export function organizationToday(timeZone, now = new Date()) {
  const format = (zone) => new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  try {
    return format(timeZone || "UTC");
  } catch {
    return format("UTC");
  }
}

// The whole period of `schedule` that starts on `start`; blank dates when
// `start` is not the first day of one.
export function periodFrom(schedule, start) {
  const p = parts(start);
  const none = { periodStart: "", periodEnd: "" };
  if (!p) return none;
  if (PERIOD_DAYS[schedule]) return { periodStart: start, periodEnd: addDays(start, PERIOD_DAYS[schedule] - 1) };
  const [y, m, d] = p;
  if (schedule === "Semi-Monthly") {
    if (d === 1) return { periodStart: start, periodEnd: iso(y, m, 15) };
    return d === 16 ? { periodStart: start, periodEnd: iso(y, m, lastDay(y, m)) } : none;
  }
  return d === 1 ? { periodStart: start, periodEnd: iso(y, m, lastDay(y, m)) } : none;
}

const monthLabel = (y, m) => new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString(undefined, { month: "long", year: "numeric", timeZone: "UTC" });

// Newest first: the current month and the ones before it. `halves` adds the two
// half-month periods (Mexico's quincena, which runs under the Monthly schedule).
export function periodOptions(schedule, today, { months = 24, halves = false } = {}) {
  const [year, month] = parts(today);
  const options = [];
  const add = (start, end, label) => options.push({ periodStart: start, periodEnd: end, label, ended: end < today });
  for (let i = 0; i < months; i += 1) {
    const first = new Date(Date.UTC(year, month - 1 - i, 1));
    const y = first.getUTCFullYear();
    const m = first.getUTCMonth() + 1;
    const last = lastDay(y, m);
    if (schedule !== "Semi-Monthly") add(iso(y, m, 1), iso(y, m, last), `${monthLabel(y, m)} (1–${last})`);
    if (schedule === "Semi-Monthly" || halves) {
      add(iso(y, m, 16), iso(y, m, last), `16–${last} ${monthLabel(y, m)}`);
      add(iso(y, m, 1), iso(y, m, 15), `1–15 ${monthLabel(y, m)}`);
    }
  }
  return options;
}

export function lastCompletedPeriod(schedule, today) {
  if (PERIOD_DAYS[schedule]) return periodFrom(schedule, addDays(today, -PERIOD_DAYS[schedule]));
  const { periodStart, periodEnd } = periodOptions(schedule, today, { months: 2 }).find((p) => p.ended);
  return { periodStart, periodEnd };
}

const isWholePeriod = (schedule, start, end, halves) =>
  periodFrom(schedule, start).periodEnd === end || (halves && periodFrom("Semi-Monthly", start).periodEnd === end);

// Why payroll can't be calculated for this period, or "" when it can.
// `allowUnfinished` is Payroll Policy's "Allow payroll before the period ends".
// Bug 17 (2026-12-28): a run's pay date must be on or after the period start and at most this many days after the period end
// (service.py enforce_pay_date_in_period applies the same rule). A September run paid on 1 June was accepted before.
export const PAY_DATE_MAX_DAYS_AFTER_PERIOD = 31;

/** The earliest and latest pay date allowed for a period ({ min, max }; empty strings without a period). */
export function payDateRange(periodStart, periodEnd) {
  if (!parts(periodStart) || !parts(periodEnd)) return { min: "", max: "" };
  return { min: periodStart, max: addDays(periodEnd, PAY_DATE_MAX_DAYS_AFTER_PERIOD) };
}

/** "" when the pay date fits the period, else the message to show. */
export function payDateProblem({ periodStart, periodEnd, payDate }) {
  if (!parts(periodStart) || !parts(periodEnd)) return "";
  if (!parts(payDate)) return "Choose a pay date.";
  const { min, max } = payDateRange(periodStart, periodEnd);
  if (payDate < min) return `The pay date is before the pay period. Choose a pay date from ${min} to ${max}.`;
  if (payDate > max) {
    return `The pay date is more than ${PAY_DATE_MAX_DAYS_AFTER_PERIOD} days after the pay period ends. Choose a pay date from ${min} to ${max}.`;
  }
  return "";
}

export function periodProblem({ schedule, periodStart, periodEnd, payDate }, today, { allowUnfinished = false, halves = false } = {}) {
  if (!parts(periodStart) || !parts(periodEnd)) return "Choose a pay period.";
  if (periodEnd < periodStart) return "Pay period end date cannot be before the start date.";
  if (!isWholePeriod(schedule, periodStart, periodEnd, halves)) {
    return "The start and end dates are not one pay period. Choose the pay period again.";
  }
  if (periodStart > today) return "This pay period has not started yet.";
  if (periodEnd >= today && !allowUnfinished) {
    return `${PERIOD_NOT_ENDED}. Payroll can be calculated from ${addDays(periodEnd, 1)}.`;
  }
  // The pay date is checked only when the caller passes one (the wizard always does).
  return payDate === undefined ? "" : payDateProblem({ periodStart, periodEnd, payDate });
}
