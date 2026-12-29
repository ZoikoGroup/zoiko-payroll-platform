import { Fragment, useCallback, useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, PauseCircle, PlayCircle, ChevronDown, ChevronRight, CheckCircle2, XCircle, CircleDashed } from "lucide-react";
import Modal from "../components/Modal";
import SearchInput from "../components/SearchInput";
import { LoadError, LoadingBlocks } from "../components/LoadState";
import { getJurisdictionStatus, pauseJurisdiction, reopenJurisdiction } from "../service/superAdminService";

// Super Admin > Compliance > Jurisdiction Status (owner decision 2026-12-29: 22 countries live, 11 paused).
// One row per payroll country: live, scheduled to pause (notice period) or paused, the organisations each pause
// affects (plan, paying / trial / test, employee counts, open runs), and the checks to pass before re-opening.
// Italy, Mexico and Brazil are paused by a server setting and can't be changed here; the 15 fixed live countries
// can't be paused at all.

const formatDay = (iso) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";
const isoPlusDays = (days) => {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
};
const todayIso = () => new Date().toISOString().slice(0, 10);

const STATUS_STYLE = {
  LIVE: "bg-success/10 text-success",
  SCHEDULED: "bg-warning/15 text-warning",
  PAUSED: "bg-error/10 text-error",
};

function StatusBadge({ country }) {
  const label =
    country.status === "LIVE" ? "Live"
      : country.status === "SCHEDULED" ? `Pauses ${formatDay(country.effectiveFrom)}`
        : country.source === "setting" ? "Paused (server setting)" : "Paused";
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-bold ${STATUS_STYLE[country.status]}`}>{label}</span>;
}

function CheckIcon({ ok }) {
  if (ok === true) return <CheckCircle2 size={15} className="text-success" aria-label="Done" />;
  if (ok === false) return <XCircle size={15} className="text-error" aria-label="Not done" />;
  return <CircleDashed size={15} className="text-foreground-muted" aria-label="Confirmed when re-opening" />;
}

function Field({ label, children, hint }) {
  return (
    <label className="block text-sm font-medium text-foreground">
      {label}
      {children}
      {hint && <span className="mt-1 block text-xs font-normal text-foreground-muted">{hint}</span>}
    </label>
  );
}

const inputClass =
  "mt-1.5 w-full rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-focus-ring";

function PauseDialog({ country, noticeDays, onClose, onDone }) {
  const paying = country.summary.paying > 0;
  const [reason, setReason] = useState("");
  const [from, setFrom] = useState(paying ? isoPlusDays(noticeDays) : todayIso());
  const [reopen, setReopen] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const now = from <= todayIso();

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await pauseJurisdiction(country.code, { reason: reason.trim(), effectiveFrom: from, plannedReopen: reopen || null });
      onDone(`${country.name} ${now ? "is paused" : `will pause on ${formatDay(from)}`}.`);
    } catch (err) {
      setError(err.message || "The pause could not be saved.");
      setBusy(false);
    }
  };

  return (
    <Modal title={`Pause ${country.name}`} onClose={busy ? () => {} : onClose}>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-foreground-secondary">
          While paused, {country.name} is hidden from sign-up and Add country, its employees can&apos;t be added or edited, and payroll leaves
          them out. History stays readable. It affects {country.summary.organizations} organisation(s) and {country.summary.employees} employee(s).
        </p>
        {paying && (
          <p className="rounded-lg bg-warning/10 px-3 py-2 text-xs text-foreground">
            {country.summary.paying} paying organisation(s): the pause date defaults to {noticeDays} days from today so they can be told first.
          </p>
        )}
        {country.summary.openRuns > 0 && (
          <p className="rounded-lg bg-warning/10 px-3 py-2 text-xs text-foreground">
            The affected organisations have {country.summary.openRuns} payroll run(s) not yet finished. Ask them to finish these before the pause date.
          </p>
        )}
        {country.summary.allCountriesPaused > 0 && (
          <p className="rounded-lg bg-warning/10 px-3 py-2 text-xs text-foreground">
            {country.summary.allCountriesPaused} organisation(s) would have no live country left: their account becomes read-only and they
            should not be charged.
          </p>
        )}
        <Field label="Reason (shown in the audit trail)">
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} required minLength={10} maxLength={500} className={inputClass} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Pause from" hint={now ? "Takes effect at once." : "Organisations see a notice until then."}>
            <input type="date" value={from} min={todayIso()} onChange={(e) => setFrom(e.target.value)} required className={inputClass} />
          </Field>
          <Field label="Planned reopening (optional)">
            <input type="date" value={reopen} min={from} onChange={(e) => setReopen(e.target.value)} className={inputClass} />
          </Field>
        </div>
        {error && <p role="alert" className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className="rounded-lg border border-border px-4 py-2 text-sm font-semibold text-foreground-secondary hover:bg-surface-muted">
            Cancel
          </button>
          <button type="submit" disabled={busy || reason.trim().length < 10} className="rounded-lg bg-error px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {busy ? "Saving…" : now ? "Pause now" : "Schedule pause"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function ReopenDialog({ country, onClose, onDone }) {
  const scheduledOnly = country.status === "SCHEDULED";
  const [reason, setReason] = useState("");
  const [golden, setGolden] = useState(false);
  const [pilot, setPilot] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const goldenId = useId();
  const pilotId = useId();
  const ready = reason.trim().length >= 10 && (scheduledOnly || (golden && pilot));

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await reopenJurisdiction(country.code, { reason: reason.trim(), goldenTestsConfirmed: golden, pilotConfirmed: pilot });
      onDone(scheduledOnly ? `The ${country.name} pause is cancelled.` : `${country.name} is live again.`);
    } catch (err) {
      setError(err.message || "The change could not be saved.");
      setBusy(false);
    }
  };

  return (
    <Modal title={scheduledOnly ? `Cancel the ${country.name} pause` : `Re-open ${country.name}`} onClose={busy ? () => {} : onClose}>
      <form onSubmit={submit} className="space-y-4">
        {!scheduledOnly && (
          <>
            <p className="text-sm text-foreground-secondary">
              Re-open only when every check passes. Payroll, employees and sign-up come back at once; no data step is needed.
            </p>
            <ul className="space-y-2 rounded-lg border border-border p-3">
              {country.reopenChecks.filter((c) => c.ok !== null).map((c) => (
                <li key={c.key} className="flex items-start gap-2 text-sm">
                  <CheckIcon ok={c.ok} />
                  <span><span className="font-medium text-foreground">{c.label}</span><span className="block text-xs text-foreground-muted">{c.detail}</span></span>
                </li>
              ))}
            </ul>
            <div className="space-y-2">
              <label htmlFor={goldenId} className="flex items-start gap-2 text-sm text-foreground">
                <input id={goldenId} type="checkbox" checked={golden} onChange={(e) => setGolden(e.target.checked)} className="mt-0.5" />
                Golden tests match the tax authority&apos;s official worked examples.
              </label>
              <label htmlFor={pilotId} className="flex items-start gap-2 text-sm text-foreground">
                <input id={pilotId} type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} className="mt-0.5" />
                A pilot customer ran 2 payroll cycles successfully.
              </label>
            </div>
          </>
        )}
        <Field label="Reason (shown in the audit trail)">
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} required minLength={10} maxLength={500} className={inputClass} />
        </Field>
        {error && <p role="alert" className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className="rounded-lg border border-border px-4 py-2 text-sm font-semibold text-foreground-secondary hover:bg-surface-muted">
            Back
          </button>
          <button type="submit" disabled={busy || !ready} className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {busy ? "Saving…" : scheduledOnly ? "Cancel the pause" : "Re-open"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function CountryDetail({ country }) {
  return (
    <div className="space-y-4 bg-surface-muted px-4 py-4">
      {country.status !== "LIVE" && country.reason && (
        <p className="text-sm text-foreground-secondary">
          <span className="font-semibold text-foreground">Reason:</span> {country.reason}
          {country.plannedReopen && <> · Planned reopening {formatDay(country.plannedReopen)}</>}
        </p>
      )}
      <div>
        <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-foreground-muted">Organisations affected</h3>
        {country.organizations.length === 0 ? (
          <p className="text-sm text-foreground-muted">No organisation has {country.name} as an active country.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-foreground-muted">
                <tr>
                  <th scope="col" className="py-1.5 pr-3 font-semibold">Organisation</th>
                  <th scope="col" className="py-1.5 pr-3 font-semibold">Status</th>
                  <th scope="col" className="py-1.5 pr-3 font-semibold">Plan</th>
                  <th scope="col" className="py-1.5 pr-3 text-right font-semibold">Employees here</th>
                  <th scope="col" className="py-1.5 pr-3 font-semibold">Last pay date</th>
                  <th scope="col" className="py-1.5 pr-3 text-right font-semibold">Open runs</th>
                  <th scope="col" className="py-1.5 font-semibold">Other live countries</th>
                </tr>
              </thead>
              <tbody>
                {country.organizations.map((o) => (
                  <tr key={o.organizationId} className="border-t border-border">
                    <td className="py-1.5 pr-3 text-foreground">
                      {o.name}
                      {o.registrationCountryAffected && <span className="ml-1 text-xs text-foreground-muted">(registered here)</span>}
                    </td>
                    <td className="py-1.5 pr-3">{o.commercial}</td>
                    <td className="py-1.5 pr-3">{o.planCode || "—"}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{o.employees}</td>
                    <td className="py-1.5 pr-3">{formatDay(o.lastPayDate) || "—"}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{o.openRuns}</td>
                    <td className="py-1.5">
                      {o.otherLiveCountries.length ? o.otherLiveCountries.join(", ") : <span className="font-semibold text-error">None: account read-only</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div>
        <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-foreground-muted">Checks before re-opening</h3>
        <ul className="grid gap-2 sm:grid-cols-2">
          {country.reopenChecks.map((c) => (
            <li key={c.key} className="flex items-start gap-2 text-sm">
              <CheckIcon ok={c.ok} />
              <span><span className="text-foreground">{c.label}</span><span className="block text-xs text-foreground-muted">{c.detail}</span></span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

const FILTERS = [
  { key: "all", label: "All" },
  { key: "live", label: "Live" },
  { key: "paused", label: "Paused or scheduled" },
];

export default function JurisdictionStatusPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setData(await getJurisdictionStatus());
    } catch (err) {
      setError(err.message || "The jurisdiction status could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.countries || []).filter((c) =>
      (filter === "all" || (filter === "live" ? c.status === "LIVE" : c.status !== "LIVE"))
      && (!q || c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q)));
  }, [data, query, filter]);

  const done = (message) => {
    setDialog(null);
    setNotice(message);
    load();
  };

  return (
    <div>
      <Link to="/super-admin/compliance" className="mb-2 flex items-center gap-1 text-xs font-semibold text-foreground-muted hover:text-foreground">
        <ArrowLeft size={14} aria-hidden="true" /> Back to Compliance
      </Link>
      <div className="mb-6 flex items-center gap-2">
        <PauseCircle size={20} className="text-primary" aria-hidden="true" />
        <div>
          <h1 className="text-2xl font-bold text-foreground">Jurisdiction Status</h1>
          <p className="mt-0.5 text-sm text-foreground-muted">
            Pause a country to keep quality high, see who a pause affects, and re-open it once it passes every check. Data is never deleted.
          </p>
        </div>
      </div>

      {notice && (
        <p role="status" className="mb-4 rounded-lg border border-success/30 bg-success/10 px-4 py-2 text-sm text-foreground">{notice}</p>
      )}
      <LoadError message={error} onRetry={load} />
      {loading && !data ? (
        <LoadingBlocks count={3} />
      ) : data && (
        <>
          <div className="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
            {[["Live", data.live, "text-success"], ["Scheduled to pause", data.scheduled, "text-warning"], ["Paused", data.paused, "text-error"]].map(([label, n, cls]) => (
              <div key={label} className="rounded-xl border border-border bg-surface px-4 py-3">
                <p className="text-xs font-semibold text-foreground-muted">{label}</p>
                <p className={`text-2xl font-bold tabular-nums ${cls}`}>{n}</p>
              </div>
            ))}
          </div>
          <p className="mb-4 text-xs text-foreground-muted">
            Paused countries can still generate 2026 year-end forms until {formatDay(data.yearEndGraceUntil)}. Paused countries don&apos;t use a
            plan country slot and their employees aren&apos;t billable workers.
          </p>

          <div className="mb-3 flex flex-wrap items-center gap-3">
            <div className="w-full sm:w-64">
              <SearchInput value={query} onChange={setQuery} placeholder="Search countries" ariaLabel="Search countries" />
            </div>
            <div role="group" aria-label="Filter countries" className="flex gap-1">
              {FILTERS.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  aria-pressed={filter === f.key}
                  onClick={() => setFilter(f.key)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${filter === f.key ? "bg-primary text-white" : "border border-border text-foreground-secondary hover:bg-surface-muted"}`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-border bg-surface">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-border text-xs text-foreground-muted">
                <tr>
                  <th scope="col" className="px-4 py-2 font-semibold">Country</th>
                  <th scope="col" className="px-4 py-2 font-semibold">Status</th>
                  <th scope="col" className="px-4 py-2 text-right font-semibold">Organisations</th>
                  <th scope="col" className="px-4 py-2 text-right font-semibold">Paying</th>
                  <th scope="col" className="px-4 py-2 text-right font-semibold">Employees</th>
                  <th scope="col" className="px-4 py-2 text-right font-semibold">Open runs</th>
                  <th scope="col" className="px-4 py-2"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && (
                  <tr><td colSpan={7} className="px-4 py-8 text-center text-sm text-foreground-muted">No country matches.</td></tr>
                )}
                {rows.map((c) => {
                  const expanded = open === c.code;
                  return (
                    <Fragment key={c.code}>
                      <tr className="border-t border-border">
                        <td className="px-4 py-2">
                          <button
                            type="button"
                            onClick={() => setOpen(expanded ? null : c.code)}
                            aria-expanded={expanded}
                            className="flex items-center gap-1 font-semibold text-foreground hover:text-primary"
                          >
                            {expanded ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
                            {c.name}
                          </button>
                          {c.protected && <span className="ml-5 text-[11px] text-foreground-muted">Always live</span>}
                        </td>
                        <td className="px-4 py-2"><StatusBadge country={c} /></td>
                        <td className="px-4 py-2 text-right tabular-nums">{c.summary.organizations}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{c.summary.paying}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{c.summary.employees}</td>
                        <td className="px-4 py-2 text-right tabular-nums">{c.summary.openRuns}</td>
                        <td className="px-4 py-2 text-right">
                          {c.canPause && (
                            <button type="button" onClick={() => setDialog({ kind: "pause", country: c })}
                              className="inline-flex items-center gap-1 rounded-lg border border-error/40 px-2.5 py-1 text-xs font-semibold text-error hover:bg-error/10">
                              <PauseCircle size={13} aria-hidden="true" /> Pause
                            </button>
                          )}
                          {c.canReopen && (
                            <button type="button" onClick={() => setDialog({ kind: "reopen", country: c })}
                              className="inline-flex items-center gap-1 rounded-lg border border-primary/40 px-2.5 py-1 text-xs font-semibold text-primary hover:bg-primary/10">
                              <PlayCircle size={13} aria-hidden="true" /> {c.status === "SCHEDULED" ? "Cancel pause" : "Re-open"}
                            </button>
                          )}
                        </td>
                      </tr>
                      {expanded && (
                        <tr><td colSpan={7} className="p-0"><CountryDetail country={c} /></td></tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}

      {dialog?.kind === "pause" && (
        <PauseDialog country={dialog.country} noticeDays={data?.noticeDays || 30} onClose={() => setDialog(null)} onDone={done} />
      )}
      {dialog?.kind === "reopen" && (
        <ReopenDialog country={dialog.country} onClose={() => setDialog(null)} onDone={done} />
      )}
    </div>
  );
}
