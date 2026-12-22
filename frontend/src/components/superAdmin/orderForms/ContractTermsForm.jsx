import { AlertTriangle, Info } from "lucide-react";
import {
  COMMON_CURRENCIES, FEATURES, FREQUENCIES, NUMERIC_LIMITS, addYears, money, priceEquivalents,
} from "./orderFormTerms";

const inputCls = "mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground "
  + "focus:outline-none focus:ring-2 focus:ring-primary/30 disabled:opacity-60";
const labelCls = "text-xs font-medium text-foreground-secondary";

function FieldError({ message }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] text-error">{message}</p>;
}

function Section({ title, subtitle, children }) {
  return (
    <section className="rounded-xl border border-border bg-background/40 p-4">
      <h3 className="text-sm font-semibold text-foreground">{title}</h3>
      {subtitle && <p className="mt-0.5 text-xs text-foreground-muted">{subtitle}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

// The structured contract terms (shared by record / amend / renew). Fully
// controlled: `value` is the state from orderFormTerms.emptyTerms() /
// termsFromOrderForm(); every edit calls onChange(nextState).
export default function ContractTermsForm({ value, onChange, errors = {}, warnings = [], lockStart = false }) {
  const set = (patch) => onChange({ ...value, ...patch });
  const setLimit = (key, patch) => onChange({ ...value, limits: { ...value.limits, [key]: { ...value.limits[key], ...patch } } });
  const setFeature = (key, on) => onChange({ ...value, features: { ...value.features, [key]: on } });
  const equivalents = priceEquivalents(value.amount, value.frequency, value.term_start, value.open_ended ? null : value.term_end);
  const currencies = COMMON_CURRENCIES.includes(value.currency) ? COMMON_CURRENCIES : [value.currency, ...COMMON_CURRENCIES];

  return (
    <div className="space-y-4">
      <Section title="Contract" subtitle="The contract ID is the ZP-OF number Zoiko issues automatically. Add the customer's own reference only if they have one.">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block sm:col-span-2">
            <span className={labelCls}>Customer&apos;s own reference (optional)</span>
            <input
              type="text"
              value={value.contract_reference}
              onChange={(e) => set({ contract_reference: e.target.value })}
              maxLength={100}
              placeholder="Their PO or contract number, if they have one"
              className={inputCls}
              aria-invalid={Boolean(errors.contract_reference)}
            />
            <FieldError message={errors.contract_reference} />
          </label>
          <label className="block">
            <span className={labelCls}>Term start *</span>
            <input
              type="date"
              value={value.term_start}
              disabled={lockStart}
              onChange={(e) => set({ term_start: e.target.value })}
              className={inputCls}
            />
            <FieldError message={errors.term_start} />
          </label>
          <div className="block">
            <label className={labelCls} htmlFor="contract-term-end">Term end {value.open_ended ? "" : "*"}</label>
            <input
              id="contract-term-end"
              type="date"
              value={value.open_ended ? "" : value.term_end}
              disabled={value.open_ended}
              min={value.term_start || undefined}
              onChange={(e) => set({ term_end: e.target.value })}
              className={inputCls}
            />
            <FieldError message={errors.term_end} />
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              {[1, 2, 3].map((years) => (
                <button
                  key={years}
                  type="button"
                  onClick={() => set({ open_ended: false, term_end: addYears(value.term_start, years) })}
                  className="rounded-full border border-border px-2.5 py-0.5 text-[11px] text-foreground-secondary hover:bg-surface-muted"
                >
                  {years} year{years > 1 ? "s" : ""}
                </button>
              ))}
              <label className="ml-1 inline-flex items-center gap-1.5 text-[11px] text-foreground-secondary">
                <input
                  type="checkbox"
                  checked={value.open_ended}
                  onChange={(e) => set({ open_ended: e.target.checked })}
                />
                Open-ended
              </label>
            </div>
          </div>
        </div>
      </Section>

      <Section title="What the contract includes" subtitle="Anything switched off here is not available to the organization.">
        <div className="space-y-3">
          {NUMERIC_LIMITS.map(({ key, label, help, allowOff }) => {
            const l = value.limits[key];
            return (
              <div key={key} className="grid gap-2 sm:grid-cols-[1fr_auto_7rem] sm:items-center">
                <div>
                  <p className="text-sm font-medium text-foreground">{label}</p>
                  <p className="text-[11px] text-foreground-muted">{help}</p>
                </div>
                <select
                  value={l.mode}
                  onChange={(e) => setLimit(key, { mode: e.target.value, value: e.target.value === "limit" ? (l.value || "1") : l.value })}
                  aria-label={`${label}: how much`}
                  className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-sm text-foreground"
                >
                  <option value="limit">Up to</option>
                  <option value="unlimited">Unlimited</option>
                  {allowOff && <option value="off">Not included</option>}
                </select>
                <input
                  type="number"
                  min={1}
                  step={1}
                  value={l.mode === "limit" ? l.value : ""}
                  disabled={l.mode !== "limit"}
                  onChange={(e) => setLimit(key, { value: e.target.value })}
                  aria-label={`${label}: limit`}
                  className="rounded-lg border border-border bg-surface px-2.5 py-1.5 text-sm text-foreground disabled:opacity-50"
                />
                {errors[key] && <p className="text-[11px] text-error sm:col-span-3">{errors[key]}</p>}
              </div>
            );
          })}
          <div className="grid gap-2 border-t border-border-light pt-3 sm:grid-cols-2">
            {FEATURES.map(({ key, label, help }) => (
              <label
                key={key}
                className={`flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2 transition ${value.features[key] ? "border-primary/40 bg-primary/5" : "border-border"}`}
              >
                <input
                  type="checkbox"
                  checked={Boolean(value.features[key])}
                  onChange={(e) => setFeature(key, e.target.checked)}
                  className="mt-0.5"
                />
                <span>
                  <span className="block text-sm font-medium text-foreground">{label}</span>
                  <span className="block text-[11px] text-foreground-muted">{help}</span>
                </span>
              </label>
            ))}
          </div>
          {Object.keys(value.extra_limits || {}).length > 0 && (
            <p className="flex items-start gap-1.5 text-[11px] text-foreground-muted">
              <Info size={12} className="mt-0.5 shrink-0" />
              Also kept unchanged from the contract: {Object.keys(value.extra_limits).join(", ")}.
            </p>
          )}
        </div>
      </Section>

      <Section title="Price" subtitle="What the customer pays Zoiko under this contract. Used for the order form PDF, invoices and MRR.">
        <div className="grid gap-3 sm:grid-cols-[1fr_8rem_12rem]">
          <label className="block">
            <span className={labelCls}>Amount</span>
            <input
              type="number"
              min={0}
              step="0.01"
              value={value.amount}
              onChange={(e) => set({ amount: e.target.value })}
              disabled={value.complimentary}
              placeholder="e.g. 100000"
              className={inputCls}
            />
            <FieldError message={errors.amount} />
          </label>
          <label className="block">
            <span className={labelCls}>Currency</span>
            <select value={value.currency} onChange={(e) => set({ currency: e.target.value })} className={inputCls}>
              {currencies.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </label>
          <label className="block">
            <span className={labelCls}>Billed</span>
            <select value={value.frequency} onChange={(e) => set({ frequency: e.target.value })} className={inputCls}>
              {FREQUENCIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </label>
        </div>
        <label className="mt-3 flex items-center gap-2 text-sm text-foreground-secondary">
          <input type="checkbox" checked={value.complimentary} onChange={(e) => set({ complimentary: e.target.checked })}
                 className="h-4 w-4 rounded border-border" />
          Complimentary (no charge)
        </label>
        {value.complimentary && (
          <label className="mt-2 block">
            <span className={labelCls}>Reason (required)</span>
            <input value={value.complimentary_reason} maxLength={200} onChange={(e) => set({ complimentary_reason: e.target.value })}
                   placeholder="e.g. Pilot approved by the CEO until 31 Mar" className={inputCls} />
            <FieldError message={errors.complimentary_reason} />
          </label>
        )}
        {equivalents.monthly != null && (
          <p className="mt-2 text-xs text-foreground-muted">
            ≈ <span className="font-semibold text-foreground">{money(equivalents.monthly, value.currency)}</span> per month
            {" · "}
            <span className="font-semibold text-foreground">{money(equivalents.annual, value.currency)}</span> per year
          </p>
        )}
        {value.frequency === "one_time" && value.open_ended && value.amount !== "" && (
          <p className="mt-2 text-xs text-foreground-muted">A one-time fee on an open-ended contract has no monthly equivalent, so it is not counted in MRR.</p>
        )}
      </Section>

      {warnings.length > 0 && (
        <div className="space-y-1.5 rounded-lg border border-warning/30 bg-warning-light px-3.5 py-3">
          {warnings.map((w) => (
            <p key={w} className="flex items-start gap-2 text-xs text-warning">
              <AlertTriangle size={13} className="mt-0.5 shrink-0" />
              {w}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}
