import { Check, Globe2 } from "lucide-react";
import CountryFlag from "../../../components/jurisdiction/CountryFlag";

const countLabel = (n) => (n == null ? "" : ` · ${n} employee${n === 1 ? "" : "s"}`);

// Which country /payroll/reports shows. One payroll country: a plain line
// (nothing to choose). Several: "All countries" plus one chip per country —
// `selected` is a country code or "ALL".
export default function ReportCountrySelector({ countries, selected, onSelect }) {
  if (countries.length <= 1) {
    const c = countries[0];
    if (!c) return null;
    return (
      <p className="flex items-center gap-2 text-[13px] font-semibold text-foreground" data-testid="report-countries">
        <CountryFlag code={c.code} name={c.name} size="sm" decorative />
        {c.name}
        <span className="font-medium text-foreground-muted">{c.currency ? `· ${c.currency}` : ""}{countLabel(c.employeeCount)}</span>
      </p>
    );
  }
  const total = countries.reduce((sum, c) => sum + (c.employeeCount || 0), 0);
  const chip = (active) => `inline-flex items-center gap-2 rounded-[12px] border px-3 py-2 text-[13px] font-semibold transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 ${
    active ? "border-primary bg-primary/5 text-primary" : "border-border bg-surface text-foreground-secondary hover:border-primary/50 hover:text-foreground"
  }`;
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label="Reporting country" data-testid="report-countries">
      <button type="button" aria-pressed={selected === "ALL"} onClick={() => onSelect("ALL")} className={chip(selected === "ALL")}>
        <Globe2 size={15} aria-hidden="true" /> All {countries.length} countries
        <span className="font-medium text-foreground-muted">{countLabel(total)}</span>
      </button>
      {countries.map((c) => {
        const active = c.code === selected;
        return (
          <button key={c.code} type="button" aria-pressed={active} onClick={() => onSelect(c.code)}
            data-testid={`report-country-${c.code}`} className={chip(active)}>
            <CountryFlag code={c.code} name={c.name} size="sm" decorative />
            {c.name}
            <span className="font-medium text-foreground-muted">{c.currency ? `· ${c.currency}` : ""}{countLabel(c.employeeCount)}</span>
            {c.isPrimary && <span className="rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-bold uppercase text-primary">Primary</span>}
            {active && <Check size={14} aria-hidden="true" />}
          </button>
        );
      })}
    </div>
  );
}
