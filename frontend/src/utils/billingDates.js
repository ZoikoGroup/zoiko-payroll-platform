import { parseUtc } from "./time.js";

// All billing dates are calendar days in one fixed time zone, so every page
// shows the same day and the same "in N days" for the same timestamp.
export const BILLING_TIME_ZONE = "UTC";

const dayFormatter = new Intl.DateTimeFormat("en-CA", {
  timeZone: BILLING_TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

const displayFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: BILLING_TIME_ZONE,
  day: "numeric",
  month: "short",
  year: "numeric",
});

function isDateOnly(value) {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value.trim());
}

// Accepts API timestamps (naive = UTC), Date objects and epoch milliseconds.
function toDate(value) {
  if (typeof value === "number") {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }
  return parseUtc(value);
}

function dayParts(value) {
  if (value == null || value === "") return null;
  if (isDateOnly(value)) {
    const [y, m, d] = value.trim().split("-").map(Number);
    return { y, m, d };
  }
  const date = toDate(value);
  if (!date) return null;
  const parts = dayFormatter.formatToParts(date);
  const get = (type) => Number(parts.find((p) => p.type === type)?.value);
  const y = get("year");
  const m = get("month");
  const d = get("day");
  if (!y || !m || !d) return null;
  return { y, m, d };
}

function utcDayNumber(parts) {
  return Math.floor(Date.UTC(parts.y, parts.m - 1, parts.d) / 86400000);
}

export function billingDay(value) {
  const parts = dayParts(value);
  if (!parts) return null;
  return `${parts.y}-${String(parts.m).padStart(2, "0")}-${String(parts.d).padStart(2, "0")}`;
}

export function formatBillingDate(value) {
  if (isDateOnly(value)) {
    const [y, m, d] = value.trim().split("-").map(Number);
    const date = new Date(Date.UTC(y, m - 1, d));
    return displayFormatter.format(date);
  }
  const date = toDate(value);
  return date ? displayFormatter.format(date) : "\u2014";
}

export function calendarDaysUntil(value, now = Date.now()) {
  const target = dayParts(value);
  if (!target) return null;
  const today = dayParts(now instanceof Date ? now : Number(now));
  if (!today) return null;
  return utcDayNumber(target) - utcDayNumber(today);
}

export function relativeBillingDays(value, now = Date.now()) {
  const days = calendarDaysUntil(value, now);
  if (days == null) return null;
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  if (days > 1) return `in ${days} days`;
  return `${Math.abs(days)} days ago`;
}
