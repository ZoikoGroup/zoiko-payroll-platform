import { useEffect, useState } from "react";
import Modal from "../Modal";
import { getIssuingEntity, updateIssuingEntity } from "../../service/commandCenterService";

const split = (text, sep) => text.split(sep).map((s) => s.trim()).filter(Boolean);
const field = "mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-foreground";

export default function IssuingEntityDialog({ onClose, onSaved }) {
  const [loaded, setLoaded] = useState(false);
  const [configured, setConfigured] = useState(false);
  const [form, setForm] = useState({ legal_name: "", address: "", tax_id: "", countries: "", currencies: "" });
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getIssuingEntity()
      .then((res) => {
        if (!live) return;
        setConfigured(res.configured);
        if (res.entity) {
          setForm({
            legal_name: res.entity.legal_name,
            address: res.entity.address_lines.join("\n"),
            tax_id: res.entity.tax_id || "",
            countries: res.entity.countries.join(", "),
            currencies: res.entity.currencies.join(", "),
          });
        }
        setLoaded(true);
      })
      .catch((e) => live && setError(e?.message || "Could not load the issuing entity."));
    return () => { live = false; };
  }, []);

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const save = async (e) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      const res = await updateIssuingEntity({
        legal_name: form.legal_name,
        address_lines: split(form.address, "\n"),
        tax_id: form.tax_id,
        countries: split(form.countries, ","),
        currencies: split(form.currencies, ","),
      }, reason);
      onSaved?.(res.entity);
      onClose();
    } catch (err) {
      setError(err?.message || "Could not save the issuing entity.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Issuing entity" onClose={onClose} maxWidth="max-w-2xl">
      {!loaded && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {loaded && (
        <form onSubmit={save} className="space-y-4">
          {!configured && (
            <p role="status" className="rounded-lg border border-warning/40 bg-warning-light p-3 text-sm text-foreground">
              Not configured yet. Invoices, credit notes and order forms currently print a generic seller and a
              warning. Enter the legal details of the company that issues them.
            </p>
          )}
          <p className="text-sm text-foreground-muted">
            Printed in the From block of every new document. Documents already issued never change.
          </p>
          <div>
            <label htmlFor="ie-name" className="block text-sm font-medium text-foreground">Legal name</label>
            <input id="ie-name" required value={form.legal_name} onChange={set("legal_name")} className={field} />
          </div>
          <div>
            <label htmlFor="ie-address" className="block text-sm font-medium text-foreground">Registered address (one line per row)</label>
            <textarea id="ie-address" required rows={3} value={form.address} onChange={set("address")} className={field} />
          </div>
          <div>
            <label htmlFor="ie-tax" className="block text-sm font-medium text-foreground">Tax / registration ID</label>
            <input id="ie-tax" value={form.tax_id} onChange={set("tax_id")} className={field} />
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="ie-countries" className="block text-sm font-medium text-foreground">Countries served</label>
              <input id="ie-countries" value={form.countries} onChange={set("countries")} placeholder="Singapore, India" className={field} />
            </div>
            <div>
              <label htmlFor="ie-currencies" className="block text-sm font-medium text-foreground">Currencies</label>
              <input id="ie-currencies" value={form.currencies} onChange={set("currencies")} placeholder="USD, SGD" className={field} />
            </div>
          </div>
          <div>
            <label htmlFor="ie-reason" className="block text-sm font-medium text-foreground">Reason for change</label>
            <input id="ie-reason" required minLength={5} value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="Recorded in the audit trail" className={field} />
          </div>
          {error && <p role="alert" className="text-sm text-error">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-sm text-foreground-secondary hover:bg-surface-muted">Cancel</button>
            <button type="submit" disabled={saving} className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-60">
              {saving ? "Saving…" : "Save issuing entity"}
            </button>
          </div>
        </form>
      )}
      {!loaded && error && <p role="alert" className="text-sm text-error">{error}</p>}
    </Modal>
  );
}
