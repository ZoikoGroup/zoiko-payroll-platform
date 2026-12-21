import { useState } from "react";
import Modal from "../Modal";
import {
  getCountryMismatchOrgs, getPlanChangesBeforeFix,
} from "../../service/commandCenterService";

// Read-only checks for the QA 2026-12-15 fixes, runnable by a Super Admin with no database access. Platform data only:
// the payslip deduction check is organization-scoped (worker data is never reachable by Super Admin) and lives on the
// Payslips dashboard.
const TABS = [
  { id: "country", label: "Country mismatch" },
  { id: "plans", label: "Plan changes before fix" },
];

const cell = "px-2 py-1.5 text-xs break-words text-foreground align-top";
const th = "whitespace-nowrap px-2 py-1.5 text-left text-[11px] font-semibold uppercase tracking-wide text-foreground-muted";

function Table({ head, rows, empty }) {
  if (!rows.length) return <p className="py-3 text-sm text-foreground-muted">{empty}</p>;
  return (
    <div className="max-h-[60vh] overflow-auto rounded-lg border border-border">
      <table className="w-full min-w-[640px] border-collapse">
        <thead className="sticky top-0 bg-surface-muted"><tr>{head.map((h) => <th key={h} className={th}>{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-border-light">
          {rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={cell}>{c}</td>)}</tr>)}
        </tbody>
      </table>
    </div>
  );
}

export default function QaDiagnosticsDialog({ onClose }) {
  const [tab, setTab] = useState("country");
  const [data, setData] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const run = async (key, fn) => {
    setBusy(true); setError("");
    try { setData((d) => ({ ...d, [key]: null })); const r = await fn(); setData((d) => ({ ...d, [key]: r })); }
    catch (e) { setError(e?.message || "The check could not run."); }
    finally { setBusy(false); }
  };

  const country = data.country;
  const plans = data.plans;

  return (
    <Modal title="Diagnostics (read-only)" onClose={onClose} maxWidth="max-w-5xl">
      <div className="mb-3 flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button key={t.id} type="button" onClick={() => { setTab(t.id); setError(""); }}
                  className={`rounded-lg px-3 py-1 text-xs font-semibold ${tab === t.id ? "bg-primary text-white" : "bg-surface-muted text-foreground-secondary"}`}>
            {t.label}
          </button>
        ))}
      </div>
      {error && <p className="mb-2 text-xs text-danger" role="alert">{error}</p>}

      {tab === "country" && (
        <div>
          <p className="mb-2 text-xs text-foreground-muted">Organizations whose registered country no longer matches their entitled (primary) country. A self-service country change was never audited, so this is the best signal available.</p>
          <button type="button" disabled={busy} onClick={() => run("country", () => getCountryMismatchOrgs())}
                  className="mb-3 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Run</button>
          {country && (<>
            <p className="mb-2 text-sm text-foreground">{country.count} organization(s).</p>
            <Table head={["Org", "Code", "Name", "Registered country", "Currency", "Entitled (primary)"]} empty="No mismatches found."
                   rows={country.organizations.map((o) => [o.organizationId, o.organizationCode, o.organizationName, `${o.registeredCountry || "-"} (${o.registeredCountryCode || "?"})`, o.currency || "-", `${o.primaryEntitledCountry} [${o.entitledCountries.join(", ")}]`])} />
          </>)}
        </div>
      )}

      {tab === "plans" && (
        <div>
          <p className="mb-2 text-xs text-foreground-muted">Plan changes made before the pay-first fix, with the invoices issued since. &ldquo;Needs review&rdquo; = no paid invoice since the change; cross-check the Stripe subscription.</p>
          <button type="button" disabled={busy} onClick={() => run("plans", () => getPlanChangesBeforeFix())}
                  className="mb-3 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Run</button>
          {plans && (<>
            <p className="mb-2 text-sm text-foreground">{plans.count} change(s) before {plans.cutover}.</p>
            <Table head={["Org", "Changed", "From → to", "Stripe subscription", "Invoices since", "Review"]} empty="No plan changes before the fix."
                   rows={plans.changes.map((c) => [`${c.organizationId} ${c.organizationName || ""}`, c.changedAt.slice(0, 16).replace("T", " "), `${c.fromPlan || "?"} → ${c.toPlan || "?"}`, c.stripeSubscriptionId || "-",
                     c.invoicesAfterChange.length ? c.invoicesAfterChange.map((i) => `${i.status} ${i.total} ${i.currency || ""}`).join("; ") : "none", c.needsReview ? "Needs review" : "Paid invoice seen"])} />
          </>)}
        </div>
      )}
    </Modal>
  );
}
