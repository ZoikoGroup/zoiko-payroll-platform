import { useMemo } from "react";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { isPending } from "./jpFormat";
import JPProgressPanel from "./JPProgressPanel";

// Japan pack overview (ZP-JP-ENG-001). Counts come from the selected pack's
// canonical rows.

export default function JPOverviewDashboard({ pack, rates, slabs, onReload }) {
  const stats = useMemo(() => {
    if (!pack) return null;
    const all = [...(rates || []), ...(slabs || [])];
    return {
      pending: all.filter(isPending).length,
      notConfigured: (rates || []).filter((r) => r.flatAmount == null && r.textValue == null
        && r.employeeRatePct == null && r.employerRatePct == null).length,
    };
  }, [pack, rates, slabs]);

  if (!stats) {
    return (
      <div className="rounded-xl border border-dashed border-border bg-surface-muted p-8 text-center">
        <AlertTriangle size={32} className="mx-auto text-foreground-disabled" />
        <p className="mt-3 text-sm text-foreground-muted">Select a Japan tax pack to see its configuration.</p>
      </div>
    );
  }

  return (
    <div className="space-y-6" data-testid="jp-overview">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-bold text-foreground">Japan statutory configuration</h2>
          <p className="mt-1 text-sm text-foreground-muted">
            Pack <span className="font-mono text-foreground">{pack.version}</span> · {pack.status} · {pack.effectiveFrom || "—"} to {pack.effectiveTo || "—"}
          </p>
        </div>
        {onReload && (
          <button type="button" onClick={onReload}
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold text-foreground-secondary hover:bg-surface-muted">
            <RefreshCw size={13} /> Refresh
          </button>
        )}
      </div>
      <div className="rounded-xl border border-warning/40 bg-warning/10 p-3 text-[12px] text-foreground-secondary">
        Japan remains PLANNED. {stats.pending} row{stats.pending === 1 ? "" : "s"} marked PENDING G1 and {stats.notConfigured} parameter
        {stats.notConfigured === 1 ? "" : "s"} not configured. Payroll still runs: an empty value uses the published standard (NTA withholding, Kyokai Kenpo rates and grades), and each payslip records what was used.
      </div>
      <JPProgressPanel pack={pack} slabs={slabs} rates={rates} />
    </div>
  );
}
