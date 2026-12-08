import { useEffect, useState } from "react";
import { getJpProgress } from "../../../service/superAdminService";
import { ErrorNote } from "../new_zealand/nzShared";
import { card } from "./jpFormat";
import { Table } from "./jpShared";

// Per-table progress of the Japan pack: rows present, whether the pack is approved (approval is the whole pack's, by a second
// Super Admin), the dates the rows cover, and whether 2027 is covered. Read-only; everything comes from the API.

const yesNo = (value) => (value
  ? <span className="font-semibold text-success">Yes</span>
  : <span className="font-semibold text-warning">No</span>);

export default function JPProgressPanel({ pack, slabs, rates }) {
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!pack?.id) return undefined;
    let ignore = false;
    getJpProgress(pack.id)
      .then((p) => { if (!ignore) { setProgress(p); setError(null); } })
      .catch((e) => { if (!ignore) setError(e.message || "Could not load the progress."); });
    return () => { ignore = true; };
  }, [pack?.id, pack?.status, slabs, rates]);

  if (error) return <ErrorNote message={error} />;
  if (!progress) return <p className="text-[12px] text-foreground-muted">Loading progress…</p>;
  const loaded = progress.tables.filter((t) => t.rows > 0).length;
  return (
    <div className={card} data-testid="jp-progress">
      <h3 className="mb-1 text-[14px] font-semibold text-foreground">Authority tables: progress</h3>
      <p className="mb-2 text-[12px] text-foreground-secondary">
        {loaded} of {progress.tables.length} tables have rows. Pack window {progress.window.from || "—"} to {progress.window.to || "—"}.{" "}
        {progress.approved ? "The pack is approved." : "The pack is not approved yet: a Super Admin who made none of this version's edits approves it."}
        {" "}{progress.earningClassesInReview} earning classification row(s) still REVIEW; {progress.scalarsNotConfigured.length} parameter(s) not configured.
      </p>
      <Table rows={progress.tables} rowKey={(t) => t.table} columns={[
        { label: "Table", render: (t) => <span>{t.label} <span className="font-mono text-[10px] text-foreground-muted">{t.table}</span></span> },
        { label: "Rows", render: (t) => (t.rows ? t.rows : <span className="font-semibold text-warning">Empty</span>) },
        { label: "Approved", render: (t) => (t.rows ? yesNo(t.approved) : "—") },
        { label: "Dates covered", render: (t) => (t.rows ? `${t.coveredFrom || "—"} → ${t.coveredTo || "—"}` : "—") },
        { label: "2027 covered", render: (t) => (t.rows ? yesNo(t.covers2027) : "—") },
        { label: "Next", render: (t) => t.next || "" },
      ]} />
    </div>
  );
}
