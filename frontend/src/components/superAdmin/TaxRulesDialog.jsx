import { useEffect, useState } from "react";
import Modal from "../Modal";
import SetByLine from "./SetByLine";
import { getTaxRules, updateTaxRules } from "../../service/commandCenterService";

// H1: the Super Admin's tax rules. Zoiko never invents a rate: with no matching rule a document shows "Tax (not configured)" at 0.
// A rule affects only documents issued on or after its effective date; issued documents never change.
const field = "mt-1 w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-sm text-foreground";
const blank = (entityId) => ({ entity_id: entityId, customer_country: "", tax_name: "", rate_percent: "", applies_to: "same_country", reverse_charge_note: "", effective_from: "" });

export default function TaxRulesDialog({ onClose, onSaved }) {
  const [state, setState] = useState(null);
  const [rules, setRules] = useState([]);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getTaxRules().then((r) => { if (live) { setState(r); setRules(r.rules.map(({ id: _id, ...rest }) => rest)); } })
      .catch((e) => live && setError(e?.message || "Could not load the tax rules."));
    return () => { live = false; };
  }, []);

  const patch = (i, p) => setRules((l) => l.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const save = async (e) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true); setError("");
    try { const r = await updateTaxRules(rules.map((x) => ({ ...x, entity_id: Number(x.entity_id) })), reason); onSaved?.(r.rules); onClose(); }
    catch (err) { setError(err?.message || "Could not save the tax rules."); }
    finally { setSaving(false); }
  };
  const entities = state?.entities || [];

  return (
    <Modal title="Tax rules" onClose={onClose} maxWidth="max-w-4xl">
      {!state && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {state && (
        <form onSubmit={save} className="space-y-4">
          <p className="text-sm text-foreground-muted">
            You enter every rate; Zoiko never guesses one. With no matching rule an invoice shows &ldquo;Tax (not configured)&rdquo; at 0.
            A rule applies only to documents issued on or after its effective date. Issued documents never change.
          </p>
          {entities.length === 0 && <p role="status" className="rounded-lg border border-warning/40 bg-warning-light p-3 text-sm">Add an issuing entity first (Billing settings → Issuing entities). Tax rules belong to an entity.</p>}
          {rules.map((r, i) => (
            <fieldset key={i} className="grid gap-3 rounded-lg border border-border p-3 sm:grid-cols-3">
              <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-foreground-muted">Rule {i + 1}</legend>
              <div>
                <label htmlFor={`tr-ent-${i}`} className="block text-xs text-foreground-muted">Issuing entity</label>
                <select id={`tr-ent-${i}`} required value={r.entity_id} onChange={(e) => patch(i, { entity_id: e.target.value })} className={field}>
                  <option value="">Choose…</option>
                  {entities.map((e) => <option key={e.id} value={e.id}>{e.legal_name}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor={`tr-cty-${i}`} className="block text-xs text-foreground-muted">Customer country (or * for any)</label>
                <input id={`tr-cty-${i}`} required value={r.customer_country} onChange={(e) => patch(i, { customer_country: e.target.value })} placeholder="India" className={field} />
              </div>
              <div>
                <label htmlFor={`tr-eff-${i}`} className="block text-xs text-foreground-muted">Effective from</label>
                <input id={`tr-eff-${i}`} required type="date" value={r.effective_from} onChange={(e) => patch(i, { effective_from: e.target.value })} className={field} />
              </div>
              <div>
                <label htmlFor={`tr-name-${i}`} className="block text-xs text-foreground-muted">Tax name</label>
                <input id={`tr-name-${i}`} required maxLength={40} value={r.tax_name} onChange={(e) => patch(i, { tax_name: e.target.value })} placeholder="GST, VAT…" className={field} />
              </div>
              <div>
                <label htmlFor={`tr-rate-${i}`} className="block text-xs text-foreground-muted">Rate (%)</label>
                <input id={`tr-rate-${i}`} required type="number" min="0" max="100" step="0.001" value={r.rate_percent} onChange={(e) => patch(i, { rate_percent: e.target.value })} className={field} />
              </div>
              <div>
                <label htmlFor={`tr-app-${i}`} className="block text-xs text-foreground-muted">Applies to</label>
                <select id={`tr-app-${i}`} value={r.applies_to} onChange={(e) => patch(i, { applies_to: e.target.value })} className={field}>
                  <option value="same_country">Same country only (customers in the entity&apos;s countries)</option>
                  <option value="all">All customers</option>
                </select>
              </div>
              <div className="sm:col-span-3">
                <label htmlFor={`tr-rc-${i}`} className="block text-xs text-foreground-muted">Reverse-charge note for cross-border business customers (printed when no tax is charged and the customer has a tax ID; optional)</label>
                <input id={`tr-rc-${i}`} maxLength={300} value={r.reverse_charge_note} onChange={(e) => patch(i, { reverse_charge_note: e.target.value })} className={field} />
              </div>
              <div className="sm:col-span-3 text-right">
                <button type="button" onClick={() => setRules((l) => l.filter((_, j) => j !== i))} className="text-xs text-error underline">Remove this rule</button>
              </div>
            </fieldset>
          ))}
          <button type="button" disabled={entities.length === 0} onClick={() => setRules((l) => [...l, blank(entities[0]?.id ?? "")])}
            className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium text-foreground-secondary hover:bg-surface-muted disabled:opacity-40">+ Add a rule</button>
          <div>
            <label htmlFor="tr-reason" className="block text-sm font-medium text-foreground">Reason for change</label>
            <input id="tr-reason" required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Recorded in the audit trail" className={field} />
          </div>
          <SetByLine setBy={state.set_by} />
          {error && <p role="alert" className="text-sm text-error">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-sm">Cancel</button>
            <button type="submit" disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-60">{saving ? "Saving…" : "Save tax rules"}</button>
          </div>
        </form>
      )}
      {!state && error && <p role="alert" className="text-sm text-error">{error}</p>}
    </Modal>
  );
}
