// Policy > Leave & Overtime: paid leave per employee category, overtime rules. The standard working day and where overtime starts are on
// Employee Categories ("Working hours come from", Plan C 2026-12-29).
import { Link } from "react-router-dom";
import { AlertTriangle, CalendarDays, Info, Timer } from "lucide-react";
import { EMPLOYEE_CATEGORY_LABELS } from "../../../service/payrollService";
import { getCurrencySymbol } from "../../../utils/currency";
import { DEFAULT_LEAVE_DAYS, OWN_OVERTIME_COUNTRIES, fmtDay, overtimeExample, overtimeMissing, ratePlaces } from "./policyMath";
import { inputClass } from "./policyStyles";
import { Card, CardTitle, FieldError, HelpTip, NumberField, Toggle } from "./policyUi";

function ToggleRow({ title, text, ...toggle }) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <p className="text-[13px] font-semibold text-foreground">{title}</p>
        <p className="text-[11px] text-foreground-muted">{text}</p>
      </div>
      <Toggle label={title} {...toggle} />
    </div>
  );
}

function LeaveRules({ categories, onChange }) {
  return (
    <Card data-testid="leave-rules">
      <CardTitle icon={CalendarDays} help="Switching paid leave off stops new paid leave for that category. Leave already recorded keeps its type and its pay.">Leave rules</CardTitle>
      {categories?.length ? (
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-border text-[11px] text-foreground-muted">
              <th scope="col" className="pb-2 font-semibold">Employee category</th>
              <th scope="col" className="pb-2 text-right font-semibold">Paid leave</th>
            </tr>
          </thead>
          <tbody>
            {categories.map((c) => {
              const name = EMPLOYEE_CATEGORY_LABELS[c.category] || c.category;
              return (
                <tr key={c.category} className="border-b border-border last:border-0">
                  <th scope="row" className="py-2.5 font-semibold text-foreground">{name}</th>
                  <td className="py-2.5">
                    <div className="flex items-center justify-end gap-3">
                      <span className="text-[11px] text-foreground-muted">{c.paidLeaveEligible ? "Allowed" : "Not allowed"}</span>
                      <Toggle label={`Paid leave for ${name}`} checked={c.paidLeaveEligible} onChange={(v) => onChange(c.category, "paidLeaveEligible", v)} />
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : <p className="text-[12px] text-foreground-muted">This policy has no employee categories yet.</p>}
      <p className="mt-3 text-[11px] text-foreground-muted">
        Sick, casual, comp-off and unpaid leave are open to every category.
      </p>
      <div className="mt-3 rounded-[10px] bg-surface-muted px-3 py-2.5 text-[12px] text-foreground">
        <p>
          <strong>Starting yearly days:</strong> paid {DEFAULT_LEAVE_DAYS.paid}, sick {DEFAULT_LEAVE_DAYS.sick}, comp-off {DEFAULT_LEAVE_DAYS.compOff},
          unpaid {DEFAULT_LEAVE_DAYS.unpaid} (unpaid is never limited).
        </p>
        <p className="mt-1 text-[11px] text-foreground-muted">
          Yearly days are set per employee in <Link to="/payroll/leaves" className="font-semibold text-primary underline">Leaves</Link>.
        </p>
      </div>
    </Card>
  );
}

const fmtRate = (n, currency) => Number(n).toLocaleString("en-US", { minimumFractionDigits: ratePlaces(currency), maximumFractionDigits: ratePlaces(currency) });

// One currency's "Overtime payment rate per hour" input: symbol in front, "/ hour" after, the countries it is used for underneath.
function RateRow({ currency, countries, value, error, disabled, onChange }) {
  const id = `ot-rate-${currency}`;
  const symbol = getCurrencySymbol(currency);
  return (
    <div data-testid={id}>
      <label htmlFor={id} className="mb-1.5 block text-[12px] font-semibold text-foreground-muted">
        {currency}{countries.length ? <span className="font-normal"> · {countries.join(", ")}</span> : null}
      </label>
      <div className="flex items-center gap-2">
        <div className="relative">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[13px] text-foreground-muted">{symbol}</span>
          <input id={id} type="text" inputMode="decimal" autoComplete="off" disabled={disabled} placeholder={ratePlaces(currency) ? "0.00" : "0"}
            aria-invalid={!!error} aria-describedby={error ? `${id}-error` : undefined}
            className={inputClass + " !w-40 pl-10 text-right tabular-nums"} value={value ?? ""} onChange={(e) => onChange(e.target.value)} />
        </div>
        <span className="text-[12px] text-foreground-muted">per hour</span>
      </div>
      <div id={`${id}-error`}><FieldError message={error} /></div>
    </div>
  );
}

function OvertimeRules({ rule, currencies, errors, entitled, standardMinutes, onChange, onOpenCategories }) {
  if (!rule) {
    return (
      <Card>
        <CardTitle icon={Timer}>Overtime rules</CardTitle>
        <p className="text-[12px] text-foreground-muted">No overtime rule configured yet.</p>
      </Card>
    );
  }
  const off = !rule.enabled;
  const rates = rule.overtimeHourlyRates || {};
  const rated = (currencies || []).filter((c) => (c.countries || []).length > 0);
  const law = (currencies || []).flatMap((c) => c.lawCountries || []);
  // A rate saved for a currency none of today's countries uses stays visible, so it can be seen and cleared.
  const extra = Object.keys(rates).filter((cur) => !rated.some((c) => c.currency === cur));
  const rows = [...rated.map((c) => ({ currency: c.currency, countries: c.countries })), ...extra.map((cur) => ({ currency: cur, countries: [] }))];
  const missing = overtimeMissing(rule, currencies);
  const first = rows.find((r) => rates[r.currency] && !errors[`otRate:${r.currency}`]);
  const example = first ? overtimeExample({ rate: rates[first.currency], currency: first.currency }) : null;
  const setRate = (currency, value) => onChange({ overtimeHourlyRates: { ...rates, [currency]: value } });
  const ownRules = (entitled || []).map((c) => String(c || "").toUpperCase()).filter((c) => OWN_OVERTIME_COUNTRIES.includes(c));
  const incomeTax = rule.overtimeIncomeTax !== false;
  return (
    <Card>
      <CardTitle icon={Timer}>Overtime rules</CardTitle>
      <div className="space-y-4">
        <ToggleRow title="Enable overtime" text="Pay extra hours as a separate line under Earnings." checked={rule.enabled} onChange={(v) => onChange({ enabled: v })} />
        <ToggleRow title="Approval required" text="Only approved overtime is paid." checked={rule.approvalRequired} disabled={off} onChange={(v) => onChange({ approvalRequired: v })} />
        <NumberField label="Minimum overtime" unit="min" max="1440" disabled={off} value={rule.minimumOvertimeMinutes} error={errors.overtimeMinutes}
          onChange={(v) => onChange({ minimumOvertimeMinutes: v })} help="Extra time shorter than this is not counted at all." />

        <div className="space-y-2 border-t border-border pt-4" data-testid="overtime-threshold">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="text-[11px] font-bold uppercase tracking-wide text-foreground-muted">Overtime starts after</span>
            <strong className="text-[13px] text-foreground" data-testid="overtime-starts-after">
              {rule.thresholdSource === "category_hours" ? "Each category's daily hours" : `Standard working day (${fmtDay(standardMinutes)})`}
            </strong>
            <button type="button" data-testid="overtime-starts-after-change" onClick={onOpenCategories}
              className="text-[12px] font-semibold text-primary underline underline-offset-2">Change it in Employee Categories</button>
            <HelpTip text="It follows Employee Categories › Working hours come from. Countries whose law sets its own overtime hours keep those hours." />
          </div>
          <ToggleRow title="Also count weekly overtime"
            text={rule.thresholdSource === "category_hours"
              ? "Hours above each category's weekly hours (for example 40 h) are overtime too. Hours already counted as daily overtime are never paid twice."
              : "Hours above the standard working day × each category's working days are overtime too. Hours already counted as daily overtime are never paid twice."}
            checked={rule.weeklyOvertimeEnabled === true} disabled={off} onChange={(v) => onChange({ weeklyOvertimeEnabled: v })} />
        </div>

        {/* Bug 3 (2027-01-01): the default for work on a public holiday or weekly off that nobody decided in Day overrides. */}
        <div className="space-y-2 border-t border-border pt-4" data-testid="holiday-work-pay">
          <div className="flex items-center gap-1">
            <h3 className="text-[13px] font-bold text-foreground">Work on a holiday or weekly off</h3>
            <HelpTip text="Hours worked on a public holiday or weekly off are never deducted. Each day can be decided in Attendance › Day overrides; this is the default for days nobody decided. Countries whose law sets a holiday rate (South Africa, UAE) keep that rate." />
          </div>
          <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Work on a holiday or weekly off is paid as">
            {[["normal", "Normal working day", "Nothing extra: the salary already covers it. Only hours past the normal day follow the overtime rule."],
              ["overtime", "Overtime", "Every hour worked that day is overtime at the rate below (still needs approval when Approval required is on, unless chosen in Day overrides)."]].map(([value, label, text]) => {
              const current = (rule.holidayWorkPay === "overtime" && !off) ? "overtime" : "normal";
              return (
                <button key={value} type="button" role="radio" aria-checked={current === value} title={text} data-testid={`holiday-work-pay-${value}`}
                  disabled={value === "overtime" && off} onClick={() => onChange({ holidayWorkPay: value })}
                  className={`rounded-[12px] border px-3 py-2 text-left text-[12px] disabled:opacity-50 ${current === value ? "border-primary bg-primary/10 text-primary" : "border-border text-foreground"}`}>
                  <span className="block font-semibold">{label}</span>
                  <span className="block max-w-[320px] text-[11px] text-foreground-muted">{text}</span>
                </button>
              );
            })}
          </div>
          {off && <p className="text-[11px] text-foreground-muted" data-testid="holiday-work-pay-off">Turn on overtime to pay holiday work as overtime. Until then it is a normal working day.</p>}
        </div>

        <div className="space-y-3 border-t border-border pt-4" data-testid="overtime-rate">
          <div className="flex items-center gap-1">
            <h3 className="text-[13px] font-bold text-foreground">Overtime payment rate per hour</h3>
            <HelpTip text="Your organisation's own amount for each overtime hour, in the currency the employee is paid in. Overtime = approved overtime hours × this rate. Salary, Basic, HRA and DA are not used." />
          </div>
          <p className="text-[11px] text-foreground-muted">
            Overtime is counted for time worked beyond {rule.thresholdSource === "category_hours" ? "each category's expected hours" : "the standard working day"}. It is paid on top of the monthly gross, as its own line under Earnings.
          </p>
          {missing.length > 0 && !off && (
            <p role="status" data-testid="overtime-not-set" className="flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2 text-[12px] text-foreground">
              <AlertTriangle size={14} className="mt-0.5 shrink-0 text-warning" />
              <span><strong>Not set for {missing.join(", ")}:</strong> overtime in {missing.length > 1 ? "these currencies" : "this currency"} is not paid until you enter a rate.</span>
            </p>
          )}
          {rows.length > 0 ? (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {rows.map((r) => (
                <RateRow key={r.currency} currency={r.currency} countries={r.countries} value={rates[r.currency]} disabled={off}
                  error={errors[`otRate:${r.currency}`]} onChange={(v) => setRate(r.currency, v)} />
              ))}
            </div>
          ) : (
            <p className="text-[12px] text-foreground-muted" data-testid="overtime-no-currencies">None of your countries is paid at an organisation overtime rate.</p>
          )}
          {example && !off && (
            <p data-testid="overtime-example" aria-live="polite" className="rounded-[10px] bg-surface-muted px-3 py-2.5 text-[12px] text-foreground">
              <strong>Example:</strong> {example.hours} h approved overtime × {getCurrencySymbol(first.currency)}{fmtRate(example.rate, first.currency)} =
              {" "}<strong>{getCurrencySymbol(first.currency)}{fmtRate(example.amount, first.currency)}</strong> added to Earnings
            </p>
          )}
          {law.length > 0 && (
            <p data-testid="overtime-law-countries" className="flex items-start gap-2 text-[11px] text-foreground-muted">
              <Info size={13} className="mt-0.5 shrink-0 text-info" />
              {law.join(", ")}: overtime is paid at the legal overtime rate set by that country&apos;s law, not at the rate above.
            </p>
          )}
          {!off && (
            <p className="flex items-start gap-2 text-[11px] text-foreground-muted">
              <Info size={13} className="mt-0.5 shrink-0 text-info" />
              Setting a rate can also pay overtime from about the last 120 days that earlier payrolls did not pay.
            </p>
          )}
        </div>

        <div className="space-y-2 border-t border-border pt-4" data-testid="overtime-income-tax">
          <ToggleRow title="Income tax on overtime"
            text={incomeTax
              ? "On: overtime counts for the employee's income tax only (TDS, PAYE, federal and state tax and so on, by country)."
              : "Off: overtime is paid untaxed."}
            checked={incomeTax} disabled={off} onChange={(v) => onChange({ overtimeIncomeTax: v })} />
          <p className="text-[11px] text-foreground-muted">
            Statutory contributions (for example PF, ESI, Professional Tax, National Insurance, Social Security, CPP) never include overtime.
          </p>
          {!off && (
            <p data-testid="overtime-tax-warning" className="flex items-start gap-2 rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2 text-[11px] text-foreground">
              <AlertTriangle size={13} className="mt-0.5 shrink-0 text-warning" />
              In most countries the law treats overtime as wages for income tax and contributions. Leaving it out is your organisation&apos;s decision.
            </p>
          )}
        </div>
        {ownRules.length > 0 && (
          <p data-testid="own-overtime-rules" className="flex items-start gap-2 text-[11px] text-foreground-muted">
            <Info size={13} className="mt-0.5 shrink-0 text-info" />
            {ownRules.join(", ")}: overtime follows that country&apos;s own rules, so these overtime settings do not apply there.
          </p>
        )}
      </div>
    </Card>
  );
}

export default function LeaveOvertimeTab({ view, policy, errors, entitled, onOvertime, onCategory, onOpenCategories }) {
  // With the organization's own value cleared but not saved yet, the server's effective value is still the old one.
  const fallback = policy.standardDayMinutes ? policy.standardDayPackDefaultMinutes : policy.standardDayEffectiveMinutes;
  const standard = view.standardDayMinutes || fallback || 480;
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 items-start">
      <LeaveRules categories={view.employeeCategories} onChange={onCategory} />
      <OvertimeRules rule={view.overtimeRule} currencies={policy.overtimeRateCurrencies} errors={errors} entitled={entitled}
        standardMinutes={standard} onChange={onOvertime} onOpenCategories={onOpenCategories} />
    </div>
  );
}
