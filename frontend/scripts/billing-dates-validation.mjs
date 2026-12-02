// Billing date helper (src/utils/billingDates.js): every billing page counts
// whole calendar days in one fixed time zone (UTC), from UTC-parsed API
// timestamps. Run by `npm test`.
import assert from "node:assert/strict";
import {
  BILLING_TIME_ZONE,
  billingDay,
  calendarDaysUntil,
  formatBillingDate,
  relativeBillingDays,
} from "../src/utils/billingDates.js";

let checks = 0;
const check = (fn) => { fn(); checks += 1; };

// 1 Dec 2026, 16:00 UTC (21:30 in India).
const now = Date.parse("2026-12-01T16:00:00Z");

check(() => assert.equal(BILLING_TIME_ZONE, "UTC"));
// The reported bug: a 5 Dec end on 1 Dec read "in 3 days" (rounded hours,
// naive timestamp read as local time). It is 4 calendar days.
check(() => assert.equal(calendarDaysUntil("2026-12-05T03:00:00", now), 4));
check(() => assert.equal(relativeBillingDays("2026-12-05T03:00:00", now), "in 4 days"));
// Naive API timestamps are UTC: 23:30 UTC on 1 Dec is still 1 Dec.
check(() => assert.equal(calendarDaysUntil("2026-12-01T23:30:00", now), 0));
check(() => assert.equal(billingDay("2026-12-01T23:30:00"), "2026-12-01"));
// Explicit zones are respected: 03:00 +05:30 on 5 Dec is 21:30 UTC on 4 Dec.
check(() => assert.equal(calendarDaysUntil("2026-12-05T03:00:00+05:30", now), 3));
check(() => assert.equal(calendarDaysUntil("2026-12-05T03:00:00Z", now), 4));
// Plain calendar dates are taken as-is.
check(() => assert.equal(billingDay("2026-12-01"), "2026-12-01"));
check(() => assert.equal(calendarDaysUntil("2026-12-02", now), 1));
check(() => assert.equal(formatBillingDate("2026-12-01"), "1 Dec 2026"));
check(() => assert.equal(formatBillingDate("2026-12-05T03:00:00"), "5 Dec 2026"));
// Epoch milliseconds and Date objects work too (the trial banner passes ms).
check(() => assert.equal(formatBillingDate(Date.parse("2026-12-05T03:00:00Z")), "5 Dec 2026"));
check(() => assert.equal(calendarDaysUntil(new Date("2026-12-03T10:00:00Z"), now), 2));
// Relative wording.
check(() => assert.equal(relativeBillingDays("2026-12-01T00:00:00Z", now), "today"));
check(() => assert.equal(relativeBillingDays("2026-12-02T00:00:00Z", now), "tomorrow"));
check(() => assert.equal(relativeBillingDays("2026-11-30T12:00:00Z", now), "yesterday"));
check(() => assert.equal(relativeBillingDays("2026-10-22T00:00:00Z", now), "40 days ago"));
// Empty / invalid.
check(() => assert.equal(calendarDaysUntil(null, now), null));
check(() => assert.equal(calendarDaysUntil("not a date", now), null));
check(() => assert.equal(formatBillingDate(""), "—"));

console.log(`billing-dates validation: ${checks} checks passed`);
