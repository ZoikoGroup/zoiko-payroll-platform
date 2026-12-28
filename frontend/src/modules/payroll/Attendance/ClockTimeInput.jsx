import { useState } from "react";
import { parseClockText, toClock12 } from "./attendanceTime";

// One clock time = a typed 12-hour "hh:mm" box + ONE AM/PM selector. It
// replaces the browser's own time picker, whose hidden AM/PM part (shown as
// "--" on 12-hour computers) left the time empty and disagreed with the
// separate selector. Typing 19:00 or 7pm also sets the selector to PM.
//
// `time` / `period` are what the form stores; onTime receives a 12-hour
// "hh:mm", or "" while the box is empty or not a valid time.
export default function ClockTimeInput({ time, period, onTime, onPeriod, label, compact = false }) {
  const shown = toClock12(time, period);
  // The text being typed; null = not editing, show the stored time.
  const [draft, setDraft] = useState(null);
  const text = draft ?? (shown?.time || "");
  const invalid = draft !== null && draft.trim() !== "" && !parseClockText(draft);
  const selectPeriod = shown?.period || period || "AM";

  const handleText = (value) => {
    setDraft(value);
    if (!value.trim()) { onTime(""); return; }
    const parsed = parseClockText(value);
    if (!parsed) { onTime(""); return; }
    onTime(parsed.time);
    if (parsed.period && parsed.period !== selectPeriod) onPeriod(parsed.period);
  };

  const handlePeriod = (value) => {
    // A stored 24-hour time (19:00) ignores AM/PM, so store the 12-hour form with the new choice.
    if (shown && shown.time !== time) onTime(shown.time);
    onPeriod(value);
  };

  const box = compact
    ? "w-[4.5rem] rounded-[10px] px-2 py-1 text-[12px]"
    : "flex-1 min-w-0 rounded-[12px] px-3.5 py-2.5 text-[13px]";
  const select = compact
    ? "w-14 rounded-[10px] px-1 py-1 text-[12px]"
    : "w-16 rounded-[12px] px-1 py-2.5 text-[13px]";

  return (
    <div className="flex gap-1">
      <input
        type="text"
        inputMode="numeric"
        placeholder="hh:mm"
        aria-label={label ? `${label} time (hh:mm)` : "Time (hh:mm)"}
        aria-invalid={invalid || undefined}
        title={invalid ? "Enter a time as hh:mm, e.g. 09:00" : undefined}
        value={text}
        onChange={(e) => handleText(e.target.value)}
        onBlur={() => { if (!invalid) setDraft(null); }}
        className={`${box} border bg-background text-foreground focus:outline-none focus:ring-2 transition-all duration-200 ${
          invalid ? "border-error focus:border-error focus:ring-error/20" : "border-border focus:border-primary focus:ring-primary/20"}`}
      />
      <select
        value={selectPeriod}
        onChange={(e) => handlePeriod(e.target.value)}
        aria-label={label ? `${label} AM or PM` : "AM or PM"}
        className={`${select} border border-border bg-background font-semibold text-foreground-muted focus:outline-none focus:border-primary transition-all duration-200`}
      >
        <option value="AM">AM</option>
        <option value="PM">PM</option>
      </select>
    </div>
  );
}
