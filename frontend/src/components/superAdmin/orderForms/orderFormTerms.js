// Enterprise order form terms: the structured form state <-> the API's
// negotiated_scale_limits / negotiated_price_terms JSON.
//
// Limit semantics (billing/entitlements.py, same vocabulary as plan
// entitlement flags): a key that is ABSENT is "not included" (off), 0 is
// "off", null is "on / unlimited", a number is a cap. Countries are the
// exception on the backend: absent means 1 (the primary country).

export const NUMERIC_LIMITS = [
  {
    key: "max_jurisdictions",
    label: "Countries",
    help: "How many countries this organization may run payroll in (the primary country counts).",
    allowOff: false,
  },
  {
    key: "max_entities",
    label: "Companies / entities",
    help: "How many legal entities the organization may set up.",
    allowOff: true,
  },
  {
    key: "max_billable_worker_months",
    label: "Billable worker-months per month",
    help: "Workers paid per month before the contract's limit is reached.",
    allowOff: true,
  },
];

export const FEATURES = [
  { key: "multi_entity", label: "Multiple entities", help: "More than one company in the workspace" },
  { key: "api_access", label: "API access", help: "Integrations through the Zoiko Payroll API" },
  { key: "assist", label: "Zoiko Assist", help: "The in-app assistant" },
];

export const FREQUENCIES = [
  { value: "annual", label: "per year", months: 12 },
  { value: "quarterly", label: "per quarter", months: 3 },
  { value: "monthly", label: "per month", months: 1 },
  { value: "one_time", label: "one-time (whole term)", months: null },
];

export const COMMON_CURRENCIES = ["USD", "GBP", "EUR", "INR", "AUD", "CAD", "SGD", "AED", "ZAR", "NZD", "JPY", "MYR"];

const KNOWN_LIMIT_KEYS = new Set([...NUMERIC_LIMITS.map((l) => l.key), ...FEATURES.map((f) => f.key)]);
const LEGACY_PRICE = /^(annual|yearly|monthly|quarterly|total|amount|fee|annual_fee|monthly_fee)(?:_([a-z]{3}))?$/;
const LEGACY_FREQUENCY = {
  annual: "annual", yearly: "annual", annual_fee: "annual", monthly: "monthly", monthly_fee: "monthly",
  quarterly: "quarterly", total: "one_time",
};

// "YYYY-MM-DD" in local time, never via toISOString (that is UTC).
export function isoDay(d) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function parseDay(value) {
  if (!value) return null;
  const [y, m, d] = String(value).slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return null;
  return new Date(y, m - 1, d);
}

// A calendar date shown as "1 Jan 2027" with no time-zone shift.
export function formatDay(value) {
  const d = parseDay(value);
  return d ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—";
}

export function addYears(value, years) {
  const d = parseDay(value) || new Date();
  const out = new Date(d.getFullYear() + years, d.getMonth(), d.getDate());
  out.setDate(out.getDate() - 1); // a 1-year term from 1 Jan ends 31 Dec
  return isoDay(out);
}

export function todayIso() {
  return isoDay(new Date());
}

export function emptyTerms(defaults = {}) {
  const start = todayIso();
  return {
    contract_reference: "",
    term_start: start,
    term_end: addYears(start, 1),
    open_ended: false,
    limits: {
      max_jurisdictions: { mode: "limit", value: String(defaults.countries || 1) },
      max_entities: { mode: "unlimited", value: "" },
      max_billable_worker_months: { mode: "unlimited", value: "" },
    },
    features: Object.fromEntries(FEATURES.map((f) => [f.key, true])),
    amount: "",
    currency: defaults.currency || "USD",
    frequency: "annual",
    complimentary: false,          // A5: a contract with no price must say so, with a reason
    complimentary_reason: "",
    extra_limits: {},
  };
}

// The API's order form row -> form state (unknown limit keys kept as-is).
export function termsFromOrderForm(row) {
  const limits = row?.negotiated_scale_limits || {};
  const state = emptyTerms();
  state.contract_reference = row?.contract_reference && row.contract_reference !== "-" ? row.contract_reference : "";
  state.term_start = row?.term_start || state.term_start;
  state.term_end = row?.term_end || "";
  state.open_ended = !row?.term_end;
  for (const { key } of NUMERIC_LIMITS) {
    if (!(key in limits)) {
      state.limits[key] = key === "max_jurisdictions" ? { mode: "limit", value: "1" } : { mode: "off", value: "" };
    } else if (limits[key] === null) {
      state.limits[key] = { mode: "unlimited", value: "" };
    } else if (Number(limits[key]) === 0) {
      state.limits[key] = { mode: "off", value: "" };
    } else {
      state.limits[key] = { mode: "limit", value: String(limits[key]) };
    }
  }
  for (const { key } of FEATURES) {
    state.features[key] = key in limits && limits[key] !== 0;
  }
  state.extra_limits = Object.fromEntries(Object.entries(limits).filter(([k]) => !KNOWN_LIMIT_KEYS.has(k)));
  const price = readPrice(row?.negotiated_price_terms);
  state.amount = price.amount != null ? String(price.amount) : "";
  state.currency = price.currency || "USD";
  state.frequency = price.frequency || "annual";
  state.complimentary = row?.negotiated_price_terms?.complimentary === true;
  state.complimentary_reason = row?.negotiated_price_terms?.complimentary_reason || "";
  return state;
}

export function readPrice(terms) {
  const t = terms || {};
  let amount = t.amount != null && t.amount !== "" ? Number(t.amount) : null;
  let currency = t.currency ? String(t.currency).toUpperCase() : null;
  let frequency = t.billing_frequency || null;
  if (amount == null) {
    for (const [key, value] of Object.entries(t)) {
      const m = LEGACY_PRICE.exec(String(key).toLowerCase());
      if (!m || typeof value === "boolean" || value === null || Number.isNaN(Number(value))) continue;
      amount = Number(value);
      currency = currency || (m[2] ? m[2].toUpperCase() : null);
      frequency = frequency || LEGACY_FREQUENCY[m[1]] || null;
      break;
    }
  }
  return { amount, currency: currency || (amount != null ? "USD" : null), frequency };
}

// Problems that would make the contract wrong - shown before submit.
export function validateTerms(state, { countriesInUse } = {}) {
  const errors = {};
  if (!state.term_start) errors.term_start = "Choose the start date.";
  if (!state.open_ended) {
    if (!state.term_end) errors.term_end = "Choose the end date, or mark the contract as open-ended.";
    else if (state.term_start && state.term_end <= state.term_start) errors.term_end = "The end must be after the start.";
  }
  for (const { key, label } of NUMERIC_LIMITS) {
    const l = state.limits[key];
    if (l.mode === "limit" && !(Number.isInteger(Number(l.value)) && Number(l.value) >= 1)) {
      errors[key] = `${label}: enter a whole number of at least 1.`;
    }
  }
  if (state.complimentary) {
    if (!state.complimentary_reason.trim()) errors.complimentary_reason = "Give the reason this contract is complimentary.";
  } else if (!(Number(state.amount) > 0)) {
    errors.amount = "Enter a price above 0, or tick Complimentary and give a reason.";
  }
  const countries = state.limits.max_jurisdictions;
  const warnings = [];
  if (countriesInUse && countries.mode === "limit" && Number(countries.value) < countriesInUse) {
    warnings.push(`This organization already uses ${countriesInUse} countries; the contract allows ${countries.value}. `
      + "You will be asked to confirm an override.");
  }
  if (state.complimentary) warnings.push("Complimentary: no price, so the contract will not count in MRR and nothing can be invoiced.");
  return { errors, warnings };
}

// Form state -> { negotiated_scale_limits, negotiated_price_terms, ... }.
export function payloadFromTerms(state) {
  const limits = { ...state.extra_limits };
  for (const { key } of NUMERIC_LIMITS) {
    const l = state.limits[key];
    limits[key] = l.mode === "unlimited" ? null : l.mode === "off" ? 0 : Number(l.value);
  }
  for (const { key } of FEATURES) {
    limits[key] = state.features[key] ? null : 0;
  }
  const price = state.complimentary
    ? { complimentary: true, complimentary_reason: state.complimentary_reason.trim() }
    : { amount: Number(state.amount), currency: state.currency, billing_frequency: state.frequency };
  return {
    contract_reference: state.contract_reference.trim() || "-",    // E3: the customer's own reference is optional
    negotiated_scale_limits: limits,
    negotiated_price_terms: price,
    term_start: state.term_start,
    term_end: state.open_ended ? null : state.term_end,
  };
}

export function termMonths(start, end) {
  const s = parseDay(start);
  const e = parseDay(end);
  if (!s || !e || e <= s) return null;
  let months = (e.getFullYear() - s.getFullYear()) * 12 + (e.getMonth() - s.getMonth());
  if (e.getDate() > s.getDate()) months += 1;
  return Math.max(1, months);
}

// { monthly, annual } equivalents of a price (null when not computable).
export function priceEquivalents(amount, frequency, start, end) {
  const value = Number(amount);
  if (!(value > 0) || !frequency) return { monthly: null, annual: null };
  const months = FREQUENCIES.find((f) => f.value === frequency)?.months ?? termMonths(start, end);
  if (!months) return { monthly: null, annual: null };
  const monthly = value / months;
  return { monthly, annual: monthly * 12 };
}

export function money(amount, currency) {
  if (amount == null || amount === "" || Number.isNaN(Number(amount))) return "—";
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "USD", maximumFractionDigits: 2 })
      .format(Number(amount));
  } catch {
    return `${currency || ""} ${Number(amount).toLocaleString()}`.trim();
  }
}

export function frequencyLabel(value) {
  return FREQUENCIES.find((f) => f.value === value)?.label || "";
}

// Human summary of a row's limits, e.g. ["3 countries", "Unlimited entities", ...].
export function describeLimits(limits = {}) {
  const out = [];
  for (const { key, label } of NUMERIC_LIMITS) {
    const v = limits[key];
    if (!(key in limits)) out.push(key === "max_jurisdictions" ? "1 country" : `${label}: not included`);
    else if (v === null) out.push(`${label}: unlimited`);
    else if (Number(v) === 0) out.push(`${label}: not included`);
    else out.push(`${label}: up to ${v}`);
  }
  const on = FEATURES.filter((f) => f.key in limits && limits[f.key] !== 0).map((f) => f.label);
  const off = FEATURES.filter((f) => !(f.key in limits) || limits[f.key] === 0).map((f) => f.label);
  return { numeric: out, on, off };
}

export const STATUS_META = {
  draft: { label: "Draft", pill: "inactive" },
  sent: { label: "Sent, awaiting signature", pill: "pending" },
  active: { label: "Active", pill: "active" },
  expiring: { label: "Ending soon", pill: "pending" },
  expired: { label: "Term ended", pill: "rejected" },
  not_started: { label: "Starts later", pill: "approved" },
  ended: { label: "Ended", pill: "inactive" },
};

export function statusDetail(row) {
  const d = row?.days_left;
  if (row?.status === "ended") return `Ended ${formatDay(row.term_end)}`;
  if (row?.status === "not_started") return `Starts ${formatDay(row.term_start)}`;
  if (d == null) return "Open-ended";
  if (d < 0) return `Ended ${Math.abs(d)} day${Math.abs(d) === 1 ? "" : "s"} ago`;
  if (d === 0) return "Ends today";
  return `Ends in ${d} day${d === 1 ? "" : "s"}`;
}

export function invoiceStatus(inv, today = new Date().toISOString().slice(0, 10)) {
  const st = (inv.status || "").toUpperCase();
  if (st === "PAID") return { label: "Paid", pill: "active" };
  if (st === "CREDITED") return { label: "Credited", pill: "approved" };
  if (st === "VOID") return { label: "Void", pill: "inactive" };
  if (st === "FAILED") return { label: "Payment failed", pill: "rejected" };
  const overdue = st === "PAST_DUE" || st === "OVERDUE" || (inv.due_date && inv.due_date < today);
  return overdue ? { label: "Overdue", pill: "rejected", red: true } : { label: "Outstanding", pill: "pending" };
}
