import { useState } from "react";
import { MONTH_NAMES, formatLongDate, toIsoDate } from "./pasDates";
import { inputCls } from "./ui";

// A date entered as day + month NAME + year, so 1 December can never be read as 12 January. Emits YYYY-MM-DD, or "" while incomplete.
function partsOf(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  return m ? { y: m[1], m: String(+m[2]), d: String(+m[3]) } : { y: "", m: "", d: "" };
}

export default function PasDateInput({ id, value, onChange, required = false }) {
  const [parts, setParts] = useState(() => partsOf(value));
  function update(next) {
    setParts(next);
    onChange(toIsoDate(Number(next.y), Number(next.m), Number(next.d)) || "");
  }
  const iso = toIsoDate(Number(parts.y), Number(parts.m), Number(parts.d));
  const incomplete = parts.d || parts.m || parts.y;
  return (
    <div>
      <div className="flex gap-2" role="group" aria-label="Date">
        <select id={id} className={`${inputCls} w-[72px]`} aria-label="Day" value={parts.d} required={required} onChange={(e) => update({ ...parts, d: e.target.value })}>
          <option value="">Day</option>
          {Array.from({ length: 31 }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
        </select>
        <select className={inputCls} aria-label="Month" value={parts.m} required={required} onChange={(e) => update({ ...parts, m: e.target.value })}>
          <option value="">Month</option>
          {MONTH_NAMES.map((n, i) => <option key={n} value={i + 1}>{n}</option>)}
        </select>
        <input className={`${inputCls} w-[84px]`} inputMode="numeric" maxLength={4} placeholder="Year" aria-label="Year" value={parts.y} required={required}
          onChange={(e) => update({ ...parts, y: e.target.value.replace(/\D/g, "") })} />
      </div>
      <p className="mt-1 text-[11px] text-foreground-muted" aria-live="polite">
        {iso ? formatLongDate(iso) : incomplete ? "Choose a real day, month and a 4-digit year." : " "}
      </p>
    </div>
  );
}
