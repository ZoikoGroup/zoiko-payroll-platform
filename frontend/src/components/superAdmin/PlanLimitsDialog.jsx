import { useEffect, useState } from "react";
import Modal from "../Modal";
import { getPlanLimits, getPlanLimitOverLimit, setPlanLimitMode } from "../../service/commandCenterService";

// Billing settings → Plan limits. One row per limit: Off (never checked), Warn (allow, record, banner for the
// organization) or Enforce (block NEW creation over the limit). Switching to Enforce lists the organizations that are
// over the limit right now and needs a reason; every change is audited.
const MODES = [
  { key: "off", label: "Off" },
  { key: "warn", label: "Warn" },
  { key: "enforce", label: "Enforce" },
];

export default function PlanLimitsDialog({ onClose, onChanged, addToast }) {
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(null);       // { item, mode, orgs }
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => getPlanLimits().then((r) => setItems(r.items)).catch((e) => setError(e?.message || "Could not load the plan limits."));
  useEffect(() => { load(); }, []);

  const choose = async (item, mode) => {
    if (item.locked || mode === item.mode || busy) return;
    setError("");
    setReason("");
    let orgs = [];
    if (mode === "enforce") {
      try {
        orgs = (await getPlanLimitOverLimit(item.key)).organizations || [];
      } catch (e) {
        setError(e?.message || "Could not check which organizations are over this limit.");
        return;
      }
    }
    setPending({ item, mode, orgs });
  };

  const confirm = async (e) => {
    e.preventDefault();
    if (!pending || busy) return;
    if (reason.trim().length < 5) { setError("Give a reason of at least 5 characters."); return; }
    setBusy(true);
    setError("");
    try {
      await setPlanLimitMode(pending.item.key, pending.mode, reason.trim());
      addToast?.(`${pending.item.label}: ${pending.mode}.`, "success");
      setPending(null);
      await load();
      onChanged?.();
    } catch (err) {
      setError(err?.message || "Could not change the mode.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="Plan limits" onClose={onClose} maxWidth="max-w-3xl">
      <p className="mb-3 text-xs text-foreground-muted">
        <strong>Warn</strong> lets the action through, records it and shows the organization a notice. <strong>Enforce</strong> blocks only
        NEW creation over the limit; approving, paying, payslips, filings, self-service, viewing and exports are never blocked and
        nothing is deleted or downgraded automatically.
      </p>
      {!items && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {items && !pending && (
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="text-xs text-foreground-muted">
              <th className="py-2 pr-3 font-medium">Limit</th>
              <th className="py-2 pr-3 font-medium">Over it now</th>
              <th className="py-2 font-medium">Mode</th>
            </tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.key} className="border-t border-border-light align-top">
                <td className="py-2 pr-3">
                  <div className="font-medium text-foreground">{it.label}</div>
                  {it.help && <div className="mt-0.5 text-xs text-foreground-muted">{it.help}</div>}
                </td>
                <td className="py-2 pr-3">
                  {it.over_limit_orgs === null || it.over_limit_orgs === undefined
                    ? <span className="text-xs text-foreground-muted" title="Worker counts are not available to platform staff; each organization sees its own">Counted per organization</span>
                    : it.over_limit_orgs > 0
                    ? <span className="font-semibold text-error">{it.over_limit_orgs} organization{it.over_limit_orgs === 1 ? "" : "s"}</span>
                    : <span className="text-foreground-muted">None</span>}
                </td>
                <td className="py-2">
                  {it.locked ? (
                    <span className="text-xs text-foreground-muted" title="Countries are always enforced">Always enforced</span>
                  ) : (
                    <div role="radiogroup" aria-label={`${it.label} mode`} className="inline-flex overflow-hidden rounded-lg border border-border">
                      {MODES.map((m) => (
                        <button key={m.key} type="button" role="radio" aria-checked={it.mode === m.key} onClick={() => choose(it, m.key)}
                                className={`px-3 py-1.5 text-xs font-medium ${it.mode === m.key ? "bg-primary text-white" : "bg-surface text-foreground-secondary hover:bg-surface-muted"}`}>
                          {m.label}
                        </button>
                      ))}
                    </div>
                  )}
                  {!it.locked && !it.was_enforced_before && it.mode === "warn" && (
                    <div className="mt-1 text-[11px] text-foreground-muted">Default: not blocked yet</div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {pending && (
        <form onSubmit={confirm} className="space-y-3" aria-label="Confirm mode change">
          <h3 className="text-sm font-semibold text-foreground">
            Set “{pending.item.label}” to {pending.mode === "enforce" ? "Enforce" : pending.mode === "warn" ? "Warn" : "Off"}?
          </h3>
          {pending.mode === "enforce" && (
            <div className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm">
              {pending.orgs.length === 0 ? (
                <p>No organization is over this limit today.</p>
              ) : (
                <>
                  <p className="font-medium">
                    {pending.orgs.length} organization{pending.orgs.length === 1 ? " is" : "s are"} already over this limit. They keep
                    everything they have, but cannot create anything new until they are back within it or upgrade:
                  </p>
                  <ul className="mt-2 max-h-48 overflow-auto text-xs">
                    {pending.orgs.map((o) => (
                      <li key={o.organization_id} className="flex justify-between border-t border-warning/20 py-1">
                        <span>{o.name}</span><span>{o.usage} / {o.limit}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          )}
          <label className="block text-sm font-medium text-foreground">
            Reason for the change
            <input required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Recorded in the audit trail"
                   className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
          </label>
          {error && <p className="text-xs text-error">{error}</p>}
          <div className="flex justify-end gap-3">
            <button type="button" onClick={() => { setPending(null); setError(""); }} className="rounded-lg border border-border px-3 py-2 text-sm">Back</button>
            <button type="submit" disabled={busy} className="rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">
              {pending.mode === "enforce" ? "Enforce" : "Save"}
            </button>
          </div>
        </form>
      )}
      {error && !pending && <p className="mt-2 text-xs text-error">{error}</p>}
    </Modal>
  );
}
