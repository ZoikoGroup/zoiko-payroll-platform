import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CreditCard } from "lucide-react";
import { Row, Section } from "./OrganizationDetailDrawer";
import { getOrganizationPlanLimits, setTestOrgFlag } from "../../service/commandCenterService";
import { formatBillingDate } from "../../utils/billingDates";
import { TestBadge } from "./TestOrgControls";

// D3: the Overview tab of the organization drawer on the Subscriptions page: the billing facts of one organization on one
// screen, plus the (audited) test-organization switch. All values come from the server's registry row.
export default function SubscriptionOverview({ row, onChanged, addToast }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [limits, setLimits] = useState(null);

  useEffect(() => {
    let live = true;
    getOrganizationPlanLimits(row.organization_id)
      .then((r) => { if (live) setLimits(r.items || []); })
      .catch(() => { if (live) setLimits([]); });
    return () => { live = false; };
  }, [row.organization_id]);

  const flip = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (reason.trim().length < 5) { addToast?.("Give a reason of at least 5 characters.", "error"); return; }
    setBusy(true);
    try {
      await setTestOrgFlag(row.organization_id, !row.is_test_org, reason.trim());
      addToast?.(row.is_test_org ? "No longer a test organization." : "Marked as a test organization.", "success");
      setAsking(false); setReason("");
      onChanged?.();
    } catch (err) {
      addToast?.(err?.message || "Could not change the test flag.", "error");
    } finally { setBusy(false); }
  };

  const money = row.invoice_count > 0 ? `${row.paid_invoice_count} paid of ${row.invoice_count}` : "Not billed yet";
  const limitText = (l) => {
    if (l.kind === "boolean") return l.included ? "Included" : (l.usage > 0 ? `Not included (${l.usage} in use)` : "Not included");
    if (!l.included) return `${l.usage ?? 0} / none in plan`;
    return `${l.usage ?? 0} / ${l.limit === null ? "Unlimited" : l.limit}`;
  };
  return (
    <>
      {limits && limits.length > 0 && (
        <Section icon={CreditCard} title="Usage vs plan limits">
          {limits.map((l) => (
            <Row key={l.key} label={l.label}
                 value={<span className={l.over_limit ? "font-semibold text-error" : ""}>{limitText(l)}{l.over_limit ? " ⚠" : ""}
                   {l.over_limit && <span className="ml-2 text-xs font-normal text-foreground-muted">({l.mode === "enforce" ? "blocked" : l.mode === "warn" ? "warn only" : "not checked"})</span>}</span>} />
          ))}
        </Section>
      )}
      <Section icon={CreditCard} title="Subscription">
        <Row label="Status" value={row.segment_label} />
        <Row label="Plan" value={row.plan_wording || row.plan_name || row.plan_code || "No plan"} />
        <Row label="Billing currency" value={row.billing_currency || "Not set yet"} />
        <Row label="Billing route" value={row.billing_route} />
        <Row label="Period" value={row.current_period_end ? `${formatBillingDate(row.current_period_start)} to ${formatBillingDate(row.current_period_end)}` : null} />
        <Row label="Next charge" value={row.next_charge_date ? formatBillingDate(row.next_charge_date) : null} />
        <Row label="Invoices" value={money} />
        <Row label="Last invoice" value={row.last_invoice_at ? formatBillingDate(row.last_invoice_at) : "Not billed yet"} />
        <Row label="Dunning" value={row.dunning_stage ? row.dunning_stage.replaceAll("_", " ").toLowerCase() : "Not in dunning"} />
        <Row label="Countries" value={row.countries_used != null ? `${row.countries_used} used of ${row.countries_limit ?? "unlimited"}` : null} />
      </Section>
      <p className="mb-4 flex flex-wrap gap-3 text-sm">
        <Link to="/super-admin/order-forms" className="text-primary underline">Order forms</Link>
        <Link to="/super-admin/revenue-collections" className="text-primary underline">Invoices &amp; collections</Link>
      </p>
      <section className="rounded-lg border border-border p-3">
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-foreground-muted">Test organization {row.is_test_org && <TestBadge show />}</h4>
        <p className="mb-2 text-xs text-foreground-muted">
          Test organizations are left out of revenue, MRR and the subscription cards. A test organization with real activity (paid invoice, approved payroll run) cannot be used for test data filling.
        </p>
        {!asking ? (
          <button type="button" onClick={() => setAsking(true)} className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground-secondary hover:bg-surface-muted">
            {row.is_test_org ? "Unmark as test organization" : "Mark as test organization"}
          </button>
        ) : (
          <form onSubmit={flip} className="space-y-2">
            <label htmlFor="so-reason" className="block text-xs text-foreground-muted">Reason (required, audited)</label>
            <input id="so-reason" autoFocus required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground" />
            <div className="flex gap-2">
              <button type="submit" disabled={busy} className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Confirm</button>
              <button type="button" onClick={() => setAsking(false)} className="rounded-lg border border-border px-3 py-1.5 text-xs">Cancel</button>
            </div>
          </form>
        )}
      </section>
    </>
  );
}
