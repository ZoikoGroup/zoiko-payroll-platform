import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { PERIOD_CHIPS, chipForRange, daysBetween, monthGrid, nextSelection, parseYmd, presetRange } from "./periodPresets";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const HEAT = ["bg-surface-muted", "bg-primary/10", "bg-primary/25", "bg-primary/45", "bg-primary/70 text-white"];

// Chips + month calendar (range selection) + coverage heatmap tint + live summary. Controlled: `range` {start,end}; onChange(range).
// mode "range" (default): chips + two-click range. mode "day": a single date (Overview). showChips / showSummary hide those parts (Bulk keeps its own
// start/end fields but uses this same calendar).
export default function PeriodSelector({ range, onChange, coverage = {}, totalEmployees = 0, payPeriods = [], summary, maxDate = null, mode = "range", showChips = true, showSummary = true, testId = "period-selector" }) {
  const [view, setView] = useState(() => { const d = range.start ? parseYmd(range.start) : new Date(); return { y: d.getFullYear(), m: d.getMonth() }; });
  const [selecting, setSelecting] = useState(null);
  const active = range.start && range.end ? chipForRange(range, new Date(), payPeriods, maxDate) : "custom";
  const weeks = useMemo(() => monthGrid(view.y, view.m), [view]);
  const shown = selecting && !selecting.end ? { start: selecting.start, end: selecting.start } : range;

  const pick = (id) => {
    if (id === "custom") { setSelecting({ start: range.start, end: null }); return; }
    const r0 = presetRange(id, new Date(), payPeriods);
    const r = r0 && maxDate && r0.end > maxDate ? { start: r0.start > maxDate ? maxDate : r0.start, end: maxDate } : r0;
    if (r) { setSelecting(null); onChange(r); const d = parseYmd(r.start); setView({ y: d.getFullYear(), m: d.getMonth() }); }
  };
  const click = (date) => {
    if (maxDate && date > maxDate) return;
    if (mode === "day") { onChange({ start: date, end: date }); return; }
    const sel = nextSelection(selecting, date);
    setSelecting(sel);
    if (sel.end) onChange({ start: sel.start, end: sel.end });
  };
  const step = (n) => setView((v) => { const d = new Date(v.y, v.m + n, 1); return { y: d.getFullYear(), m: d.getMonth() }; });

  return (
    <div className="space-y-3" data-testid={testId}>
      {showChips && mode === "range" && <div className="flex flex-wrap gap-1.5" role="group" aria-label="Attendance period">
        {PERIOD_CHIPS.map((c) => (
          <button key={c.id} type="button" onClick={() => pick(c.id)} data-testid={`period-chip-${c.id}`}
            className={`rounded-full border px-3 py-1.5 text-[12px] font-semibold transition-all ${active === c.id ? "border-primary bg-primary/10 text-primary" : "border-border text-foreground-muted hover:text-foreground"}`}>
            {c.label}
          </button>
        ))}
      </div>}
      <div className={showSummary ? "grid gap-4 md:grid-cols-[auto_1fr]" : ""}>
        <div className="w-fit rounded-[14px] border border-border bg-surface p-3" data-testid="period-calendar">
          <div className="mb-2 flex items-center justify-between">
            <button type="button" aria-label="Previous month" onClick={() => step(-1)} className="rounded p-1 hover:bg-surface-muted"><ChevronLeft size={16} /></button>
            <p className="text-[13px] font-bold text-foreground">{MONTHS[view.m]} {view.y}</p>
            <button type="button" aria-label="Next month" onClick={() => step(1)} className="rounded p-1 hover:bg-surface-muted"><ChevronRight size={16} /></button>
          </div>
          <div className="grid grid-cols-7 gap-1 text-center text-[10px] font-bold uppercase text-foreground-muted">
            {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => <span key={d}>{d}</span>)}
          </div>
          <div className="mt-1 grid grid-cols-7 gap-1">
            {weeks.flat().map((c) => {
              const inRange = c.date >= shown.start && c.date <= shown.end;
              const edge = c.date === shown.start || c.date === shown.end;
              const cov = coverage[c.date];
              return (
                <button key={c.date} type="button" disabled={Boolean(maxDate && c.date > maxDate)} onClick={() => click(c.date)} data-date={c.date}
                  title={cov ? `${cov.count} of ${totalEmployees} employees recorded` : "No attendance recorded"}
                  className={`h-8 w-8 rounded-[8px] text-[12px] font-medium disabled:cursor-not-allowed disabled:opacity-30 ${HEAT[cov?.level || 0]} ${c.inMonth ? "text-foreground" : "opacity-40"} ${inRange ? "ring-1 ring-primary" : ""} ${edge ? "!bg-primary !text-white" : ""}`}>
                  {Number(c.date.slice(8))}
                </button>
              );
            })}
          </div>
          <div className="mt-2 flex items-center gap-1 text-[10px] text-foreground-muted">
            Coverage {HEAT.map((h, i) => <span key={i} className={`h-3 w-3 rounded-sm ${h}`} />)}
          </div>
        </div>
        {showSummary && <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 content-start" data-testid="period-summary">
          <Stat label="Period" value={range.start && range.end ? `${daysBetween(range.start, range.end)} days` : "–"} sub={`${range.start} → ${range.end}`} />
          <Stat label="Employees" value={summary?.employees ?? "–"} />
          <Stat label="Present days" value={summary?.present ?? "–"} />
          <Stat label="Absent / leave days" value={summary ? `${summary.absent} / ${summary.leave}` : "–"} />
        </div>}
      </div>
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
