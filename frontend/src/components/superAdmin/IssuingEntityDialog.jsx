import { useEffect, useState } from "react";
import Modal from "../Modal";
import SetByLine from "./SetByLine";
import { getIssuingEntities, updateIssuingEntities } from "../../service/commandCenterService";

// G2: one or more issuing entities. A new document uses the entity serving the customer's country, else the one that
// bills the document's currency, else the default. Documents already issued never change.
const split = (text, sep) => text.split(sep).map((s) => s.trim()).filter(Boolean);
const field = "mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground";
const COMMON_CURRENCIES = ["USD", "EUR", "GBP", "INR", "SGD", "AUD", "CAD", "AED", "JPY", "ZAR", "MXN", "BRL"];

const blank = () => ({ id: null, legal_name: "", address: "", tax_id: "", countries: "", currencies: [], extraCurrencies: "", bank: "", is_default: false });
const toForm = (e) => ({
  id: e.id, legal_name: e.legal_name, address: e.address_lines.join("\n"), tax_id: e.tax_id || "", countries: e.countries.join(", "),
  currencies: e.currencies.filter((c) => COMMON_CURRENCIES.includes(c)), extraCurrencies: e.currencies.filter((c) => !COMMON_CURRENCIES.includes(c)).join(", "),
  bank: (e.bank_details || []).join("\n"), is_default: !!e.is_default,
});
const toPayload = (f) => ({
  id: f.id, legal_name: f.legal_name, address_lines: split(f.address, "\n"), tax_id: f.tax_id, countries: split(f.countries, ","),
  currencies: [...f.currencies, ...split(f.extraCurrencies.toUpperCase(), ",")], bank_details: split(f.bank, "\n"), is_default: f.is_default,
});

export default function IssuingEntityDialog({ onClose, onSaved }) {
  const [loaded, setLoaded] = useState(false);
  const [items, setItems] = useState([]);
  const [setBy, setSetBy] = useState(null);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getIssuingEntities()
      .then((res) => { if (!live) return; setItems(res.entities.map(toForm)); setSetBy(res.set_by); setLoaded(true); })
      .catch((e) => live && setError(e?.message || "Could not load the issuing entities."));
    return () => { live = false; };
  }, []);

  const patch = (i, p) => setItems((list) => list.map((x, j) => (j === i ? { ...x, ...p } : x)));
  const setDefault = (i) => setItems((list) => list.map((x, j) => ({ ...x, is_default: j === i })));
  const remove = (i) => setItems((list) => { const next = list.filter((_, j) => j !== i); if (next.length && !next.some((x) => x.is_default)) next[0] = { ...next[0], is_default: true }; return next; });
  const add = () => setItems((list) => [...list, { ...blank(), is_default: list.length === 0 }]);
  const toggleCur = (i, c) => patch(i, { currencies: items[i].currencies.includes(c) ? items[i].currencies.filter((x) => x !== c) : [...items[i].currencies, c] });

  const save = async (e) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      const res = await updateIssuingEntities(items.map(toPayload), reason);
      onSaved?.(res.entities);
      onClose();
    } catch (err) {
      setError(err?.message || "Could not save the issuing entities.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Issuing entities" onClose={onClose} maxWidth="max-w-3xl">
      {!loaded && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {loaded && (
        <form onSubmit={save} className="space-y-4">
          {items.length === 0 && (
            <p role="status" className="rounded-lg border border-warning/40 bg-warning-light p-3 text-sm text-foreground">
              Issuing entity not configured. Invoices, credit notes and order forms currently print a generic seller and a warning.
              Add the legal details of the company that issues them.
            </p>
          )}
          <p className="text-sm text-foreground-muted">
            A new document uses the entity that serves the customer&apos;s country; if none does, the one that bills the document&apos;s currency; otherwise the default.
            Documents already issued never change.
          </p>
          {items.map((f, i) => (
            <fieldset key={f.id ?? `new-${i}`} className="space-y-3 rounded-lg border border-border p-3">
              <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-foreground-muted">
                Entity {i + 1}{f.is_default ? " · Default" : ""}
              </legend>
              <div>
                <label htmlFor={`ie-name-${i}`} className="block text-sm font-medium text-foreground">Legal name</label>
                <input id={`ie-name-${i}`} required value={f.legal_name} onChange={(e) => patch(i, { legal_name: e.target.value })} className={field} />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor={`ie-address-${i}`} className="block text-sm font-medium text-foreground">Registered address (one line per row)</label>
                  <textarea id={`ie-address-${i}`} required rows={3} value={f.address} onChange={(e) => patch(i, { address: e.target.value })} className={field} />
                </div>
                <div>
                  <label htmlFor={`ie-bank-${i}`} className="block text-sm font-medium text-foreground">Bank-transfer details (printed on manual invoices)</label>
                  <textarea id={`ie-bank-${i}`} rows={3} value={f.bank} onChange={(e) => patch(i, { bank: e.target.value })} placeholder={"Bank name\nAccount / IBAN\nSWIFT / sort code"} className={field} />
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor={`ie-tax-${i}`} className="block text-sm font-medium text-foreground">Tax / registration ID</label>
                  <input id={`ie-tax-${i}`} value={f.tax_id} onChange={(e) => patch(i, { tax_id: e.target.value })} className={field} />
                </div>
                <div>
                  <label htmlFor={`ie-countries-${i}`} className="block text-sm font-medium text-foreground">Countries served</label>
                  <input id={`ie-countries-${i}`} value={f.countries} onChange={(e) => patch(i, { countries: e.target.value })} placeholder="Singapore, India" className={field} />
                </div>
              </div>
              <div>
                <span className="block text-sm font-medium text-foreground">Currencies</span>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {COMMON_CURRENCIES.map((c) => (
                    <button key={c} type="button" aria-pressed={f.currencies.includes(c)} onClick={() => toggleCur(i, c)}
                      className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${f.currencies.includes(c) ? "border-primary bg-primary text-white" : "border-border text-foreground-secondary"}`}>{c}</button>
                  ))}
                  <input aria-label="Other currencies" value={f.extraCurrencies} onChange={(e) => patch(i, { extraCurrencies: e.target.value })} placeholder="Others, e.g. CHF, SEK"
                    className="w-40 rounded-lg border border-border bg-surface px-2 py-0.5 text-xs text-foreground" />
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-sm text-foreground">
                  <input type="radio" name="ie-default" checked={f.is_default} onChange={() => setDefault(i)} /> Default entity
                </label>
                <button type="button" onClick={() => remove(i)} className="text-xs text-error underline">Remove this entity</button>
              </div>
            </fieldset>
          ))}
          <button type="button" onClick={add} className="rounded-lg border border-border px-3 py-1.5 text-sm font-medium text-foreground-secondary hover:bg-surface-muted">+ Add an entity</button>
          <div>
            <label htmlFor="ie-reason" className="block text-sm font-medium text-foreground">Reason for change</label>
            <input id="ie-reason" required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="Recorded in the audit trail" className={field} />
          </div>
          <SetByLine setBy={setBy} />
          {error && <p role="alert" className="text-sm text-error">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-sm text-foreground-secondary hover:bg-surface-muted">Cancel</button>
            <button type="submit" disabled={saving || items.length === 0} className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60">
              {saving ? "Saving…" : "Save issuing entities"}
            </button>
          </div>
        </form>
      )}
      {!loaded && error && <p role="alert" className="text-sm text-error">{error}</p>}
    </Modal>
  );
}
