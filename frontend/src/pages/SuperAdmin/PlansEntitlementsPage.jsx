import { useCallback, useEffect, useMemo, useState } from "react";
import { Layers, RefreshCcw, Plus, Check, X } from "lucide-react";
import StatusPill from "../../components/StatusPill";
import ReasonDialog from "../../components/superAdmin/ReasonDialog";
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
  listEntitlementOverrides,
  createEntitlementOverride,
  getEntitlementSummary,
  proposePriceItem,
  removeEntitlementOverride,
  listAllSubscriptions,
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

// C1/C5: every limit is a number OR Unlimited, every feature is On or Off, and ALL of them are required - there is no
// "Not set" (an empty value must never be saved as unlimited). Laid out as Limits | Features in two aligned columns.
// `values[key]` = { mode: "number" | "unlimited", value } for a limit, true / false for a feature.
function defaultFor(k, cell) {
  if (k.kind === "boolean") return cell ? cell.state === "yes" : false;
  if (!cell || cell.state === "na") return { mode: "number", value: "" };
  if (cell.state === "unlimited") return { mode: "unlimited", value: "" };
  if (cell.state === "limit") return { mode: "number", value: String(cell.value) };
  return { mode: "number", value: "0" };
}
const initialPlanValues = (keys, cells) => Object.fromEntries(keys.map((k) => [k.key, defaultFor(k, cells?.[k.key])]));
const valueOf = (k, values) => (values[k.key] === undefined ? defaultFor(k, null) : values[k.key]);
const limitMissing = (k, values) => { const v = valueOf(k, values); return v.mode === "number" && String(v.value).trim() === ""; };

function planPayload(keys, values) {
  const out = {};
  for (const k of keys) {
    const v = valueOf(k, values);
    if (k.kind === "boolean") out[k.key] = v ? "on" : "off";
    else out[k.key] = v.mode === "unlimited" ? "unlimited" : Number(v.value);
  }
  return out;
}

function LimitFields({ keys, values, onChange }) {
  const set = (key, v) => onChange({ ...values, [key]: v });
  const limits = keys.filter((k) => k.kind !== "boolean");
  const features = keys.filter((k) => k.kind === "boolean");
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <fieldset>
        <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-foreground-muted">Limits</legend>
        <p className="mb-3 text-xs text-foreground-muted">A whole number (0 = none) or Unlimited. Required.</p>
        <div className="space-y-3">
          {limits.map((k) => {
            const v = valueOf(k, values);
            return (
              <div key={k.key} className="grid grid-cols-[1fr_auto] items-center gap-3">
                <label htmlFor={`lf-${k.key}`} className="text-sm text-foreground" title={k.help || undefined}>
                  {k.label}
                  {k.help && <span className="block text-xs text-foreground-muted">{k.help}</span>}
                </label>
                <div className="flex items-center gap-2">
                  <input id={`lf-${k.key}`} type="number" min="0" step="1" required={v.mode === "number"} disabled={v.mode === "unlimited"}
                    value={v.mode === "unlimited" ? "" : v.value} placeholder={v.mode === "unlimited" ? "∞" : "Number"}
                    onChange={(e) => set(k.key, { mode: "number", value: e.target.value })}
                    className={`${inputCls} w-24 ${limitMissing(k, values) ? "border-error" : ""}`} />
                  <label className="inline-flex items-center gap-1 text-xs text-foreground-secondary">
                    <input type="checkbox" checked={v.mode === "unlimited"}
                      onChange={(e) => set(k.key, e.target.checked ? { mode: "unlimited", value: "" } : { mode: "number", value: "" })} />
                    Unlimited
                  </label>
                </div>
              </div>
            );
          })}
        </div>
      </fieldset>
      <fieldset>
        <legend className="mb-2 text-xs font-semibold uppercase tracking-wider text-foreground-muted">Features</legend>
        <p className="mb-3 text-xs text-foreground-muted">On or Off. Required.</p>
        <div className="space-y-3">
          {features.map((k) => {
            const on = valueOf(k, values) === true;
            return (
              <div key={k.key} className="grid grid-cols-[1fr_auto] items-center gap-3">
                <span className="text-sm text-foreground" title={k.help || undefined}>
                  {k.label}
                  {k.help && <span className="block text-xs text-foreground-muted">{k.help}</span>}
                </span>
                <button type="button" role="switch" aria-checked={on} aria-label={`${k.label}: ${on ? "On" : "Off"}`} onClick={() => set(k.key, !on)}
                  className={`relative h-6 w-11 rounded-full transition-colors ${on ? "bg-primary" : "bg-border"}`}>
                  <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-all ${on ? "left-[22px]" : "left-0.5"}`} />
                </button>
              </div>
            );
          })}
        </div>
      </fieldset>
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

  const [overrideOrgId, setOverrideOrgId] = useState("");
  const [priceForm, setPriceForm] = useState({ code: "", currency: "", amount: "", reason: "" });
  const [overrides, setOverrides] = useState([]);
  const [orgQuery, setOrgQuery] = useState("");
  const [orgHits, setOrgHits] = useState([]);
  const [orgSummary, setOrgSummary] = useState(null);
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

  const limitsPayload = (limits) => planPayload(matrix.keys, limits);
  const anyMissing = (limits) => matrix.keys.some((k) => k.kind !== "boolean" && limitMissing(k, limits));

  function handleCreatePlan(e) {
    e.preventDefault();
    if (anyMissing(newPlan.limits)) { addToast?.("Every limit needs a number or Unlimited.", "error"); return; }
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

  function proposePrice(e) {
    e.preventDefault();
    const plan = matrix.columns.find((c) => c.kind === "plan" && c.plan_code === priceForm.code);
    const live = (plan?.published_prices || []).find((p) => p.currency === priceForm.currency);
    withBusy(async () => {
      await proposePriceItem({ component_type: priceForm.code, currency: priceForm.currency, unit_amount: priceForm.amount,
        reason: priceForm.reason, replaces_item_id: live ? live.id : null });
      addToast?.("Price proposed. A different Super Admin must approve and publish it.", "success");
      setPriceForm({ code: "", currency: "", amount: "", reason: "" });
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
    if (anyMissing(editing.limits)) { addToast?.("Every limit needs a number or Unlimited.", "error"); return; }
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

  function loadOverrides(orgId = overrideOrgId) {
    withBusy(async () => {
      const [res, sum] = await Promise.all([listEntitlementOverrides(orgId), getEntitlementSummary(orgId)]);
      setOverrides(res || []);
      setOrgSummary(sum);
    });
  }

  // C6: find the organization by name, code, country or email - never by typing a database id.
  const searchOrgs = useCallback(async (text) => {
    setOrgQuery(text);
    if (text.trim().length < 2) { setOrgHits([]); return; }
    try {
      const res = await listAllSubscriptions({ search: text.trim(), include_test: true });
      setOrgHits((res.subscriptions || []).slice(0, 8));
    } catch { setOrgHits([]); }
  }, []);

  function pickOrg(row) {
    setOverrideOrgId(String(row.organization_id));
    setOrgQuery(`${row.organization_name} (${row.organization_code})`);
    setOrgHits([]);
    loadOverrides(row.organization_id);
  }

  const [removing, setRemoving] = useState(null);
  async function confirmRemoveOverride(reason) {
    await removeEntitlementOverride(overrideOrgId, removing.id, reason);
    addToast?.("Override removed.", "success");
    loadOverrides();
  }
  const featureLabel = (key) => matrix.keys.find((k) => k.key === key)?.label || key;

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
                      {k.enforced !== false && k.mode === "warn" && (
                        <span className="ml-2 rounded bg-warning/10 px-1.5 py-0.5 text-[10px] text-warning" title="Going over this limit is recorded and the organization sees a banner, but nothing is blocked. Change it in Billing settings → Plan limits.">
                          warn only
                        </span>
                      )}
                      {k.enforced !== false && k.mode === "off" && (
                        <span className="ml-2 rounded bg-surface-muted px-1.5 py-0.5 text-[10px] text-foreground-muted">
                          switched off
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
          <h3 className="text-xs font-semibold uppercase tracking-wider text-foreground-muted">Basics</h3>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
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
            <p className="text-xs text-foreground-muted">Two-person rule: you cannot approve or publish your own plan, version or price change. A second Super Admin account must do it (if there is only one, create a second account first). Nothing goes live before that.</p>
          </div>
        </form>
      </SectionCard>

      <SectionCard title="Prices by currency">
        <p className="mb-3 text-xs text-foreground-muted">
          Each currency has its own price, typed in by you. Zoiko never converts one currency into another. A new price is a proposal:
          a different Super Admin approves and publishes it before any customer sees it. To change the INR (or any) price, propose a new amount for that currency.
        </p>
        <form onSubmit={proposePrice} className="flex flex-wrap items-end gap-2">
          <div>
            <label htmlFor="pp-plan" className="block text-xs text-foreground-muted mb-1">Plan</label>
            <select id="pp-plan" required value={priceForm.code} onChange={(e) => setPriceForm({ ...priceForm, code: e.target.value })} className={inputCls}>
              <option value="">Choose…</option>
              {[...new Set(matrix.columns.filter((c) => c.kind === "plan").map((c) => c.plan_code))].map((code) => <option key={code} value={code}>{code}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="pp-cur" className="block text-xs text-foreground-muted mb-1">Currency</label>
            <input id="pp-cur" required maxLength={3} minLength={3} placeholder="INR" value={priceForm.currency} onChange={(e) => setPriceForm({ ...priceForm, currency: e.target.value.toUpperCase() })} className={`${inputCls} w-20`} />
          </div>
          <div>
            <label htmlFor="pp-amt" className="block text-xs text-foreground-muted mb-1">Price per month</label>
            <input id="pp-amt" required type="number" min="0" step="0.01" value={priceForm.amount} onChange={(e) => setPriceForm({ ...priceForm, amount: e.target.value })} className={`${inputCls} w-28`} />
          </div>
          <div>
            <label htmlFor="pp-why" className="block text-xs text-foreground-muted mb-1">Reason (required)</label>
            <input id="pp-why" required minLength={5} value={priceForm.reason} onChange={(e) => setPriceForm({ ...priceForm, reason: e.target.value })} className={inputCls} />
          </div>
          <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Propose price</button>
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
                      {(c.published_prices || []).length > 0
                        ? c.published_prices.map((p) => <div key={p.id}>{p.currency} {p.amount}/mo</div>)
                        : c.monthly_price_usd != null ? <span>${c.monthly_price_usd}/mo</span> : <span className="text-foreground-muted">No price yet</span>}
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
                        {c.status !== "RETIRED" && <button type="button" disabled={busy} onClick={() => setEditing({ column: c, limits: initialPlanValues(matrix.keys, c.cells) })} className="rounded border border-border px-2 py-1 text-xs">Edit (new draft)</button>}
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
            <p className="text-xs text-foreground-muted">Every value starts as the current one. Change what you need; the live version stays as it is until a second Super Admin approves the new draft.</p>
            <LimitFields keys={matrix.keys} values={editing.limits} onChange={(limits) => setEditing({ ...editing, limits })} />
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

      {removing && (
        <ReasonDialog title="Remove override" confirmLabel="Remove override" danger
          body={`The "${featureLabel(removing.feature_key)}" override ends now and the organization goes back to its plan limit. The history is kept.`}
          onConfirm={confirmRemoveOverride} onClose={() => setRemoving(null)} />
      )}
      <SectionCard title="Entitlement Overrides (per organization)">
        <p className="mb-3 text-xs text-foreground-muted">
          A temporary exception to one organization&apos;s plan limits. Every override has an end date and a reason, and is recorded in the audit log.
        </p>
        <div className="relative mb-4 max-w-md">
          <label htmlFor="ov-org" className="block text-xs text-foreground-muted mb-1">Find organization (name, code, email or country)</label>
          <input id="ov-org" autoComplete="off" placeholder="Start typing, e.g. Acme" value={orgQuery}
            onChange={(e) => { setOverrideOrgId(""); setOrgSummary(null); setOverrides([]); searchOrgs(e.target.value); }} className={`${inputCls} w-full`} />
          {orgHits.length > 0 && (
            <ul className="absolute z-10 mt-1 w-full overflow-hidden rounded-lg border border-border bg-surface shadow-lg" role="listbox">
              {orgHits.map((r) => (
                <li key={r.organization_id}>
                  <button type="button" onClick={() => pickOrg(r)} className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-slate-100 dark:hover:bg-white/5">
                    <span><span className="font-medium text-foreground">{r.organization_name}</span> <span className="text-xs text-foreground-muted">{r.organization_code}</span></span>
                    <span className="text-xs text-foreground-muted">{r.jurisdiction || "-"} · {r.plan_wording || r.status}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {orgQuery.trim().length >= 2 && !overrideOrgId && orgHits.length === 0 && <p className="mt-1 text-xs text-foreground-muted">No organization found.</p>}
        </div>

        {orgSummary && (
          <div className="mb-4 rounded-lg border border-border p-3 text-sm">
            <p className="font-medium text-foreground">{orgSummary.name} <span className="text-xs text-foreground-muted">{orgSummary.code} · {orgSummary.country || "no country"}</span></p>
            <p className="text-foreground-secondary">Plan: {orgSummary.plan_name || "none"}{orgSummary.status ? ` (${String(orgSummary.status).toLowerCase()})` : ""}</p>
            {Object.keys(orgSummary.entitlements || {}).length > 0 && (
              <ul className="mt-2 grid gap-x-6 gap-y-1 text-xs text-foreground-secondary sm:grid-cols-2">
                {Object.entries(orgSummary.entitlements).map(([k, v]) => (
                  <li key={k}>{featureLabel(k)}: <span className="text-foreground">{typeof v === "object" && v !== null ? (v.limit_value == null ? (v.enabled === false ? "Off" : "Unlimited / On") : v.limit_value) : String(v)}</span></li>
                ))}
              </ul>
            )}
          </div>
        )}

        {overrideOrgId && (
          <div className="mb-4 overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs uppercase tracking-wider text-foreground-muted">
                <th className="py-1 pr-3">Feature</th><th className="pr-3">Value</th><th className="pr-3">Reason</th><th className="pr-3">Granted by</th><th className="pr-3">Granted</th><th className="pr-3">Ends</th><th className="pr-3">Status</th><th />
              </tr></thead>
              <tbody>
                {overrides.length === 0 && <tr><td colSpan={8} className="py-3 text-foreground-muted">No overrides for this organization.</td></tr>}
                {overrides.map((o) => (
                  <tr key={o.id} className="border-t border-border align-top">
                    <td className="py-2 pr-3">{featureLabel(o.feature_key)}</td>
                    <td className="pr-3 whitespace-nowrap">{o.limit_value == null ? "Unlimited / On" : o.limit_value === 0 ? "0 / Off" : o.limit_value}</td>
                    <td className="pr-3">{o.reason}{o.removed_reason && <span className="block text-xs text-foreground-muted">Removed: {o.removed_reason}</span>}</td>
                    <td className="pr-3 whitespace-nowrap">{o.granted_by || "-"}</td>
                    <td className="pr-3 whitespace-nowrap">{new Date(o.created_at).toLocaleDateString()}</td>
                    <td className="pr-3 whitespace-nowrap">{new Date(o.expires_at).toLocaleDateString()}</td>
                    <td className="pr-3 capitalize">{o.status}</td>
                    <td>{o.status === "active" && <button type="button" disabled={busy} onClick={() => setRemoving(o)} className="underline text-error disabled:opacity-40">Remove</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {overrideOrgId && (
          <form onSubmit={handleCreateOverride} className="flex flex-wrap items-end gap-2">
            <div>
              <label htmlFor="ov-key" className="block text-xs text-foreground-muted mb-1">What to change</label>
              <select id="ov-key" required value={newOverride.featureKey} onChange={(e) => setNewOverride({ ...newOverride, featureKey: e.target.value })} className={inputCls}>
                <option value="">Choose…</option>
                {matrix.keys.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="ov-val" className="block text-xs text-foreground-muted mb-1">New value (empty = Unlimited / On, 0 = Off)</label>
              <input id="ov-val" type="number" min="0" step="1" value={newOverride.limitValue} onChange={(e) => setNewOverride({ ...newOverride, limitValue: e.target.value })} className={`${inputCls} w-40`} />
            </div>
            <div>
              <label htmlFor="ov-reason" className="block text-xs text-foreground-muted mb-1">Reason (required)</label>
              <input id="ov-reason" required minLength={5} value={newOverride.reason} onChange={(e) => setNewOverride({ ...newOverride, reason: e.target.value })} className={inputCls} />
            </div>
            <div>
              <label htmlFor="ov-exp" className="block text-xs text-foreground-muted mb-1">Ends on (required)</label>
              <input id="ov-exp" required type="date" value={newOverride.expiresAt} onChange={(e) => setNewOverride({ ...newOverride, expiresAt: e.target.value })} className={inputCls} />
            </div>
            <button type="submit" disabled={busy} className={btnCls}><Plus size={14} /> Add override</button>
          </form>
        )}
      </SectionCard>
    </div>
  );
}
