// One themed tooltip for recharts. recharts' own default tooltip has fixed light colours and ignores
// the app's light/dark tokens (QA 2026-12-15: solid light boxes on the dark Payslips dashboard). Pass it as
// <Tooltip content={<ChartTooltip />} /> so the colours come from the same surface/border/foreground tokens as the cards.

export default function ChartTooltip({ active, payload, label, formatter }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-surface-muted px-3 py-2 text-xs shadow-lg">
      {label != null && label !== "" && <p className="mb-1 font-semibold text-foreground-muted">{label}</p>}
      {payload.map((p) => {
        const colour = p.color || p.fill || p.payload?.fill;
        const value = formatter ? formatter(p.value, p.name, p) : (typeof p.value === "number" ? p.value.toLocaleString() : p.value);
        return (
          <p key={p.dataKey || p.name} className="flex items-center gap-1.5 text-foreground">
            <span className="inline-block h-2 w-2 rounded-full" style={{ background: colour }} />
            {p.name}: <span className="font-semibold">{value}</span>
          </p>
        );
      })}
    </div>
  );
}
