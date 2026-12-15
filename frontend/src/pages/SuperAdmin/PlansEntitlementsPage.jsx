import { useCallback, useEffect, useMemo, useState } from "react";
import { Layers, RefreshCcw, Plus, Check, X } from "lucide-react";
import StatusPill from "../../components/StatusPill";
import CountryLimitOverrideDialog from "../../components/superAdmin/CountryLimitOverrideDialog";
import { isDowngradeBlockedError } from "../../utils/planLimits";
import { useToast } from "../../context/ToastContext";
import {
  getEntitlementMatrix,
  createBillingPlan,
  createBillingPlanVersion,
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

const inputCls = "rounded-lg border border-border bg-surface py-2 px-3 text-sm text-foreground";
const btnCls = "flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-sm font-medium text-white hover:bg-primary-hover disabled:opacity-50";

export default function PlansEntitlementsPage() {
  const { addToast } = useToast() || {};
  const [matrix, setMatrix] = useState({ keys: [], columns: [] });
  const [shownStatuses, setShownStatuses] = useState(["PUBLISHED", "APPROVED", "DRAFT", "RETIRED", "ORDER_FORM"]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const [newPlan, setNewPlan] = useState({ code: "", name: "" });
  const [newVersion, setNewVersion] = useState({ planId: "", featureSet: "{}", scaleLimits: "{}" });
  const [statusTransition, setStatusTransition] = useState({ planVersionId: "", status: "APPROVED" });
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

  function handleCreatePlan(e) {
    e.preventDefault();
    withBusy(async () => {
      await createBillingPlan(newPlan);
      addToast?.("Plan created.", "success");
      setNewPlan({ code: "", name: "" });
      load();
    });
  }

  function handleCreateVersion(e) {
    e.preventDefault();
    withBusy(async () => {
      const featureSet = JSON.parse(newVersion.featureSet || "{}");
      const scaleLimits = JSON.parse(newVersion.scaleLimits || "{}");
      await createBillingPlanVersion(newVersion.planId, { feature_set: featureSet, scale_limits: scaleLimits });
      addToast?.("Plan version created (DRAFT).", "success");
      load();
    });
  }

  function handleStatusTransition(e) {
    e.preventDefault();
    withBusy(async () => {
      await transitionPlanVersionStatus(statusTransition.planVersionId, statusTransition.status);
      addToast?.("Plan version status updated.", "success");
      load();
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

      <SectionCard title="Create Plan">
        <form onSubmit={handleCreatePlan} className="flex flex-wrap items-end gap-2">
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Code</label>
            <input required placeholder="e.g. PROFESSIONAL" value={newPlan.code} onChange={(e) => setNewPlan({ ...newPlan, code: e.target.value })} className={inputCls} />
          </div>
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Name</label>
            <input required placeholder="Display name" value={newPlan.name} onChange={(e) => setNewPlan({ ...newPlan, name: e.target.value })} className={inputCls} />
          </div>
          <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Create Plan</button>
        </form>
      </SectionCard>

      <SectionCard title="Create Plan Version (DRAFT)">
        <form onSubmit={handleCreateVersion} className="flex flex-wrap items-end gap-2">
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Plan ID</label>
            <input required type="number" value={newVersion.planId} onChange={(e) => setNewVersion({ ...newVersion, planId: e.target.value })} className={`${inputCls} w-24`} />
          </div>
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Feature Set (JSON)</label>
            <input value={newVersion.featureSet} onChange={(e) => setNewVersion({ ...newVersion, featureSet: e.target.value })} className={`${inputCls} w-64`} />
          </div>
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Scale Limits (JSON)</label>
            <input value={newVersion.scaleLimits} onChange={(e) => setNewVersion({ ...newVersion, scaleLimits: e.target.value })} className={`${inputCls} w-64`} />
          </div>
          <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Create Version</button>
        </form>
      </SectionCard>

      <SectionCard title="Approve / Publish a Plan Version">
        <form onSubmit={handleStatusTransition} className="flex flex-wrap items-end gap-2">
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Plan Version ID</label>
            <input required type="number" value={statusTransition.planVersionId} onChange={(e) => setStatusTransition({ ...statusTransition, planVersionId: e.target.value })} className={`${inputCls} w-32`} />
          </div>
          <div>
            <label className="block text-xs text-foreground-muted mb-1">Transition To</label>
            <select value={statusTransition.status} onChange={(e) => setStatusTransition({ ...statusTransition, status: e.target.value })} className={inputCls}>
              <option value="APPROVED">APPROVED (from DRAFT)</option>
              <option value="PUBLISHED">PUBLISHED (from APPROVED)</option>
            </select>
          </div>
          <button type="submit" disabled={busy} className={btnCls}>Transition</button>
        </form>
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
