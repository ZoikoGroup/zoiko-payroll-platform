import { useState } from "react";
import {
  acceptZaParallelDifference, acceptZaParallelImport, explainZaParallelDifference, getZaParallelImport,
  importZaParallel, listZaParallelImports, withdrawZaParallelImport,
} from "../../../service/payrollService";
import { card, useLoad } from "../../../components/jurisdiction/southAfrica/zaFormat";
import { Table } from "../../../components/jurisdiction/southAfrica/zaShared";
import ConfirmDialog from "../../../components/ConfirmDialog";
import {
  compactButton as btn, compactInput as input, compactPrimaryButton as btnPrimary, formatDate, formatMoney, statusLabel,
} from "./reportsUi";

// South Africa G6 parallel payroll cycles (ZP-ZA-ENG-001 §13; Phase 10; "ZA" —
// "SA" is Saudi Arabia). An incumbent payroll's results for a committed run are
// compared with Zoiko's frozen payslips (never recomputed). The server refuses
// identifier columns, records who accepts each step (one person may, 2026-12-31) and never calls a
// cycle clean until the owner's materiality threshold (decision D-4) is
// recorded. Nothing here changes a payslip. ETI is not compared: it is never an
// employee line.

const labelCls = "flex flex-col gap-1 text-[11px] font-semibold text-foreground-muted";
const CONCEPTS = [
  ["gross", "Gross"], ["paye", "PAYE"], ["uif_employee", "UIF (employee)"], ["uif_employer", "UIF (employer)"],
  ["sdl", "SDL"], ["other_deductions", "Other deductions"], ["net", "Net pay"],
];
const CONCEPT_LABELS = Object.fromEntries(CONCEPTS);
const zar = (v) => (v == null || v === "" ? "—" : formatMoney(v, "ZAR"));

function useAction(onDone) {
  const [state, setState] = useState({ busy: false, error: null });
  const act = async (fn) => {
    setState({ busy: true, error: null });
    try {
      const out = await fn();
      setState({ busy: false, error: null });
      onDone?.(out);
      return out;
    } catch (e) {
      setState({ busy: false, error: e?.message || "The action failed." });
      return null;
    }
  };
  return [state, act];
}

function ImportForm({ onImported }) {
  const [form, setForm] = useState({ payrollRunId: "", sourceLabel: "", csv: "", employeeCode: "",
    ...Object.fromEntries(CONCEPTS.map(([k]) => [k, ""])) });
  const [state, act] = useAction(onImported);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const headers = (form.csv.split(/\r?\n/)[0] || "").split(",").map((h) => h.trim()).filter(Boolean);
  const submit = () => act(() => importZaParallel({
    payrollRunId: Number(form.payrollRunId), sourceLabel: form.sourceLabel, csv: form.csv,
    columnMapping: Object.fromEntries([["employeeCode", form.employeeCode],
      ...CONCEPTS.map(([k]) => [k, form[k]]).filter(([, v]) => v)]),
  }));
  const pick = (k) => (
    <select className={input} value={form[k]} onChange={set(k)}>
      <option value="">—</option>
      {headers.map((h) => <option key={h} value={h}>{h}</option>)}
    </select>
  );
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
        <label className={labelCls}>Committed run id
          <input className={input} value={form.payrollRunId} onChange={set("payrollRunId")} inputMode="numeric" />
        </label>
        <label className={labelCls}>Incumbent payroll / bureau
          <input className={input} value={form.sourceLabel} onChange={set("sourceLabel")} maxLength={120} />
        </label>
      </div>
      <label className={labelCls}>Incumbent results (CSV with a header row; employee code, no ID / tax / bank numbers)
        <textarea className={`${input} h-28 font-mono`} value={form.csv} onChange={set("csv")} />
      </label>
      {headers.length > 0 && (
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <label className={labelCls}>Employee code column{pick("employeeCode")}</label>
          {CONCEPTS.map(([k, l]) => <label key={k} className={labelCls}>{l}{pick(k)}</label>)}
        </div>
      )}
      <button type="button" className={btnPrimary} onClick={submit}
        disabled={state.busy || !form.payrollRunId || !form.sourceLabel || !form.csv || !form.employeeCode}>
        Import and compare
      </button>
      {state.error && <p role="alert" className="text-[12px] text-error">{state.error}</p>}
    </div>
  );
}

function ImportDetail({ importId, onChanged }) {
  const [data, error, loading, reload] = useLoad(() => getZaParallelImport(importId));
  const [reasons, setReasons] = useState({});
  const [withdrawing, setWithdrawing] = useState(false);
  const [state, act] = useAction(() => { reload(); onChanged?.(); });
  if (loading) return <p role="status" className="text-[12px] text-foreground-muted">Loading the cycle…</p>;
  if (error) return <p role="alert" className="text-[12px] text-error">{error}</p>;
  const open = data.status === "OPEN";
  return (
    <div className="mt-2 space-y-2" data-testid="za-parallel-detail">
      <p className="text-[12px] text-foreground">
        {data.sourceLabel} · run #{data.payrollRunId} ({formatDate(data.payDate)}) · {data.matchedCount} matched,
        {" "}{data.unmatchedCount} unmatched · materiality {data.materiality ? zar(data.materiality) : "not recorded"}
      </p>
      <p className={`text-[12px] ${data.clean ? "text-success" : "text-warning"}`} data-testid="za-parallel-clean">
        {data.clean ? "Clean — the cycle can be accepted." : `Not clean: ${data.reason}`}
      </p>
      <Table rows={data.differences} empty="No differences." columns={[
        { label: "Employee", render: (d) => `#${d.employeeId}` },
        { label: "Concept", render: (d) => CONCEPT_LABELS[d.concept] || statusLabel(d.concept) },
        { label: "Zoiko", render: (d) => zar(d.zoikoAmount) },
        { label: "Incumbent", render: (d) => zar(d.incumbentAmount) },
        { label: "Difference", render: (d) => zar(d.delta) },
        { label: "Status", render: (d) => statusLabel(d.status) },
        { label: "Explanation", render: (d) => (open && d.status !== "ACCEPTED" ? (
          <div className="flex gap-1">
            <input className={input} aria-label={`Explanation for employee #${d.employeeId}`} value={reasons[d.id] ?? d.reason ?? ""}
              onChange={(e) => setReasons((r) => ({ ...r, [d.id]: e.target.value }))} />
            <button type="button" className={btn} disabled={state.busy || !(reasons[d.id] ?? "").trim()}
              onClick={() => act(() => explainZaParallelDifference(d.id, reasons[d.id]))}>Explain</button>
            {d.status === "EXPLAINED" && (
              <button type="button" className={btn} disabled={state.busy}
                onClick={() => act(() => acceptZaParallelDifference(d.id))}>Accept</button>
            )}
          </div>
        ) : (d.reason || "—")) },
      ]} />
      {open && (
        <div className="flex gap-2">
          <button type="button" className={btnPrimary} disabled={state.busy || !data.clean}
            onClick={() => act(() => acceptZaParallelImport(importId))}>Accept cycle</button>
          <button type="button" className={btn} disabled={state.busy}
            onClick={() => setWithdrawing(true)}>Withdraw</button>
        </div>
      )}
      {withdrawing && (
        <ConfirmDialog
          title="Withdraw this parallel cycle?"
          message={`${data.sourceLabel} · run #${data.payrollRunId}. A withdrawn cycle can no longer be accepted; import the results again to compare.`}
          confirmLabel="Withdraw cycle"
          busy={state.busy}
          onConfirm={async () => { await act(() => withdrawZaParallelImport(importId)); setWithdrawing(false); }}
          onClose={() => setWithdrawing(false)}
        />
      )}
      {state.error && <p role="alert" className="text-[12px] text-error">{state.error}</p>}
    </div>
  );
}

export default function ZAParallelCyclesSection() {
  const [rows, error, , reload] = useLoad(() => listZaParallelImports());
  const [selected, setSelected] = useState(null);
  return (
    <section className={card} data-testid="za-parallel-cycles">
      <h3 className="text-[14px] font-semibold text-foreground">Parallel payroll cycles</h3>
      <p className="mb-3 text-[12px] text-foreground-muted">
        Compare your previous payroll provider&apos;s results with Zoiko&apos;s for the same committed run. Each difference
        is explained, then accepted; a clean cycle is then accepted. One person may do every step, and each step is recorded.
      </p>
      <ImportForm onImported={(out) => { reload(); if (out?.id) setSelected(out.id); }} />
      {error && <p role="alert" className="mt-2 text-[12px] text-error">{error}</p>}
      <div className="mt-3">
        <Table rows={rows || []} empty="No parallel cycles imported." columns={[
          { label: "Import", render: (r) => `#${r.id}` },
          { label: "Run", render: (r) => `#${r.payrollRunId}` },
          { label: "Source", key: "sourceLabel" },
          { label: "Status", render: (r) => statusLabel(r.status) },
          { label: "Rows matched", render: (r) => `${r.matchedCount}/${r.rowCount}` },
          { label: "Actions", render: (r) => (
            <button type="button" className={btn} aria-label={`Open import #${r.id}`} onClick={() => setSelected(r.id)}>Open</button>
          ) },
        ]} />
      </div>
      {selected && <ImportDetail key={selected} importId={selected} onChanged={reload} />}
    </section>
  );
}
