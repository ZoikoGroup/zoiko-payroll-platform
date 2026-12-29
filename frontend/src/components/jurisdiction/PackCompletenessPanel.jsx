import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, CircleAlert, CheckCircle2 } from "lucide-react";
import { getPackCompleteness, getPackWindows } from "../../service/superAdminService";

// Super Admin > Compliance > Pack Health page (moved off the landing page 2026-12-29): read-only "Pack completeness". For one country it lists the statutory content payroll still
// needs from the pack (each item says where it is entered and by whom), the Active packs that end before 2027-01-31 (so the next
// year's pack can be prepared) and, for the UAE, rate rows whose value looks like a percentage stored where a fraction belongs.
// Platform content only: no organization, employee or worker data. Changes nothing.

// Every country the engine gates on pack content (backend readiness._gated_countries()), plus Australia, whose pack has its own
// content check (PAYG withholding bands, readiness au.pack.payg_bands). Other countries have only the year-end pack window check,
// which the "Pack windows" list below already shows for every country.
const COUNTRIES = [
  { code: "AE", name: "United Arab Emirates" }, { code: "AU", name: "Australia" }, { code: "BE", name: "Belgium" },
  { code: "BR", name: "Brazil" },
  { code: "CH", name: "Switzerland" }, { code: "ES", name: "Spain" }, { code: "FR", name: "France" },
  { code: "HK", name: "Hong Kong" }, { code: "IE", name: "Ireland" }, { code: "IT", name: "Italy" },
  { code: "JP", name: "Japan" }, { code: "MX", name: "Mexico" }, { code: "MY", name: "Malaysia" },
  { code: "NL", name: "Netherlands" }, { code: "NZ", name: "New Zealand" }, { code: "PL", name: "Poland" },
  { code: "SA", name: "Saudi Arabia" }, { code: "SE", name: "Sweden" }, { code: "SG", name: "Singapore" },
  { code: "ZA", name: "South Africa" },
];

function Box({ tone, title, children }) {
  const cls = tone === "ok" ? "border-primary/30 bg-primary/10 text-primary" : "border-warning/30 bg-warning/10 text-warning";
  return (
    <div className={`rounded-lg border px-3 py-2.5 text-xs ${cls}`}>
      <p className="flex items-center gap-1.5 font-semibold">
        {tone === "ok" ? <CheckCircle2 size={13} aria-hidden="true" /> : <CircleAlert size={13} aria-hidden="true" />} {title}
      </p>
      {children ? <div className="mt-1.5 text-foreground">{children}</div> : null}
    </div>
  );
}

export default function PackCompletenessPanel() {
  const [country, setCountry] = useState("FR");
  const [data, setData] = useState(null);
  const [windows, setWindows] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    getPackWindows()
      .then((d) => { if (!cancelled) setWindows(d); })
      .catch((e) => { if (!cancelled) setError(e.message || "Could not load pack windows."); });
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    getPackCompleteness(country)
      .then((d) => { if (!cancelled) { setData(d); setError(null); } })
      .catch((e) => { if (!cancelled) setError(e.message || "Could not load pack completeness."); });
    return () => { cancelled = true; };
  }, [country]);

  const current = data && data.country === country ? data : null;
  const urgent = (windows?.packs || []).filter((w) => w.status !== "OK" && w.status !== "NO_END_DATE");

  return (
    <section className="mb-4 rounded-xl border border-border bg-surface p-4" aria-label="Pack completeness">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-foreground">Pack completeness</h2>
        <label className="text-xs text-foreground-muted">
          Country{" "}
          <select className="ml-1 rounded-md border border-border bg-surface px-2 py-1 text-xs text-foreground" value={country}
            onChange={(e) => setCountry(e.target.value)} aria-label="Country">
            {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
          </select>
        </label>
      </div>
      <p className="mt-1 text-[11px] text-foreground-muted">
        Only countries whose payroll needs specific content from the pack are listed. Every country's year-end window is in
        "Pack windows" below.
      </p>
      {error ? <p className="mt-2 text-xs text-error">{error}</p> : null}
      <div className="mt-3 space-y-2">
        {!current ? <p className="text-xs text-foreground-muted">Checking…</p> : current.complete ? (
          <Box tone="ok" title={`${country}: the pack has everything payroll needs from it.`} />
        ) : (
          <Box tone="warn" title={`${country}: ${current.missing.length} item(s) still missing from the pack`}>
            <ul className="space-y-1.5">
              {current.missing.map((m) => (
                <li key={m.key}>
                  <span className="font-semibold">{m.label}</span>: {m.reason}
                  <span className="block text-foreground-muted">Enter at: {m.fix?.where}{m.fix?.who ? ` (${m.fix.who})` : ""}</span>
                </li>
              ))}
            </ul>
          </Box>
        )}
        {current?.unitWarnings?.length > 0 && (
          <Box tone="warn" title="UAE rate rows that look like percentages (the engine expects fractions: 0.05 = 5%)">
            <ul className="space-y-1">{current.unitWarnings.map((w) => <li key={`${w.componentKey}-${w.side}`}>{w.message}</li>)}</ul>
            <p className="mt-1 text-foreground-muted">Report only. Nothing is changed; correct each row in the UAE rates tab.</p>
          </Box>
        )}
        {current?.windows?.length > 0 && (
          <Box tone="warn" title={`${country}: pack window`}>
            <ul className="space-y-1">{current.windows.map((w) => <li key={`${w.country}-${w.status}`}>{w.message}</li>)}</ul>
          </Box>
        )}
      </div>
      {urgent.length > 0 && (
        <div className="mt-3" data-testid="pack-windows-list">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <CalendarClock size={13} aria-hidden="true" /> Pack windows as of {windows.asOf} (most urgent first)
          </p>
          <ul className="mt-1.5 space-y-1.5 text-xs">
            {urgent.map((w) => (
              <li key={w.country} className="rounded-md border border-border px-2.5 py-1.5">
                <span className={`mr-2 rounded px-1.5 py-0.5 font-bold ${w.rank <= 2 ? "bg-error/10 text-error" : "bg-warning/10 text-warning"}`}>{w.label}</span>
                <Link to={w.path} className="font-semibold text-primary hover:underline">{w.countryName}</Link>
                <span className="block text-foreground-muted">{w.message}</span>
              </li>
            ))}
          </ul>
          <p className="mt-1 text-[11px] text-foreground-muted">
            {windows.packs.filter((w) => w.status === "OK" || w.status === "NO_END_DATE").length} other countries are OK or have no end date.
            Nothing here changes any pack.
          </p>
        </div>
      )}
    </section>
  );
}
