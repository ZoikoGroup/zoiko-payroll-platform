import { useState } from "react";
import { PERIOD_CHIPS, chipForRange, daysBetween, presetRange } from "./periodPresets";

// Period chips + live summary (summary={null} leaves the figures out). Controlled: `range` {start,end}; onChange(range). From / To inputs show only while Custom is selected.
export default function PeriodSelector({ range, onChange, payPeriods = [], summary, maxDate = null, testId = "period-selector" }) {
  const [customOpen, setCustomOpen] = useState(false); // Custom clicked: stays selected even while the range still equals a preset
  const matched = range.start && range.end ? chipForRange(range, new Date(), payPeriods, maxDate) : "custom";
  const active = customOpen ? "custom" : matched;

  const pick = (id) => {
    if (id === "custom") { setCustomOpen(true); return; }
    setCustomOpen(false);
    const r0 = presetRange(id, new Date(), payPeriods);
    const r = r0 && maxDate && r0.end > maxDate ? { start: r0.start > maxDate ? maxDate : r0.start, end: maxDate } : r0;
    if (r) onChange(r);
  };

  return (
    <div className="space-y-3" data-testid={testId}>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Attendance period">
        {PERIOD_CHIPS.map((c) => (
          <button key={c.id} type="button" onClick={() => pick(c.id)} data-testid={`period-chip-${c.id}`}
            className={`rounded-full border px-3 py-1.5 text-[12px] font-semibold transition-all ${active === c.id ? "border-primary bg-primary/10 text-primary" : "border-border text-foreground-muted hover:text-foreground"}`}>
            {c.label}
          </button>
        ))}
      </div>
      {active === "custom" && <CustomRangeInputs range={range} maxDate={maxDate} onChange={(r) => { setCustomOpen(true); onChange(r); }} />}
      {summary !== null && <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="period-summary">
        <Stat label="Period" value={range.start && range.end ? `${daysBetween(range.start, range.end)} days` : "–"} sub={`${range.start} → ${range.end}`} />
        <Stat label="Employees" value={summary?.employees ?? "–"} />
        <Stat label="Present days" value={summary?.present ?? "–"} />
        <Stat label="Absent / leave days" value={summary ? `${summary.absent} / ${summary.leave}` : "–"} />
      </div>}
    </div>
  );
}

const MIN_DATE = "2000-01-01"; // a half-typed year ("0002-12-01") is a valid date to the browser; never load it

// Keeps what is being typed as a draft and applies it only once From / To form a valid range.
function CustomRangeInputs({ range, maxDate, onChange }) {
  const [draft, setDraft] = useState({ start: range.start || "", end: range.end || "" });
  const reversed = Boolean(draft.start && draft.end && draft.start > draft.end);
  const update = (key, value) => {
    const next = { ...draft, [key]: maxDate && value > maxDate ? maxDate : value };
    setDraft(next);
    if (next.start >= MIN_DATE && next.end >= MIN_DATE && next.start <= next.end) onChange(next);
  };
  return (
    <div className="flex flex-wrap items-end gap-3" data-testid="period-custom-range">
      {[["start", "From"], ["end", "To"]].map(([key, label]) => (
        <label key={key} className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">
          {label}
          <input type="date" min={MIN_DATE} max={maxDate || undefined} value={draft[key]} onChange={(e) => update(key, e.target.value)} data-testid={`period-custom-${key}`}
            className="mt-1 block rounded-[12px] border border-border bg-background px-3 py-2 text-[13px] font-normal text-foreground focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/20" />
        </label>
      ))}
      {reversed && <p role="alert" className="pb-2 text-[12px] font-medium text-error">From must be on or before To.</p>}
    </div>
  );
}

function Stat({ label, value, sub }) {
  return (
    <div className="rounded-[12px] border border-border bg-background p-3 text-center">
      <p className="text-[11px] font-bold uppercase tracking-widest text-foreground-muted">{label}</p>
      <p className="text-[18px] font-bold text-foreground">{value}</p>
      {sub && <p className="text-[10px] text-foreground-muted">{sub}</p>}
    </div>
  );
}
