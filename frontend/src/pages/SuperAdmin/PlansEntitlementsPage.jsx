import { useCallback, useEffect, useMemo, useState } from "react";
import { Layers, RefreshCcw, Plus, Check, X } from "lucide-react";
import StatusPill from "../../components/StatusPill";
import CountryLimitOverrideDialog from "../../components/superAdmin/CountryLimitOverrideDialog";
import { isDowngradeBlockedError } from "../../utils/planLimits";
import { useToast } from "../../context/ToastContext";
import { useAuth } from "../../context/AuthContext";
import {
  getEntitlementMatrix,
  createPlanWithDraft,
  clonePlanVersion,
  getPlanVersionChanges,
  transitionPriceItem,
  transitionPlanVersionStatus,
  addEntitlementFlag,
  listEntitlementOverrides,
  createEntitlementOverride,
} from "../../service/commandCenterService";

// One section-label scale, reused identically across all Command Center
// pages: uppercase, muted, small — distinct from a page title and from a
// data value, so a screen isn't just "rows of same-weight text."
const SECTION_LABEL_CLS = "text-xs font-semibold uppercase tracking-wider text-foreground-muted mb-3";

function SectionCard({ title, children }) {
  return (
    <div className="bg-surface border border-border rounded-xl shadow-sm p-5 mb-6">
      <h2 className={SECTION_LABEL_CLS}>{title}</h2>
      {children}
    </div>
  );
}

const STATUS_FILTERS = [
  { value: "PUBLISHED", label: "Published" },
  { value: "APPROVED", label: "Approved" },
  { value: "DRAFT", label: "Draft" },
  { value: "RETIRED", label: "Retired" },
  { value: "ORDER_FORM", label: "Order-form plans" },
];
const STATUS_PILL = {
  PUBLISHED: { pill: "active", label: "Published" },
  APPROVED: { pill: "pending", label: "Approved" },
  DRAFT: { pill: "inactive", label: "Draft" },
  RETIRED: { pill: "deactivated", label: "Retired" },
  ORDER_FORM: { pill: "pending", label: "Order form" },
};

// One cell of the plan catalog. Always text or an icon with a text
// alternative, never colour alone: "no" is a cross, "yes" a tick, a cap is its
// number, "unlimited" says so, and "—" appears only where the question does
// not apply (Enterprise limits are set per customer in the order form).
function MatrixCell({ cell }) {
  if (!cell || cell.state === "na") {
    return <span className="text-foreground-disabled" title="Set per customer in the order form">—</span>;
  }
  if (cell.state === "yes") {
    return <Check size={15} className="text-success" aria-label="Included" role="img" />;
  }
  if (cell.state === "no") {
    return <X size={15} className="text-foreground-muted" aria-label="Not included" role="img" />;
  }
  if (cell.state === "unlimited") {
    return <span className="font-medium text-foreground">Unlimited</span>;
  }
  return <span className="font-medium text-foreground">{cell.value}</span>;
}

const fmtLimit = (v) => (v === "absent" ? "not set" : v === null ? "included / unlimited" : v === 0 ? "not included" : String(v));

// One control per entitlement: booleans pick included/not; limits take a number (0 = none) or "Unlimited". Untouched = not set / keep as is.
function LimitFields({ keys, values, onChange, current }) {
  const set = (key, v) => onChange({ ...values, [key]: v });
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {keys.map((k) => (
        <div key={k.key}>
          <label htmlFor={`lf-${k.key}`} className="block text-xs text-foreground-muted mb-1" title={k.help || undefined}>{k.label}</label>
          {k.kind === "boolean" ? (
            <select id={`lf-${k.key}`} value={values[k.key] === undefined ? "" : values[k.key] === "0" ? "0" : "on"}
              onChange={(e) => { const v = e.target.value; if (v === "") { const { [k.key]: _drop, ...rest } = values; onChange(rest); } else set(k.key, v === "0" ? "0" : ""); }}
              className={`${inputCls} w-full`}>
              <option value="">{current ? "Keep as is" : "Not set"}</option>
              <option value="on">Included</option>
              <option value="0">Not included</option>
            </select>
          ) : (
            <div className="flex items-center gap-2">
              <input id={`lf-${k.key}`} type="number" min="0" disabled={values[k.key] === ""}
                placeholder={current ? "Keep as is" : "Not set"}
                value={values[k.key] === "" ? "" : (values[k.key] ?? "")}
                onChange={(e) => { if (e.target.value === "") { const { [k.key]: _drop, ...rest } = values; onChange(rest); } else set(k.key, e.target.value); }}
                className={`${inputCls} w-28`} />
              <label className="inline-flex items-center gap-1 text-xs text-foreground-muted">
                <input type="checkbox" checked={values[k.key] === ""}
                  onChange={(e) => { if (e.target.checked) set(k.key, ""); else { const { [k.key]: _drop, ...rest } = values; onChange(rest); } }} />
                Unlimited
              </label>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

const inputCls = "rounded-lg border border-border bg-surface py-2 px-3 text-sm text-foreground";
const btnCls = "flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-sm font-medium text-white hover:bg-primary-hover disabled:opacity-50";

export default function PlansEntitlementsPage() {
  const { addToast } = useToast() || {};
  const [matrix, setMatrix] = useState({ keys: [], columns: [] });
  const [shownStatuses, setShownStatuses] = useState(["PUBLISHED", "APPROVED", "DRAFT", "RETIRED", "ORDER_FORM"]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const { user } = useAuth() || {};
  const [newPlan, setNewPlan] = useState({ code: "", name: "", price: "", currency: "USD", limits: {} });
  const [editing, setEditing] = useState(null);      // { column, limits } while editing a version
  const [diff, setDiff] = useState(null);            // "what changed" panel
  const [newFlag, setNewFlag] = useState({ planVersionId: "", featureKey: "", limitValue: "" });

  const [overrideOrgId, setOverrideOrgId] = useState("");
  const [overrides, setOverrides] = useState([]);
  const [newOverride, setNewOverride] = useState({ featureKey: "", limitValue: "", reason: "", expiresAt: "" });

  const visibleColumns = useMemo(
    () => matrix.columns.filter((c) => shownStatuses.includes(c.status)),
    [matrix, shownStatuses],
  );

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const mx = await getEntitlementMatrix();
      setMatrix(mx || { keys: [], columns: [] });
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setLoading(false);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  // { error, retry(reason) } while a refused country-limit downgrade awaits a decision.
  const [countryLimitBlock, setCountryLimitBlock] = useState(null);

  async function withBusy(fn) {
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      addToast?.(err.message, "error");
    } finally {
      setBusy(false);
    }
  }

  // Limit/feature controls: "" = unlimited / included, "0" = not included, "N" = cap.
  const limitsPayload = (limits) => {
    const out = {};
    for (const k of matrix.keys) {
      const raw = limits[k.key];
      if (raw === undefined) continue;                           // untouched: leave out (not part of the plan)
      out[k.key] = raw === "" ? null : Number(raw);
    }
    return out;
  };

  function handleCreatePlan(e) {
    e.preventDefault();
    withBusy(async () => {
      await createPlanWithDraft({
        code: newPlan.code.trim().toUpperCase(), name: newPlan.name.trim(),
        monthly_price: newPlan.price === "" ? null : newPlan.price, currency: newPlan.currency,
        flags: limitsPayload(newPlan.limits),
      });
      addToast?.("Plan created as a draft. A different Super Admin must approve and publish it.", "success");
      setNewPlan({ code: "", name: "", price: "", currency: "USD", limits: {} });
      load();
    });
  }

  function step(column, status) {
    withBusy(async () => {
      await transitionPlanVersionStatus(column.plan_version_id, status);
      addToast?.(status === "APPROVED" ? "Version approved." : "Version published.", "success");
      load();
    });
  }

  function stepPrice(item, status) {
    withBusy(async () => {
      await transitionPriceItem(item.id, status);
      addToast?.(status === "APPROVED" ? "Price approved." : "Price published.", "success");
      load();
    });
  }

  function saveEdit(e) {
    e.preventDefault();
    withBusy(async () => {
      await clonePlanVersion(editing.column.plan_version_id, limitsPayload(editing.limits));
      addToast?.("New draft version created. A different Super Admin must approve and publish it.", "success");
      setEditing(null);
      load();
    });
  }

  function showChanges(column) {
    withBusy(async () => {
      const res = await getPlanVersionChanges(column.plan_version_id);
      setDiff({ column, ...res });
    });
  }

  function handleAddFlag(e) {
    e.preventDefault();
    withBusy(async () => {
      await addEntitlementFlag(newFlag.planVersionId, {
        feature_key: newFlag.featureKey,
        limit_value: newFlag.limitValue === "" ? null : Number(newFlag.limitValue),
      });
      addToast?.("Entitlement flag added.", "success");
      setNewFlag({ planVersionId: "", featureKey: "", limitValue: "" });
      load();
    });
  }

  function loadOverrides() {
    withBusy(async () => {
      const res = await listEntitlementOverrides(overrideOrgId);
      setOverrides(res || []);
    });
  }

  function handleCreateOverride(e) {
    e.preventDefault();
    const payload = {
      feature_key: newOverride.featureKey,
      limit_value: newOverride.limitValue === "" ? null : Number(newOverride.limitValue),
      reason: newOverride.reason,
      expires_at: new Date(newOverride.expiresAt).toISOString(),
    };
    const created = () => {
      addToast?.("Entitlement override created.", "success");
      setNewOverride({ featureKey: "", limitValue: "", reason: "", expiresAt: "" });
      loadOverrides();
    };
    withBusy(async () => {
      try {
        await createEntitlementOverride(overrideOrgId, payload);
      } catch (err) {
        // A max_jurisdictions limit below the org's active countries: offer
        // the audited Super Admin override instead of a bare error.
        if (!isDowngradeBlockedError(err)) throw err;
        setCountryLimitBlock({
          error: err,
          retry: async (reason) => {
            await createEntitlementOverride(overrideOrgId, {
              ...payload, override_country_limit: true, override_reason: reason,
            });
            setCountryLimitBlock(null);
            created();
          },
        });
        return;
      }
      created();
    });
  }

  return (
    <div>
      {countryLimitBlock && (
        <CountryLimitOverrideDialog
          error={countryLimitBlock.error}
          onOverride={countryLimitBlock.retry}
          onClose={() => setCountryLimitBlock(null)}
        />
      )}
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-2xl font-bold text-foreground flex items-center gap-2">
            <Layers size={22} className="text-primary" /> Plans & Entitlements
          </h1>
          <p className="text-sm text-foreground-muted mt-0.5">Manage the plan catalog and per-organization entitlement overrides.</p>
        </div>
        <button
          onClick={load}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm text-foreground-secondary hover:bg-slate-100 dark:hover:bg-white/5 disabled:opacity-50"
        >
          <RefreshCcw size={15} className={loading ? "animate-spin" : ""} /> Refresh
        </button>
      </div>

      <SectionCard title="Plan catalog">
        <div className="mb-3 flex flex-wrap items-center gap-3 text-xs text-foreground-muted" role="group" aria-label="Show plan versions with status">
          {STATUS_FILTERS.map(({ value, label }) => (
            <label key={value} className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={shownStatuses.includes(value)}
                onChange={(e) =>
                  setShownStatuses((cur) => (e.target.checked ? [...cur, value] : cur.filter((v) => v !== value)))
                }
              />
              {label}
            </label>
          ))}
        </div>
        {visibleColumns.length === 0 && !loading ? (
          <p className="text-sm text-foreground-disabled">No plans match the selected statuses.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[560px]">
              <thead>
                <tr>
                  <th className="w-56 px-3 py-3 text-left align-bottom text-xs font-semibold uppercase tracking-wider text-foreground-muted">
                    Entitlement
                  </th>
                  {visibleColumns.map((c) => {
                    const meta = STATUS_PILL[c.status] || STATUS_PILL.DRAFT;
                    const muted = c.status !== "PUBLISHED" && c.status !== "ORDER_FORM";
                    return (
                      <th
                        key={`${c.plan_code}-${c.version ?? "of"}`}
                        className={`border-l border-border-light px-3 py-3 text-left align-bottom ${muted ? "opacity-60" : ""}`}
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-foreground">{c.plan_name}</span>
                          <StatusPill status={meta.pill} label={meta.label} />
                          {c.is_current && <span className="text-xs font-medium text-success">Current</span>}
                        </div>
                        <p className="mt-1 text-xs text-foreground-muted">
                          {c.plan_code}{c.version != null ? ` · v${c.version}` : ""}
                        </p>
                        {c.monthly_price_usd != null && (
                          <p className="mt-1.5 text-lg font-bold text-foreground">
                            ${c.monthly_price_usd}
                            <span className="text-xs font-normal text-foreground-muted">/mo</span>
                          </p>
                        )}
                        {c.note && <p className="mt-1 text-xs text-foreground-muted">{c.note}</p>}
                      </th>
                    );
                  })}
                </tr>
              </thead>
              <tbody>
                {matrix.keys.map((k) => (
                  <tr key={k.key} className="border-t border-border-light">
                    <td className="px-3 py-2.5 text-foreground-secondary" title={k.help || undefined}>
                      {k.label}
                      {k.enforced === false && (
                        <span className="ml-2 rounded bg-surface-muted px-1.5 py-0.5 text-[10px] text-foreground-muted">
                          not enforced yet
                        </span>
                      )}
                    </td>
                    {visibleColumns.map((c) => {
                      const muted = c.status !== "PUBLISHED" && c.status !== "ORDER_FORM";
                      return (
                        <td
                          key={`${c.plan_code}-${c.version ?? "of"}`}
                          className={`border-l border-border-light px-3 py-2.5 ${muted ? "opacity-60" : ""}`}
                        >
                          <MatrixCell cell={c.cells[k.key]} />
                        </td>
                      );
                    })}
                  </tr>
                ))}
                {matrix.keys.length === 0 && (
                  <tr className="border-t border-border-light">
                    <td colSpan={visibleColumns.length + 1} className="px-3 py-4 text-foreground-disabled">
                      No entitlements are defined yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <SectionCard title="Create plan">
        <form onSubmit={handleCreatePlan} className="space-y-4">
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label htmlFor="np-name" className="block text-xs text-foreground-muted mb-1">Name</label>
              <input id="np-name" required minLength={2} placeholder="Display name" value={newPlan.name}
                onChange={(e) => setNewPlan({ ...newPlan, name: e.target.value })} className={inputCls} />
            </div>
            <div>
              <label htmlFor="np-code" className="block text-xs text-foreground-muted mb-1">Code (A-Z, 0-9, _; 2-30)</label>
              <input id="np-code" required pattern="[A-Za-z0-9_]{2,30}" placeholder="e.g. STARTER" value={newPlan.code}
                onChange={(e) => setNewPlan({ ...newPlan, code: e.target.value })} className={inputCls} />
            </div>
            <div>
              <label htmlFor="np-price" className="block text-xs text-foreground-muted mb-1">Price per month</label>
              <input id="np-price" type="number" min="0" step="0.01" placeholder="e.g. 49" value={newPlan.price}
                onChange={(e) => setNewPlan({ ...newPlan, price: e.target.value })} className={`${inputCls} w-28`} />
            </div>
            <div>
              <label htmlFor="np-cur" className="block text-xs text-foreground-muted mb-1">Currency</label>
              <input id="np-cur" maxLength={3} value={newPlan.currency}
                onChange={(e) => setNewPlan({ ...newPlan, currency: e.target.value.toUpperCase() })} className={`${inputCls} w-20`} />
            </div>
          </div>
          <LimitFields keys={matrix.keys} values={newPlan.limits} onChange={(limits) => setNewPlan({ ...newPlan, limits })} />
          <div className="flex items-center gap-3">
            <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Create plan (draft)</button>
            <p className="text-xs text-foreground-muted">Nothing goes live until a different Super Admin approves and publishes the version and its price.</p>
          </div>
        </form>
      </SectionCard>

      <SectionCard title="Plan versions">
        <div className="overflow-x-auto">
          <table className="w-full text-sm min-w-[640px]">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wider text-foreground-muted">
                <th className="py-2 pr-3">Plan</th><th className="py-2 pr-3">Version</th><th className="py-2 pr-3">Status</th>
                <th className="py-2 pr-3">Price</th><th className="py-2 pr-3">Review</th><th className="py-2">Actions</th>
              </tr>
            </thead>
            <tbody>
              {matrix.columns.filter((c) => c.kind === "plan").map((c) => {
                const meta = STATUS_PILL[c.status] || STATUS_PILL.DRAFT;
                const mine = c.created_by_user_id != null && c.created_by_user_id === user?.id;
                const unknownAuthor = c.created_by_user_id == null;
                const blocked = mine ? "You created this version; a different Super Admin must do this step." : unknownAuthor ? "This older version has no recorded author; create a new version to review it." : "";
                return (
                  <tr key={c.plan_version_id} className="border-t border-border-light align-top">
                    <td className="py-2.5 pr-3 text-foreground">{c.plan_name}<div className="text-xs text-foreground-muted">{c.plan_code}</div></td>
                    <td className="py-2.5 pr-3">v{c.version}</td>
                    <td className="py-2.5 pr-3"><StatusPill status={meta.pill} label={meta.label} /></td>
                    <td className="py-2.5 pr-3">
                      {c.monthly_price_usd != null ? <span>${c.monthly_price_usd}/mo</span> : <span className="text-foreground-muted">not set</span>}
                      {(c.pending_prices || []).map((p) => {
                        const pMine = p.created_by_user_id === user?.id;
                        return (
                          <div key={p.id} className="mt-1 text-xs text-foreground-muted">
                            {p.currency} {p.amount} - {p.status.toLowerCase()}{" "}
                            {p.status === "DRAFT" && <button type="button" disabled={busy || pMine} title={pMine ? "You proposed this price; a different Super Admin must approve it." : undefined} onClick={() => stepPrice(p, "APPROVED")} className="underline disabled:opacity-40">Approve price</button>}
                            {p.status === "APPROVED" && <button type="button" disabled={busy || pMine} title={pMine ? "You proposed this price; a different Super Admin must publish it." : undefined} onClick={() => stepPrice(p, "PUBLISHED")} className="underline disabled:opacity-40">Publish price</button>}
                          </div>
                        );
                      })}
                    </td>
                    <td className="py-2.5 pr-3 text-xs text-foreground-muted">
                      {c.status === "DRAFT" && (mine ? "Waiting for a second admin" : "Ready for your review")}
                      {c.status === "APPROVED" && (mine ? "Waiting for a second admin to publish" : "Ready to publish")}
                      {c.status === "PUBLISHED" && "Live"}
                    </td>
                    <td className="py-2.5">
                      <div className="flex flex-wrap gap-2">
                        {c.status === "DRAFT" && <button type="button" disabled={busy || !!blocked} title={blocked || undefined} onClick={() => step(c, "APPROVED")} className="rounded border border-border px-2 py-1 text-xs disabled:opacity-40">Approve</button>}
                        {c.status === "APPROVED" && <button type="button" disabled={busy || !!blocked} title={blocked || undefined} onClick={() => step(c, "PUBLISHED")} className="rounded border border-border px-2 py-1 text-xs disabled:opacity-40">Publish</button>}
                        {c.status !== "RETIRED" && <button type="button" disabled={busy} onClick={() => setEditing({ column: c, limits: {} })} className="rounded border border-border px-2 py-1 text-xs">Edit (new draft)</button>}
                        <button type="button" disabled={busy} onClick={() => showChanges(c)} className="rounded border border-border px-2 py-1 text-xs">What changed</button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {editing && (
          <form onSubmit={saveEdit} className="mt-4 space-y-3 rounded-lg border border-border p-4">
            <h3 className="text-sm font-semibold text-foreground">Edit {editing.column.plan_name} v{editing.column.version}: creates a new draft version</h3>
            <p className="text-xs text-foreground-muted">Only fill in what you want to change; everything else is copied. The live version stays as it is.</p>
            <LimitFields keys={matrix.keys} values={editing.limits} current={editing.column.cells} onChange={(limits) => setEditing({ ...editing, limits })} />
            <div className="flex gap-2">
              <button type="submit" disabled={busy} className={btnCls}>Create new draft</button>
              <button type="button" onClick={() => setEditing(null)} className="rounded-lg border border-border px-3 py-2 text-sm">Cancel</button>
            </div>
          </form>
        )}
        {diff && (
          <div className="mt-4 rounded-lg border border-border p-4" role="region" aria-label="What changed">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-foreground">
                {diff.column.plan_name} v{diff.version}: what changed{diff.compared_with ? ` since v${diff.compared_with}` : ""}
              </h3>
              <button type="button" onClick={() => setDiff(null)} className="text-xs underline">Close</button>
            </div>
            {diff.changes.length === 0 ? (
              <p className="mt-2 text-sm text-foreground-muted">{diff.compared_with ? "No differences." : "This is the first version."}</p>
            ) : (
              <ul className="mt-2 space-y-1 text-sm">
                {diff.changes.map((c) => (
                  <li key={c.key}><span className="font-medium">{c.label}:</span> {fmtLimit(c.from)} <span aria-hidden="true">&rarr;</span><span className="sr-only">changed to</span> {fmtLimit(c.to)}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </SectionCard>

      <SectionCard title="Add Entitlement Flag to a Plan Version">
        <form onSubmit={handleAddFlag} className="flex flex-wrap items-end gap-2">
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Plan Version ID</label>
            <input required type="number" value={newFlag.planVersionId} onChange={(e) => setNewFlag({ ...newFlag, planVersionId: e.target.value })} className={`${inputCls} w-32`} />
          </div>
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Feature Key</label>
            <input required value={newFlag.featureKey} onChange={(e) => setNewFlag({ ...newFlag, featureKey: e.target.value })} className={inputCls} />
          </div>
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Limit Value (optional)</label>
            <input type="number" value={newFlag.limitValue} onChange={(e) => setNewFlag({ ...newFlag, limitValue: e.target.value })} className={`${inputCls} w-32`} />
          </div>
          <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Add Flag</button>
        </form>
      </SectionCard>

      <SectionCard title="Entitlement Overrides (per organization)">
        <div className="flex flex-wrap items-end gap-2 mb-4">
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Organization ID</label>
            <input type="number" value={overrideOrgId} onChange={(e) => setOverrideOrgId(e.target.value)} className={`${inputCls} w-32`} />
          </div>
          <button type="button" disabled={busy || !overrideOrgId} onClick={loadOverrides} className="rounded-lg border border-border px-3.5 py-2 text-sm text-foreground-secondary hover:bg-slate-100 dark:hover:bg-white/5 disabled:opacity-50">
            Load Overrides
          </button>
        </div>

        {overrides.length > 0 && (
          <ul className="mb-4 text-sm text-foreground-secondary space-y-1">
            {overrides.map((o) => (
              <li key={o.id}>
                {o.feature_key}{o.limit_value != null ? `: ${o.limit_value}` : ""} — {o.reason} (expires {new Date(o.expires_at).toLocaleDateString()})
              </li>
            ))}
          </ul>
        )}

        {overrideOrgId && (
          <form onSubmit={handleCreateOverride} className="flex flex-wrap items-end gap-2">
            <div>
              <label className="block text-xs text-foreground-muted mb-1">Feature Key</label>
              <input required value={newOverride.featureKey} onChange={(e) => setNewOverride({ ...newOverride, featureKey: e.target.value })} className={inputCls} />
            </div>
            <div>
              <label className="block text-xs text-foreground-muted mb-1">Limit Value (optional)</label>
              <input type="number" value={newOverride.limitValue} onChange={(e) => setNewOverride({ ...newOverride, limitValue: e.target.value })} className={`${inputCls} w-32`} />
            </div>
            <div>
              <label className="block text-xs text-foreground-muted mb-1">Reason</label>
              <input required value={newOverride.reason} onChange={(e) => setNewOverride({ ...newOverride, reason: e.target.value })} className={inputCls} />
            </div>
            <div>
              <label className="block text-xs text-foreground-muted mb-1">Expires At</label>
              <input required type="date" value={newOverride.expiresAt} onChange={(e) => setNewOverride({ ...newOverride, expiresAt: e.target.value })} className={inputCls} />
            </div>
            <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Create Override</button>
          </form>
        )}
      </SectionCard>
    </div>
  );
}
