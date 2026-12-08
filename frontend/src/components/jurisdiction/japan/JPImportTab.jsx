import { useState } from "react";
import { Download, FileSpreadsheet, Upload } from "lucide-react";
import { downloadJpTemplate, getJpTables, importJpTable } from "../../../service/superAdminService";
import { inputClass, labelClass } from "../constants";
import { ErrorNote } from "../new_zealand/nzShared";
import { card, useLoad } from "./jpFormat";
import { Table } from "./jpShared";

// Import (ZP-JP-ENG-001): one authority table at a time, from a CSV / XLSX filled from the OFFICIAL document. Check the file
// first (nothing is written), fix every named row / column, then import it into the DRAFT pack. The import needs the
// evidence-register source and the page, is audited with the file's checksum, and never approves anything: a second Super
// Admin approves the pack. The template's example row is obviously fake and is refused if left in.

export default function JPImportTab({ pack, onImported }) {
  const [tables, loadError] = useLoad(getJpTables);
  const [table, setTable] = useState("");
  const [file, setFile] = useState(null);
  const [fields, setFields] = useState({ sourceRef: "", sourceNote: "", reason: "" });
  const [report, setReport] = useState(null);
  const [state, setState] = useState({ busy: false, error: null, done: null });
  const spec = (tables || []).find((t) => t.table === table);
  const draft = pack?.status === "Draft";
  const set = (name) => (e) => { setFields({ ...fields, [name]: e.target.value }); setReport(null); };

  if (!pack) return <p className="text-[12px] text-foreground-muted">Select the Japan pack first.</p>;

  const run = async (fn) => {
    setState({ busy: true, error: null, done: null });
    try { await fn(); setState((s) => ({ ...s, busy: false })); }
    catch (err) { setState({ busy: false, error: err.message || "The request was refused.", done: null }); }
  };
  const ready = spec && file && fields.sourceRef && fields.sourceNote.trim() && fields.reason.trim();
  const check = () => run(async () => { setReport(await importJpTable(pack.id, table, file, fields, true)); });
  const doImport = () => run(async () => {
    const out = await importJpTable(pack.id, table, file, fields, false);
    setReport(null);
    setFile(null);
    setState({ busy: false, error: null, done: `${out.written} row(s) of ${out.table} imported into the Draft pack. A second Super Admin must now approve the pack.` });
    if (onImported) onImported();
  });

  return (
    <div className="space-y-4" data-testid="jp-import">
      <div className={card}>
        <h3 className="mb-1 flex items-center gap-2 text-[14px] font-semibold text-foreground"><FileSpreadsheet size={16} /> Import an authority table</h3>
        <ol className="mb-3 list-decimal space-y-1 pl-5 text-[12px] text-foreground-secondary">
          <li>Pick the table and download its template (exactly the columns the engine reads).</li>
          <li>Fill it only from the official document. Delete the EXAMPLE row; it is refused if left in.</li>
          <li>Check the file: every problem names its row and column. Nothing is written yet.</li>
          <li>Import into the Draft pack. A different Super Admin then approves the pack.</li>
        </ol>
        <ErrorNote message={loadError} />
        <label className={labelClass}>Table</label>
        <select className={inputClass} value={table} data-testid="jp-import-table"
          onChange={(e) => { setTable(e.target.value); setReport(null); setFields({ ...fields, sourceRef: "" }); }}>
          <option value="">Select a table…</option>
          {(tables || []).map((t) => <option key={t.table} value={t.table}>{t.label} ({t.table})</option>)}
        </select>
        {spec && (
          <div className="mt-3 text-[12px] text-foreground-secondary">
            <p>Signed at {spec.gate}; source {spec.sources.join(", ")}.{spec.note ? ` ${spec.note}` : ""}</p>
            <ul className="mt-1 list-disc pl-5">
              {spec.columns.map((c) => <li key={c.name}><span className="font-mono">{c.name}</span>{c.required ? " (required)" : ""}: {c.hint}</li>)}
            </ul>
            <div className="mt-2 flex gap-2">
              {["csv", "xlsx"].map((f) => (
                <button key={f} type="button" disabled={state.busy} onClick={() => run(() => downloadJpTemplate(table, f))}
                  className="inline-flex items-center gap-1 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold text-foreground-secondary hover:bg-surface-muted">
                  <Download size={13} /> Template ({f.toUpperCase()})
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
      {spec && (
        <div className={card}>
          {!draft && <p className="mb-2 rounded-lg border border-warning/40 bg-warning/10 p-2 text-[12px] text-foreground-secondary">
            This pack is {pack.status}. You can check a file, but data is imported into a Draft pack only.</p>}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className={labelClass}>File (.csv or .xlsx)</label>
              <input type="file" accept=".csv,.xlsx,text/csv" className={inputClass} data-testid="jp-import-file"
                onChange={(e) => { setFile(e.target.files?.[0] || null); setReport(null); }} />
            </div>
            <div>
              <label className={labelClass}>Source document (evidence register) *</label>
              <select className={inputClass} value={fields.sourceRef} onChange={set("sourceRef")} data-testid="jp-import-source">
                <option value="">Select…</option>
                {spec.sources.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </div>
            <div>
              <label className={labelClass}>Page / section of that document *</label>
              <input className={inputClass} value={fields.sourceNote} onChange={set("sourceNote")} placeholder="e.g. monthly table, page 3" />
            </div>
            <div>
              <label className={labelClass}>Change reason *</label>
              <input className={inputClass} value={fields.reason} onChange={set("reason")} placeholder="why this data is being loaded" />
            </div>
          </div>
          <button type="button" onClick={check} disabled={!ready || state.busy}
            className="mt-3 inline-flex items-center gap-1 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">
            <Upload size={13} /> Check file
          </button>
          <ErrorNote message={state.error} />
          {state.done && <p className="mt-2 text-[12px] text-success" role="status">{state.done}</p>}
          {report && (
            <div className="mt-3 space-y-2" data-testid="jp-import-report">
              <p className="text-[12px] text-foreground">
                {report.rowCount} row(s) read, {report.validRows} valid, <span className={report.errors.length ? "font-semibold text-error" : ""}>{report.errors.length} problem(s)</span>.
              </p>
              {report.fatal?.length > 0 && <p className="rounded-lg border border-error/30 bg-error/5 p-2 text-[12px] text-error">{report.fatal.join("; ")}</p>}
              {report.errors.length > 0 && (
                <Table rows={report.errors} rowKey={(e, i) => `${e.row}-${e.column}-${i}`} columns={[
                  { label: "Row", render: (e) => e.row },
                  { label: "Column", render: (e) => <span className="font-mono text-[11px]">{e.column}</span> },
                  { label: "Problem", render: (e) => e.message },
                ]} />
              )}
              <button type="button" onClick={doImport} disabled={!report.importable || !draft || state.busy} data-testid="jp-import-apply"
                className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">
                Import {report.validRows} row(s) into the Draft pack
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
