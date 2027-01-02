// Overtime for one Bulk run: on / off, how many minutes a day, and the policy rule that prices it. The rate and base are read-only here.
import { Clock } from "lucide-react";
import { Toggle } from "../PayrollPolicy/policyUi";
import { formatMinutes } from "./overtimeView";
import { DAY_RESULT_LABELS, categoryName, overtimeRateText, thresholdText } from "./attendancePreview";

const label = "text-[10px] font-bold uppercase tracking-widest text-foreground-muted";

function Note({ tone = "muted", children, testId }) {
  const tones = { muted: "border-border bg-background", warning: "border-warning/30 bg-warning/10" };
  return <p data-testid={testId} className={`rounded-[10px] border px-3 py-2 text-[12px] text-foreground ${tones[tone]}`}>{children}</p>;
}

export default function OvertimeCard({ view, loading, failed, asked, hasTimes, enabled, onEnabled, minutes, onMinutes, onReview, onOpenPolicy }) {
  const policyLink = <button type="button" onClick={onOpenPolicy} className="font-semibold text-primary underline">Change in Policy</button>;
  const on = view.state === "on";
  return (
    <section aria-label="Overtime" data-testid="overtime-card" className="mb-4 rounded-[14px] border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Clock size={16} className="text-foreground-muted" />
          <h4 className="text-[14px] font-bold text-foreground">Overtime</h4>
          <span className="text-[12px] text-foreground-muted">Extra pay on its own payslip line. Basic and HRA do not change.</span>
        </div>
        <div className="flex items-center gap-4">
          <button type="button" onClick={onReview} data-testid="overtime-review-open" className="text-[12px] font-semibold text-primary">Review overtime</button>
          {on && (
            <span className="flex items-center gap-2 text-[12px] font-semibold text-foreground">
              Enable OT
              <Toggle checked={enabled} onChange={onEnabled} label="Enable overtime for this run" />
            </span>
          )}
        </div>
      </div>

      <div className="mt-3 space-y-3">
        {!asked && <Note>Select employees to see their overtime rule.</Note>}
        {loading && <Note>Checking the overtime rule…</Note>}
        {failed && <Note tone="warning">The overtime rule could not be loaded. Attendance can still be saved; overtime then follows Payroll Policy.</Note>}
        {view.state === "off" && <Note testId="overtime-off">Overtime is off in Payroll Policy, so extra hours are recorded but not paid. {policyLink}</Note>}
        {view.missing.map((m) => (
          <Note key={m.country} tone="warning" testId="overtime-not-configured">
            Overtime is on, but no rate or day/week counting is set for {m.country || "this country"}, so it is not paid. {policyLink}
          </Note>
        ))}
        {view.dayResults?.filter((c) => c.result !== "full").map((c) => (
          <Note key={c.category} tone="warning" testId="day-result-note">
            {formatMinutes(view.workedMinutes ?? 0)} worked: {DAY_RESULT_LABELS[c.result].toLowerCase()} for {categoryName(c.category)}
            {c.result === "half" ? " (half a day unpaid)" : " (the whole day unpaid)"}. {c.rule}. An admin can change a day in Attendance › Summary › Day overrides.
          </Note>
        ))}
        {view.managed.length > 0 && (
          <Note testId="overtime-managed">{view.managed.join(", ")}: overtime follows this country{"'"}s own rules. The settings here do not change it.</Note>
        )}

        {on && (
          <>
            {enabled ? (
              <div className="flex flex-wrap items-end gap-x-6 gap-y-3">
                <div>
                  <label htmlFor="bulk-ot-minutes" className={`mb-1.5 block ${label}`}>OT minutes per day</label>
                  <div className="flex items-center gap-2">
                    <input id="bulk-ot-minutes" data-testid="overtime-minutes" type="number" min="0" max={view.suggested} step="1" disabled={!hasTimes || !view.suggested}
                      value={hasTimes ? view.counted : ""} placeholder="—"
                      onChange={(e) => onMinutes(e.target.value === "" ? 0 : Math.max(0, Math.round(Number(e.target.value) || 0)))}
                      className="w-24 rounded-[12px] border border-border bg-background px-3 py-2 text-[13px] font-bold text-foreground focus:border-primary focus:outline-none disabled:opacity-60" />
                    {minutes !== null && view.counted < view.suggested && (
                      <button type="button" onClick={() => onMinutes(null)} className="text-[12px] font-semibold text-primary">Use {view.suggested}</button>
                    )}
                  </div>
                </div>
                <p className="max-w-md pb-2 text-[12px] text-foreground-muted" data-testid="overtime-suggestion">
                  {!hasTimes ? "Enter clock in and clock out to see the extra time."
                    : view.suggested ? `${formatMinutes(view.suggested)} worked above ${view.startsAfter}. You can lower it, but not go above the time worked.`
                    : `No time worked above ${view.startsAfter}.`}
                </p>
              </div>
            ) : (
              <Note testId="overtime-run-off">Overtime is off for this run. These days are saved with no overtime, whatever hours are worked.</Note>
            )}
            {enabled && view.belowMinimum && (
              <Note tone="warning" testId="overtime-below-minimum">{formatMinutes(view.counted)} is below the policy minimum of {formatMinutes(view.rules[0].minimumMinutes)}, so it is not paid.</Note>
            )}
            {view.rules.map((r, i) => (
              <dl key={i} className="flex flex-wrap gap-x-6 gap-y-2 text-[12px] text-foreground" data-testid="overtime-rule">
                {view.rules.length > 1 && <div><dt className={label}>Applies to</dt><dd className="font-semibold">{r.countries.join(", ") || "All"}</dd></div>}
                <div><dt className={label}>Rate</dt><dd className="font-semibold">{overtimeRateText(r)}</dd></div>
                <div>
                  <dt className={label}>Counted</dt>
                  <dd className="font-semibold">
                    {[r.dailyThresholdMinutes != null && `per day above ${thresholdText(r)}`, r.weeklyThresholdMinutes != null && `per week above ${formatMinutes(r.weeklyThresholdMinutes)}`].filter(Boolean).join(" and ")}
                  </dd>
                </div>
                <div><dt className={label}>Approval</dt><dd className="font-semibold">{r.approvalRequired ? "Needed before it is paid" : "Not needed"}</dd></div>
                {i === 0 && <div className="self-end">{policyLink}</div>}
              </dl>
            ))}
          </>
        )}
      </div>
    </section>
  );
}
