import { AlertCircle, CheckCircle, Columns3 } from "lucide-react";
import { NOT_ASKED } from "./employeeImportHeaders";

// Employee bulk import — "Check columns" step. Every column of the uploaded
// sheet is listed with what it was matched to; nothing is dropped silently.
// The admin maps unrecognised columns, confirms typo suggestions and must
// cover the required fields before the row preview.
//
// columns: [{ header, target, how: "auto" | "remembered" | "manual" | "none", sample, suggestion }]
// options: [{ value, label, group }]   ("" = Not used)
// issues:  { missingRequired: [label], missingHints: [{ label, hint }], duplicates: [{ label, headers: [..] }] }

const selectCls = "w-full rounded-[10px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:border-primary focus:outline-none";
const HOW = {
  auto: { text: "recognised", cls: "bg-primary/10 text-primary" },
  remembered: { text: "your earlier choice", cls: "bg-info/10 text-info" },
  manual: { text: "chosen", cls: "bg-info/10 text-info" },
  none: { text: "not used", cls: "bg-surface-muted text-foreground-muted" },
  ignored: { text: "serial number · not used", cls: "bg-surface-muted text-foreground-muted" },
  emptyForeign: { text: "another country · empty · not used", cls: "bg-surface-muted text-foreground-muted" },
};

export default function ImportColumnMapping({ columns, options, issues, onChange, onContinue, onReupload, countryName }) {
  const groups = [...new Set(options.map((o) => o.group).filter(Boolean))];
  const blocked = issues.missingRequired.length > 0 || issues.duplicates.length > 0;
  // Serial-number columns are left out on purpose - not "unrecognised".
  const unrecognised = columns.filter((c) => !c.target && !NOT_ASKED.has(c.how)).length;

  return (
    <div className="mt-5 space-y-3" aria-label="Check columns">
      <div className="flex items-start gap-2">
        <Columns3 size={16} className="mt-0.5 text-primary" aria-hidden="true" />
        <div>
          <p className="text-[13px] font-bold text-foreground">Check columns</p>
          <p className="text-[12px] text-foreground-muted">
            Each column of your sheet and the {countryName} employee field it fills.
            {unrecognised > 0 ? ` ${unrecognised} column${unrecognised === 1 ? " was" : "s were"} not recognised — choose a field, or leave it as “Not used”.` : ""}
            {" "}Your choices are remembered in this browser for the next import.
          </p>
        </div>
      </div>

      {issues.missingRequired.length > 0 && (
        <div className="flex gap-2 rounded-[12px] border border-error/20 bg-error/10 px-3 py-2 text-[12px] text-error" role="alert">
          <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          <div>
            <span>No column for: <b>{issues.missingRequired.join(", ")}</b>. Choose which column holds each — every employee needs them.</span>
            {issues.missingHints?.length > 0 && (
              <ul className="mt-1.5 list-disc space-y-0.5 pl-4" aria-label="How to fix the missing columns">
                {issues.missingHints.map((m) => (
                  <li key={m.label}><b>{m.label}:</b> {m.hint}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
      {issues.duplicates.map((d) => (
        <div key={d.label} className="flex gap-2 rounded-[12px] border border-error/20 bg-error/10 px-3 py-2 text-[12px] text-error" role="alert">
          <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span><b>{d.headers.map((x) => `“${x}”`).join(" and ")}</b> both fill <b>{d.label}</b> — set one of them to “Not used”.</span>
        </div>
      ))}

      <div className="max-h-80 overflow-auto rounded-[14px] border border-border">
        <table className="min-w-full divide-y divide-border text-[12px]">
          <thead className="sticky top-0 bg-surface-muted text-[10px] font-bold uppercase tracking-widest text-foreground-muted">
            <tr>
              <th className="px-3 py-2 text-left">Your column</th>
              <th className="px-3 py-2 text-left">First value</th>
              <th className="px-3 py-2 text-left">Fills</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {columns.map((c) => {
              const how = HOW[c.target ? c.how : NOT_ASKED.has(c.how) ? c.how : "none"] || HOW.auto;
              return (
                <tr key={c.header} className={c.target || NOT_ASKED.has(c.how) ? "" : "bg-warning/5"}>
                  <td className="px-3 py-2 align-top font-semibold text-foreground">
                    {c.header}
                    <span className={`ml-2 inline-flex rounded-full px-2 py-0.5 text-[10px] font-bold ${how.cls}`}>{how.text}</span>
                  </td>
                  <td className="max-w-[160px] truncate px-3 py-2 align-top text-foreground-muted" title={String(c.sample ?? "")}>
                    {String(c.sample ?? "") || "—"}
                  </td>
                  <td className="min-w-[220px] px-3 py-2 align-top">
                    <select aria-label={`Field for column ${c.header}`} value={c.target} onChange={(e) => onChange(c.header, e.target.value)} className={selectCls}>
                      <option value="">Not used</option>
                      {groups.map((g) => (
                        <optgroup key={g} label={g}>
                          {options.filter((o) => o.group === g).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                        </optgroup>
                      ))}
                    </select>
                    {!c.target && c.suggestion && (
                      <button type="button" onClick={() => onChange(c.header, c.suggestion.value)}
                        className="mt-1 text-[11px] font-semibold text-primary hover:underline">
                        Did you mean “{c.suggestion.label}”? Use it
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={onReupload} className="text-[13px] font-semibold text-primary hover:text-primary-hover">
          Upload a different file
        </button>
        <button type="button" onClick={onContinue} disabled={blocked}
          className="inline-flex items-center gap-1.5 rounded-[12px] bg-primary px-4 py-2 text-[13px] font-bold text-white hover:bg-primary-hover disabled:opacity-50">
          <CheckCircle size={14} aria-hidden="true" /> Continue to preview
        </button>
      </div>
    </div>
  );
}
