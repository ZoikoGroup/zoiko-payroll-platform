import { useState } from "react";
import { conflictHeadline, lockedSkipOptions } from "./overwriteGuard";

// Shown when a save would touch days that already have attendance. `state`:
// { summary, startDate, endDate, resolve } — resolve("overwrite" | "fill_empty" | "cancel" | "skip_locked:overwrite" | "skip_locked:fill_empty").
// An approved / paid run locks its employees' days: when only SOME employees are locked, the admin can leave those days out and save the rest.
export default function OverwriteDialog({ state }) {
  const [open, setOpen] = useState(false);
  if (!state) return null;
  const { summary, startDate, endDate, resolve } = state;
  const blocked = !!summary?.blocked;
  const skip = lockedSkipOptions(summary);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40" role="dialog" aria-modal="true" aria-label="Attendance already exists">
      <div className="bg-surface-muted rounded-[18px] shadow-xl w-full max-w-lg mx-4 p-6 max-h-[85vh] overflow-auto">
        <h3 className="text-[16px] font-bold text-foreground mb-2">{blocked ? "Payroll already approved" : "Attendance already exists"}</h3>
        {blocked ? (
          <>
            <p className="text-[13px] text-error mb-2" data-testid="overwrite-blocked">{summary.blockedMessage}</p>
            {skip.canSkip ? (
              <p className="text-[13px] text-foreground-muted mb-3" data-testid="overwrite-skip-hint">
                {skip.lockedEmployees} employee{skip.lockedEmployees === 1 ? " is" : "s are"} in an approved payroll run ({skip.lockedDays} day
                {skip.lockedDays === 1 ? "" : "s"}): those days can&apos;t be changed. You can leave them out and save the
                other {skip.otherEmployees} employee{skip.otherEmployees === 1 ? "" : "s"}.
              </p>
            ) : (
              <p className="text-[13px] text-foreground-muted mb-3">Every employee in this save is in an approved payroll run, so nothing can be saved.</p>
            )}
          </>
        ) : (
          <p className="text-[13px] text-foreground-muted mb-3" data-testid="overwrite-headline">{conflictHeadline(summary, startDate, endDate)}</p>
        )}
        {!blocked && summary?.recalculateRuns?.length > 0 && (
          <p className="text-[12px] text-warning mb-3">Changing these days affects a Draft/Review run — you will need to recalculate it.</p>
        )}
        <button type="button" onClick={() => setOpen((v) => !v)} className="text-[12px] font-semibold text-primary mb-2" aria-expanded={open}>
          {open ? "Hide employees" : "Show employees"}
        </button>
        {open && (
          <ul className="mb-4 max-h-48 overflow-auto text-[12px] text-foreground-muted divide-y divide-border">
            {(summary?.employees || []).map((e) => (
              <li key={e.employeeId} className="py-1.5">
                <span className="font-semibold text-foreground">{e.name}</span>{e.employeeCode ? ` (${e.employeeCode})` : ""} — {e.existingDays} day{e.existingDays === 1 ? "" : "s"}
                {e.lockedDays > 0 ? <span className="text-error"> · {e.lockedDays} in an approved run</span> : null}
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap justify-end gap-3">
          <button onClick={() => resolve("cancel")} className="border border-border rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-foreground-muted hover:border-primary hover:text-primary">
            {blocked ? "Close" : "Cancel"}
          </button>
          {blocked && skip.canSkip && (skip.othersHaveExisting ? (
            <>
              <button onClick={() => resolve("skip_locked:fill_empty")} data-testid="skip-locked-fill"
                className="border border-primary rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-primary">Skip locked · only fill empty days</button>
              <button onClick={() => resolve("skip_locked:overwrite")} data-testid="skip-locked-overwrite"
                className="bg-error rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white">Skip locked · overwrite the rest</button>
            </>
          ) : (
            <button onClick={() => resolve("skip_locked:overwrite")} data-testid="skip-locked"
              className="bg-primary rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white">Skip locked employees and save the rest</button>
          ))}
          {!blocked && (
            <>
              <button onClick={() => resolve("fill_empty")} className="border border-primary rounded-[12px] px-5 py-2.5 text-[13px] font-semibold text-primary">Only fill empty days</button>
              <button onClick={() => resolve("overwrite")} className="bg-error rounded-[12px] px-5 py-2.5 text-[13px] font-bold text-white">Overwrite existing days</button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
