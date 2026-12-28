import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Clock, LogOut, ShieldCheck } from "lucide-react";
import { api } from "../service/api";
import { apiFetch, clearSession, getStoredUser } from "../api/client";
import { FIELD_CLASS_LABELS } from "../service/supportAccessService";
import { formatCountdown, formatDateTime, msUntil } from "../utils/time";
import useNow from "../utils/useNow";

// The only screen a temporary support login (role support_temp) can use: a
// read-only view of the employee records its grant covers. The server decides
// which records and which fields arrive (grant scope + field projection);
// this page just renders what it is given and never offers an edit or export.
function label(key) {
  return key.replace(/([A-Z])/g, " $1").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

function show(v) {
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

// Read-only organization settings a support login may see (all scopes):
// the same routes the org's own Policy / Payslips / Compliance pages read.
const SETTINGS = [
  { key: "policy", title: "Payroll policy", path: "/api/payroll/policy/active" },
  { key: "payslip", title: "Payslip settings", path: "/api/payroll/payslip-settings" },
  { key: "mail", title: "Email settings", path: "/api/payroll/mail/settings" },
  { key: "runs", title: "Payroll runs", path: "/api/payroll/runs" },
  { key: "packs", title: "Jurisdiction packs", path: "/api/payroll/compliance/jurisdiction-packs", needsCountry: true },
];
const RUN_KEYS = ["businessCode", "name", "runName", "periodStart", "periodEnd", "payDate", "status", "employeeCount"];
const PACK_KEYS = ["name", "packName", "country", "taxYear", "version", "status", "effectiveFrom", "effectiveTo"];

function Scalars({ data }) {
  const rows = Object.entries(data || {}).filter(([, v]) => v !== null && v !== "" && typeof v !== "object").slice(0, 40);
  if (!rows.length) return <p className="text-foreground-secondary">Nothing set.</p>;
  return (
    <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
      {rows.map(([k, v]) => (
        <div key={k}><dt className="text-xs text-foreground-secondary">{label(k)}</dt><dd className="break-words text-foreground">{show(v)}</dd></div>
      ))}
    </dl>
  );
}

function Rows({ data, keys }) {
  const list = Array.isArray(data) ? data : data?.items || data?.runs || data?.packs || [];
  if (!list.length) return <p className="text-foreground-secondary">None.</p>;
  const cols = keys.filter((k) => list.some((r) => r?.[k] !== undefined && r?.[k] !== null)).slice(0, 6);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead><tr>{cols.map((c) => <th key={c} className="py-1 pr-4 text-xs font-medium text-foreground-secondary">{label(c)}</th>)}</tr></thead>
        <tbody className="divide-y divide-border-light">
          {list.slice(0, 25).map((r, i) => (
            <tr key={r.id ?? i}>{cols.map((c) => <td key={c} className="py-1 pr-4 text-foreground">{r[c] == null ? "—" : show(r[c])}</td>)}</tr>
          ))}
        </tbody>
      </table>
      {list.length > 25 && <p className="mt-1 text-xs text-foreground-secondary">Showing 25 of {list.length}.</p>}
    </div>
  );
}

function OrganizationSettings({ country }) {
  const [data, setData] = useState({});
  useEffect(() => {
    SETTINGS.forEach((s) => {
      if (s.needsCountry && !country) {
        setData((d) => ({ ...d, [s.key]: { error: "No jurisdiction is set for this organization." } }));
        return;
      }
      api.get(s.path, s.needsCountry ? { params: { country } } : undefined)
        .then((v) => setData((d) => ({ ...d, [s.key]: { value: v } })))
        .catch((err) => setData((d) => ({ ...d, [s.key]: { error: err.status === 403 ? "Not available in this session." : err.message || "Could not load." } })));
    });
  }, [country]);
  return (
    <div className="space-y-3">
      {SETTINGS.map((s) => {
        const entry = data[s.key];
        return (
          <section key={s.key} className="rounded-xl border border-border-light bg-surface p-4 text-sm">
            <h3 className="mb-2 font-semibold text-foreground">{s.title}</h3>
            {!entry ? <p className="text-foreground-secondary">Loading…</p>
              : entry.error ? <p className="text-foreground-secondary">{entry.error}</p>
                : s.key === "runs" ? <Rows data={entry.value} keys={RUN_KEYS} />
                  : s.key === "packs" ? <Rows data={entry.value} keys={PACK_KEYS} />
                    : <Scalars data={entry.value} />}
          </section>
        );
      })}
    </div>
  );
}

export default function SupportSessionPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const now = useNow(1000);
  const [session, setSession] = useState(null);
  const [rows, setRows] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState(null);
  const [ended, setEnded] = useState(false);
  const [view, setView] = useState(null);

  useEffect(() => {
    apiFetch("/api/auth/me")
      .then((me) => setSession(me?.support_session || null))
      .catch(() => setSession(null));
  }, []);

  const diagnostics = session?.scopeType === "diagnostics";
  useEffect(() => {
    // A diagnostics session has no employee records: don't ask for them.
    if (!session || diagnostics) return;
    api.get("/api/payroll/employees")
      .then(setRows)
      .catch((err) => {
        setRows([]);
        if (err.status === 401) setEnded(true);
        else setError(err.status === 403
          ? "This session covers organization settings only (diagnostics); it has no employee records."
          : err.message || "Could not load records.");
      });
  }, [session, diagnostics]);
  const tab = view || (diagnostics ? "settings" : "records");

  const remaining = session?.expiresAt ? msUntil(session.expiresAt, now) : null;
  const expired = ended || (remaining != null && remaining <= 0);

  async function signOut() {
    try {
      await apiFetch("/api/auth/logout", { method: "POST", body: {} });
    } catch {
      // the session may already have ended
    }
    clearSession();
    navigate("/login", { replace: true });
  }

  const fields = (session?.allowedFieldClasses || []).map((c) => FIELD_CLASS_LABELS[c] || c);

  return (
    <div className="min-h-screen bg-background">
      <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
        <div className="rounded-xl border border-warning/40 bg-warning-light p-4 text-sm">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="flex items-center gap-2 text-base font-semibold text-foreground">
                <ShieldCheck size={18} className="text-warning" />
                Support session{session?.organizationName ? ` · ${session.organizationName}` : ""}
                {session?.isBreakGlass && (
                  <span className="rounded-full bg-error-light px-2 py-0.5 text-xs font-semibold text-error">Emergency</span>
                )}
              </p>
              <p className="mt-1 text-foreground-secondary">
                Temporary, read-only login ({user?.email}). Every request is recorded in the organization&apos;s audit trail.
              </p>
            </div>
            <div className="flex items-center gap-3">
              {remaining != null && (
                <span className={`flex items-center gap-1.5 text-lg font-semibold tabular-nums ${expired ? "text-error" : "text-foreground"}`}
                  title={`Ends ${formatDateTime(session.expiresAt)}`}>
                  <Clock size={16} /> {expired ? "Ended" : formatCountdown(remaining)}
                </span>
              )}
              <button type="button" onClick={signOut}
                className="flex items-center gap-1.5 rounded-lg bg-warning px-3 py-1.5 font-medium text-white hover:opacity-90">
                <LogOut size={14} /> End session
              </button>
            </div>
          </div>
          {session && (
            <dl className="mt-3 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2 lg:grid-cols-4">
              <div><dt className="text-foreground-muted">Ticket</dt><dd className="font-mono text-foreground">{session.ticketReference || "—"}</dd></div>
              <div><dt className="text-foreground-muted">Reason</dt><dd className="text-foreground">{session.reason || "—"}</dd></div>
              <div><dt className="text-foreground-muted">Scope</dt><dd className="text-foreground">{session.scope || "—"}</dd></div>
              <div><dt className="text-foreground-muted">Fields you may see</dt><dd className="text-foreground">{diagnostics ? "Settings only" : fields.join(", ") || "—"}</dd></div>
              <div><dt className="text-foreground-muted">Organization</dt><dd className="text-foreground">{session.organizationCode ? `Code ${session.organizationCode}` : "—"}{session.jurisdiction ? ` · ${session.jurisdiction.name}` : ""}</dd></div>
              {!diagnostics && session.recordsInScope != null && (
                <div><dt className="text-foreground-muted">Records in scope</dt><dd className="text-foreground">{session.recordsInScope}</dd></div>
              )}
            </dl>
          )}
        </div>

        {expired && (
          <div role="status" className="rounded-xl border border-border bg-surface p-4 text-sm text-foreground">
            This support session has ended. Sign out and ask for a new request if more time is needed.
          </div>
        )}
        {error && !expired && <p role="status" className="text-sm text-foreground-secondary">{error}</p>}

        {!expired && session && (
          <div className="flex gap-2 border-b border-border-light text-sm" role="tablist">
            {[...(diagnostics ? [] : [["records", "Employee records"]]), ["settings", "Organization settings"]].map(([k, l]) => (
              <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setView(k)}
                className={`-mb-px border-b-2 px-3 py-2 ${tab === k ? "border-blue-600 font-semibold text-foreground" : "border-transparent text-foreground-secondary"}`}>
                {l}
              </button>
            ))}
          </div>
        )}
        {!expired && tab === "settings" && <OrganizationSettings country={session?.jurisdiction?.code} />}

        {!expired && tab === "records" && (rows === null ? (
          <p className="text-sm text-foreground-secondary">Loading…</p>
        ) : (
          <div className="grid gap-4 md:grid-cols-[18rem_1fr]">
            <div className="rounded-xl border border-border-light bg-surface text-sm">
              <p className="border-b border-border-light px-3 py-2 text-xs font-semibold uppercase tracking-wide text-foreground-muted">
                Records in scope ({rows.length})
              </p>
              <ul className="divide-y divide-border-light">
                {rows.map((r) => (
                  <li key={r.id}>
                    <button type="button" onClick={() => setSelected(r)}
                      className={`w-full px-3 py-2 text-left hover:bg-surface-muted ${selected?.id === r.id ? "bg-surface-muted" : ""}`}>
                      <span className={`block ${selected?.id === r.id ? "font-semibold" : ""} text-foreground`}>{r.name || `Record ${r.id}`}</span>
                      {r.employeeCode && <span className="block font-mono text-xs text-foreground-muted">{r.employeeCode}</span>}
                    </button>
                  </li>
                ))}
                {rows.length === 0 && !error && <li className="px-3 py-2 text-foreground-secondary">No records in scope.</li>}
              </ul>
            </div>
            <div className="rounded-xl border border-border-light bg-surface p-4 text-sm">
              {selected ? (
                <dl className="grid gap-3 sm:grid-cols-2">
                  {Object.entries(selected).filter(([, v]) => v !== null && v !== "" && typeof v !== "object").map(([k, v]) => (
                    <div key={k}>
                      <dt className="text-xs text-foreground-secondary">{label(k)}</dt>
                      <dd className="break-words text-foreground">{String(v)}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="text-foreground-secondary">
                  Choose a record. Only the fields the organization allowed are shown
                  {fields.length ? ` (${fields.join(", ")})` : ""}. Nothing here can be edited or exported.
                </p>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
