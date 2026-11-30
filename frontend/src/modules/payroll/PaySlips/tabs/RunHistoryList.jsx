import { ArrowRight, CornerUpLeft } from "lucide-react";

// A payroll run's status changes, oldest first. Changes made before the
// history existed (migration f6a9c4a63f0d) are not listed.
export default function RunHistoryList({ events }) {
  if (!events.length) {
    return <p className="text-[12px] text-foreground-muted">No recorded status changes yet (changes are recorded from this release on).</p>;
  }
  return (
    <ol className="space-y-2">
      {events.map((e) => (
        <li key={e.id} className={`rounded-[10px] border p-3 text-[12px] ${e.action === "return" ? "border-warning/40 bg-warning/5" : "border-border"}`}>
          <div className="flex flex-wrap items-center gap-1.5 font-semibold text-foreground">
            {e.action === "return" ? <CornerUpLeft size={12} className="text-warning" aria-hidden="true" /> : null}
            {e.fromStatus} <ArrowRight size={11} aria-hidden="true" /> {e.toStatus}
            {e.action === "return" && <span className="rounded bg-warning/15 px-1.5 text-[10px] text-warning">returned</span>}
          </div>
          <p className="mt-0.5 text-[11px] text-foreground-muted">
            {e.actorName || (e.actorId ? `User ${e.actorId}` : "System")} · {e.at ? new Date(e.at).toLocaleString() : "—"}
          </p>
          {e.reason && <p className="mt-1 text-[12px] text-foreground">Reason: {e.reason}</p>}
        </li>
      ))}
    </ol>
  );
}
