import { useEffect, useState } from "react";
import Modal from "../Modal";
import ReasonDialog from "./ReasonDialog";
import SetByLine from "./SetByLine";
import { confirmDunningWording, getDunningWording, saveDunningWording, sendDunningWordingTest } from "../../service/commandCenterService";

// G3: preview, edit and CONFIRM the four dunning emails. Customers only ever receive the confirmed wording; dunning
// notices cannot be switched on until it has been confirmed once. Placeholders such as {date} must be kept.
const KINDS = ["REMINDER", "PRE_DUE_REMINDER", "WARNING", "RESTRICTED"];
const FIELD_LABEL = { subject: "Subject", heading: "Heading", intro: "First line (followed by the organization name)", consequence: "What happens next" };
const HELP = { PRE_DUE_REMINDER: "Keep {number} and {date}.", WARNING: "Keep {date} and {loss}.", RESTRICTED: "Keep {loss}." };

export default function DunningWordingDialog({ onClose, onChanged }) {
  const [st, setSt] = useState(null);
  const [edits, setEdits] = useState({});
  const [error, setError] = useState("");
  const [ask, setAsk] = useState(null);   // "save" | "confirm"
  const [note, setNote] = useState("");
  const sendTest = async (kind) => {
    setNote("");
    try { const r = await sendDunningWordingTest(kind); setNote(`Test email sent to ${r.sent_to} (only you).`); }
    catch (e) { setNote(e?.message || "Could not send the test."); }
  };

  const load = () => getDunningWording().then((d) => { setSt(d); setEdits({}); }).catch((e) => setError(e?.message || "Could not load the wording."));
  useEffect(() => { load(); }, []);

  const value = (k, f) => edits[k]?.[f] ?? st.draft[k][f];
  const set = (k, f, v) => setEdits((e) => ({ ...e, [k]: { ...(e[k] || {}), [f]: v } }));
  const dirty = Object.keys(edits).length > 0;

  const doSave = async (reason) => { setSt(await saveDunningWording(edits, reason)); setEdits({}); onChanged?.(); };
  const doConfirm = async (reason) => { setSt(await confirmDunningWording(reason)); onChanged?.(); };

  return (
    <Modal title="Dunning email wording" onClose={onClose} maxWidth="max-w-4xl">
      {!st && !error && <p className="text-sm text-foreground-muted">Loading…</p>}
      {error && <p role="alert" className="text-sm text-error">{error}</p>}
      {st && (
        <div className="space-y-4">
          <p className={`rounded-lg border p-3 text-sm ${st.unconfirmed_changes || !st.confirmed ? "border-warning bg-warning/10" : "border-success/40 bg-success-light"}`}>
            {!st.confirmed && "The wording has not been confirmed yet. Read the four emails below, change anything you like, then confirm. Dunning notices cannot be switched on before that."}
            {st.confirmed && st.unconfirmed_changes && "You have changes that are saved as a draft but not confirmed. Customers still receive the last confirmed wording."}
            {st.confirmed && !st.unconfirmed_changes && `Confirmed ${new Date(st.confirmed_at).toLocaleDateString()}. This is what customers receive.`}
          </p>
          {note && <p role="status" className="text-xs text-foreground-secondary">{note}</p>}
          <SetByLine setBy={st.set_by} />
          {KINDS.map((k) => {
            const pv = st.preview.find((p) => p.kind === k);
            return (
              <section key={k} className="grid gap-4 rounded-lg border border-border p-3 md:grid-cols-2">
                <div className="space-y-2">
                  <h4 className="text-sm font-semibold text-foreground">{st.labels[k]}</h4>
                  {HELP[k] && <p className="text-xs text-foreground-muted">{HELP[k]}</p>}
                  {["subject", "heading", "intro", "consequence"].map((f) => (
                    <div key={f}>
                      <label htmlFor={`dw-${k}-${f}`} className="block text-xs text-foreground-muted">{FIELD_LABEL[f]}</label>
                      <input id={`dw-${k}-${f}`} value={value(k, f)} maxLength={400} onChange={(e) => set(k, f, e.target.value)}
                             className="w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-sm text-foreground" />
                    </div>
                  ))}
                </div>
                <div className="rounded-lg bg-surface-muted p-3 text-sm" aria-label="Preview">
                  <p className="text-xs uppercase tracking-wide text-foreground-muted">Preview (sample values, saved draft)</p>
                  <p className="mt-1 text-xs text-foreground-secondary">Subject: {pv.subject}</p>
                  <p className="mt-2 font-semibold text-foreground">{pv.heading}</p>
                  <p className="mt-1 text-foreground-secondary">{pv.intro}</p>
                  <p className="mt-1 text-foreground-secondary">{pv.consequence}</p>
                  <button type="button" onClick={() => sendTest(k)} disabled={dirty} title={dirty ? "Save your draft first" : "Sends the saved draft to you only"}
                          className="mt-3 rounded-lg border border-border px-2 py-1 text-xs font-medium disabled:opacity-40">Send test to me</button>
                </div>
              </section>
            );
          })}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-2 text-sm">Close</button>
            <button type="button" disabled={!dirty} onClick={() => setAsk("save")} className="rounded-lg border border-border px-3 py-2 text-sm font-medium disabled:opacity-40">Save draft</button>
            <button type="button" disabled={dirty || (st.confirmed && !st.unconfirmed_changes)} onClick={() => setAsk("confirm")}
                    title={dirty ? "Save your draft first" : undefined}
                    className="rounded-lg bg-primary px-3 py-2 text-sm font-semibold text-white disabled:opacity-40">Confirm wording</button>
          </div>
        </div>
      )}
      {ask === "save" && <ReasonDialog title="Save draft wording" confirmLabel="Save draft" onConfirm={doSave} onClose={() => setAsk(null)} />}
      {ask === "confirm" && <ReasonDialog title="Confirm wording" confirmLabel="Confirm wording"
        body="Customers will receive exactly this wording from now on." onConfirm={doConfirm} onClose={() => setAsk(null)} />}
    </Modal>
  );
}
