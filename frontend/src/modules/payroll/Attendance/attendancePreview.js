import { getCurrencySymbol } from "../../../utils/currency.js";
import { formatMinutes } from "./overtimeView.js";
// Pure helpers behind the Bulk and Upload previews and the overtime card. Every day code, hour and overtime minute comes from the server's
// preview; nothing here calculates pay.

export const PREVIEW_BATCH_SIZE = 1000;
const PARALLEL_REQUESTS = 4;

// Only what the preview needs: thousands of rows have to fit in one request.
function compact(r) {
  const row = { date: r.date, checkIn: r.checkIn || null, checkOut: r.checkOut || null, breakMinutes: r.breakMinutes ?? null, hours: r.hours || null, status: r.status };
  if (Number.isInteger(Number(r.employeeId)) && r.employeeId) row.employeeId = r.employeeId; else row.name = r.name;
  if (r.leaveType) row.leaveType = r.leaveType;
  if (r.isHalfDay) row.isHalfDay = true;
  if (r.overtimeMinutes !== undefined) row.overtimeMinutes = r.overtimeMinutes;
  for (const key of ["rewards", "bonus", "otherCompensation", "notes"]) if (r[key]) row[key] = r[key];
  return row;
}

// Row positions per request. One employee's rows always travel together, so their totals are never split.
export function previewBatches(records, size = PREVIEW_BATCH_SIZE) {
  const byEmployee = new Map();
  records.forEach((r, i) => {
    const key = r.employeeId ? `id:${r.employeeId}` : `name:${String(r.name || "").trim().toLowerCase()}`;
    if (!byEmployee.has(key)) byEmployee.set(key, []);
    byEmployee.get(key).push(i);
  });
  const batches = [];
  let current = [];
  for (const rows of byEmployee.values()) {
    if (current.length && current.length + rows.length > size) { batches.push(current); current = []; }
    current.push(...rows);
  }
  if (current.length) batches.push(current);
  return batches;
}

// Joins the answers of several requests back into one, with the caller's own row positions.
export function mergePreviews(batches, answers) {
  const out = { rows: [], employees: [], totals: {}, errors: [] };
  answers.forEach((answer, b) => {
    const at = (i) => batches[b][i];
    out.rows.push(...answer.rows.map((r) => ({ ...r, row: at(r.row) })));
    out.errors.push(...answer.errors.map((e) => ({ ...e, row: at(e.row) })));
    out.employees.push(...answer.employees);
    for (const [key, n] of Object.entries(answer.totals)) out.totals[key] = (out.totals[key] || 0) + n;
  });
  out.rows.sort((a, b) => a.row - b.row);
  out.errors.sort((a, b) => a.row - b.row);
  out.employees.sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")));
  return out;
}

// request(records, options) is previewAttendance; onProgress(done, total) counts requests.
export async function previewInBatches(request, records, { onProgress, ...options } = {}) {
  const dates = records.map((r) => r.date).filter(Boolean).sort();
  const opts = { periodStart: dates[0], periodEnd: dates[dates.length - 1], ...options };
  const batches = previewBatches(records);
  const answers = new Array(batches.length);
  let next = 0;
  let done = 0;
  const worker = async () => {
    while (next < batches.length) {
      const b = next++;
      answers[b] = await request(batches[b].map((i) => compact(records[i])), opts);
      onProgress?.(++done, batches.length);
    }
  };
  await Promise.all(Array.from({ length: Math.min(PARALLEL_REQUESTS, batches.length) }, worker));
  return mergePreviews(batches, answers);
}

// Minutes waiting for approval in a list of preview rows or grid cells.
export function waitingMinutes(rows) {
  return (rows || []).reduce((sum, r) => sum + (r.overtimeUnits || []).reduce(
    (n, u) => n + (u.status === "pending" ? u.minutes : u.status === "approved" ? Math.max(0, u.minutes - (u.approvedMinutes || 0)) : 0), 0), 0);
}

// "Y" in the sheet: approvals to record once the rows are saved. Only overtime counted per day belongs to one row; weekly overtime is
// returned as a count so the screen can say it still needs a decision. savedKeys: "employeeId|date" of the rows the server wrote.
export function approvalsFromSheet(rows, savedKeys) {
  const decisions = [];
  let weekly = 0;
  for (const { approved, preview } of rows) {
    if (!approved || !preview || !savedKeys.has(`${preview.employeeId}|${preview.date}`)) continue;
    for (const u of preview.overtimeUnits || []) {
      if (u.status === "not_required" || (u.status === "approved" && u.approvedMinutes >= u.minutes)) continue;
      if (u.unit === "day") decisions.push({ employeeId: preview.employeeId, unit: "day", key: u.key, action: "approve", overtimeMinutes: u.minutes });
      else weekly += 1;
    }
  }
  return { decisions, weekly };
}

// One line per problem, for the screen and the downloaded error list.
export function problemRows(rows) {
  return rows.flatMap((r) => r.errors.map((e) => ({
    Sheet: r.sheet || "", Row: r.rowNum, Employee: r.record.name || r.record.employeeCode || String(r.record.employeeId || ""),
    Date: r.record.date || "", Field: e.field, Reason: e.reason,
  })));
}

// ── Overtime card ──

const STATE_TEXT = { OFF: "Off", COUNTRY_MANAGED: "Country's own rules", RULE_NOT_CONFIGURED: "Rate not set" };
export const overtimeStateText = (state) => STATE_TEXT[state] || "";

// "Rate" shown for an overtime rule: the organisation's amount per hour in the employee's currency, or the country's legal multiplier.
export function overtimeRateText(o) {
  if (o?.rateSource === "country law") return `${Number(o.multiplier)}x (country law)`;
  if (o?.hourlyRate == null) return "Not set";
  return `${getCurrencySymbol(o.currency)}${Number(o.hourlyRate).toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 })} per hour`;
}

// What the card shows. groups: [{ country, overtime }] from the preview's rules, one per country and employee category.
// workedMinutes: worked time of one day (null until both clock times are entered). minutes: the admin's own figure, null = suggested.
export function overtimeCardView({ groups, workedMinutes, minutes }) {
  const of = (state) => groups.filter((g) => g.overtime.state === state);
  const countries = (list) => [...new Set(list.map((g) => g.country).filter(Boolean))];
  const on = of("ON");
  const missing = of("RULE_NOT_CONFIGURED");
  const managed = countries(of("COUNTRY_MANAGED"));
  const state = on.length ? "on" : missing.length ? "not_set" : of("OFF").length ? "off" : managed.length ? "managed" : "none";
  // Counted per week: time above the standard day is extra time, paid only when the week passes its own limit.
  const extra = (g) => Math.max(0, (workedMinutes ?? 0) - (g.overtime.dailyThresholdMinutes ?? g.standardDayMinutes));
  const suggested = on.length ? Math.max(...on.map(extra)) : 0;
  const counted = minutes === null ? suggested : Math.min(minutes, suggested);
  const belowMinimum = counted > 0 && on.every((g) => g.overtime.basis === "daily" && counted < g.overtime.minimumMinutes);
  // Short days (attendance phase 3): worked time below a category's minimum hours is decided later in Review short days.
  const shortCategories = workedMinutes == null ? [] : groups
    .filter((g) => g.minimumMinutes > 0 && workedMinutes > 0 && workedMinutes < g.minimumMinutes)
    .map((g) => ({ category: g.category, minimumMinutes: g.minimumMinutes }))
    .filter((c, i, all) => all.findIndex((x) => x.category === c.category) === i);
  const startsAfter = on.length ? thresholdText(on[0].overtime) : "the standard day";
  return {
    state, managed, suggested, counted, belowMinimum, shortCategories, startsAfter, workedMinutes,
    missing: missing.map((g) => ({ country: g.country, reason: g.overtime.reason })).filter((m, i, all) => all.findIndex((x) => x.country === m.country) === i),
    rules: on.filter((g, i) => on.findIndex((x) => ruleText(x.overtime) === ruleText(g.overtime)) === i)
      .map((g) => ({ ...g.overtime, countries: countries(on.filter((x) => ruleText(x.overtime) === ruleText(g.overtime))) })),
    approvalRequired: on.some((g) => g.overtime.approvalRequired),
  };
}

const ruleText = (o) => [o.rateSource, o.currency, o.hourlyRate, o.multiplier, o.basis, o.dailyThresholdMinutes, o.weeklyThresholdMinutes, o.minimumMinutes, o.thresholdLabel].join("|");

// "4 h (Part Time expected hours)" - where daily overtime starts, with the policy setting it comes from.
export function thresholdText(o) {
  if (o?.dailyThresholdMinutes == null) return "the standard day";
  const label = o.thresholdLabel ? ` (${o.thresholdLabel})` : "";
  return `${formatMinutes(o.dailyThresholdMinutes)}${label}`;
}

// "Part Time" from "part_time".
export const categoryName = (key) => String(key || "full_time").split("_").map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");

// What a generated row carries: undefined = nothing is sent (no overtime rule applies), null = counted automatically, 0 = none, n = at most n.
export function overtimeOverride(view, enabled) {
  if (view.state !== "on") return undefined;
  if (!enabled) return 0;
  return view.counted >= view.suggested ? null : view.counted;
}
