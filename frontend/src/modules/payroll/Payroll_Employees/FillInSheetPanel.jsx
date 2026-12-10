import { CheckCircle2, TriangleAlert } from "lucide-react";
import { diagnoseFillIn, summarizeFillIn } from "./fillInSheet";

// What the import modal shows when the uploaded workbook is a fill-in sheet: a preview of what will change (fields and employees named in
// the sheet only), then the result. Nothing else about any employee is touched, and no employee is created.
export default function FillInSheetPanel({ parsed, applying, result, error, onApply, onCancel, country }) {
  const s = summarizeFillIn(parsed);
  const nothing = diagnoseFillIn(parsed, country);
  if (result) {
    return (
      <div data-testid="fillin-result">
        <div className="flex items-center gap-3 rounded-[12px] border border-primary/20 bg-primary/10 px-4 py-3.5 text-[13px] font-semibold text-primary">
          <CheckCircle2 size={18} /> {result.updated} employee{result.updated === 1 ? "" : "s"} updated. Only the fields in the sheet changed.
        </div>
        {result.failed.length > 0 && (
          <ul className="mt-3 list-disc pl-5 text-[12px] text-error">{result.failed.map((f, i) => <li key={i}>{f.row?.name || f.row?.id}: {f.reason}</li>)}</ul>
        )}
        <div className="mt-4 flex justify-end"><button type="button" onClick={onCancel} className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white">Done</button></div>
      </div>
    );
  }
  return (
    <div data-testid="fillin-preview">
      <p className="text-[13px] text-foreground">
        This is a <b>fill-in sheet</b>. It updates the columns it contains ({parsed.fields.map((f) => f.replace(/_/g, " ")).join(", ") || "none recognised"}) for the
        employees it names. It does not create employees and changes nothing else.
      </p>
      <p className="mt-2 text-[13px] font-semibold">
        {s.updates} employee{s.updates === 1 ? "" : "s"} will be updated
        {s.unchanged > 0 ? `, ${s.unchanged} left unchanged (no values filled in)` : ""}
        {s.errors > 0 ? `, ${s.errors} with problems (skipped)` : ""}.
      </p>
      {nothing && (
        <p className="mt-2 rounded-[10px] border border-warning/30 bg-warning/10 px-3 py-2 text-[12px] text-foreground" role="alert" data-testid="fillin-nothing" data-reason={nothing.code}>
          {nothing.message}
        </p>
      )}
      {s.errors > 0 && (
        <ul className="mt-2 max-h-40 list-disc overflow-y-auto pl-5 text-[12px] text-error" data-testid="fillin-errors">
          {parsed.rows.filter((r) => r.errors.length).map((r) => <li key={r.code}><TriangleAlert size={11} className="mr-1 inline" aria-hidden="true" />{r.code}: {r.errors.join("; ")}</li>)}
        </ul>
      )}
      {error && <p className="mt-2 text-[12px] text-error" role="alert">{error}</p>}
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-[12px] border border-border px-4 py-2 text-[13px] font-semibold">Cancel</button>
        <button type="button" disabled={applying || s.updates === 0} onClick={onApply} className="rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white disabled:opacity-50">
          {applying ? "Updating…" : `Update ${s.updates} employee${s.updates === 1 ? "" : "s"}`}
        </button>
      </div>
    </div>
  );
}
