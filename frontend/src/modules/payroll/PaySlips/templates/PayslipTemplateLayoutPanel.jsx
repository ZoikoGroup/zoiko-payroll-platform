import { useState } from "react";
import { ArrowDown, ArrowUp, Eye, EyeOff, GripVertical, Lock } from "lucide-react";

// Choices the server accepts (payslip_template_service.normalize_layout).
const SELECTS = [
  ["columns", "Earnings and deductions", [[2, "Side by side"], [1, "One below the other"]]],
  ["fontFamily", "Font", [["sans", "Sans-serif"], ["serif", "Serif"]]],
  ["spacing", "Spacing", [["compact", "Compact"], ["normal", "Normal"], ["relaxed", "Relaxed"]]],
  ["borders", "Table borders", [["lines", "Row lines"], ["boxed", "Boxed"], ["none", "None"]]],
  ["align", "Company name alignment", [["left", "Left"], ["center", "Centre"]]],
  ["logoPosition", "Logo position", [["left", "Left"], ["center", "Centre"], ["right", "Right"]]],
  ["employerWhenEmpty", "Employer contributions when there are none", [["hide", "Hide the section"], ["nil", "Show Nil"]]],
];
const PAGE = [
  ["size", "Page size", [["A4", "A4"], ["Letter", "Letter"]]],
  ["orientation", "Orientation", [["portrait", "Portrait"], ["landscape", "Landscape"]]],
];

const field = "w-full rounded-[8px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:outline-none focus:border-primary";
const caption = "block text-[11px] font-semibold text-foreground-muted mb-1";
const iconBtn = "p-1 rounded-[6px] text-foreground-muted hover:bg-surface-muted hover:text-foreground disabled:opacity-30 cursor-pointer disabled:cursor-not-allowed";

/** Section designer for a "Zoiko Sections" template: drag (or move with the
 * arrows) to reorder, show / hide optional sections, rename headings, and set
 * columns, font, spacing, borders, logo position and page. `layout` is
 * configurationJson.layout; `sections` is the server's section list (labels,
 * hints, which ones are mandatory). Amounts always come from the payslip. */
export default function PayslipTemplateLayoutPanel({ layout, sections = [], onChange }) {
  const [dragIndex, setDragIndex] = useState(null);
  const meta = Object.fromEntries(sections.map((s) => [s.key, s]));
  const rows = layout.sections || [];
  const set = (patch) => onChange({ ...layout, ...patch });
  const setRow = (i, patch) => set({ sections: rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  const move = (from, to) => {
    if (to < 0 || to >= rows.length || from === to) return;
    const next = [...rows];
    const [item] = next.splice(from, 1);
    next.splice(to, 0, item);
    set({ sections: next });
  };

  return (
    <div className="space-y-5">
      <div>
        <p className="text-[12px] font-bold text-foreground mb-1">Sections</p>
        <p className="text-[11px] text-foreground-muted mb-2">
          Drag to reorder (or use the arrows). <Lock size={10} className="inline" /> sections are required on every
          payslip and can&apos;t be hidden. Sections with nothing to show (for example no employer contributions) are
          left out automatically.
        </p>
        <ol className="space-y-1.5">
          {rows.map((row, i) => {
            const m = meta[row.key] || {};
            return (
              <li key={row.key} draggable
                onDragStart={() => setDragIndex(i)}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); if (dragIndex !== null) move(dragIndex, i); setDragIndex(null); }}
                onDragEnd={() => setDragIndex(null)}
                className={`flex items-center gap-2 rounded-[10px] border px-2 py-1.5 bg-surface ${dragIndex === i ? "border-primary opacity-60" : "border-border"} ${row.visible ? "" : "opacity-60"}`}>
                <GripVertical size={14} className="text-foreground-muted cursor-grab shrink-0" aria-hidden="true" />
                <div className="flex-1 min-w-0">
                  <input value={row.label ?? ""} maxLength={60} onChange={(e) => setRow(i, { label: e.target.value })}
                    aria-label={`Heading for ${m.label || row.key}`} placeholder={row.key === "footer" ? "(no heading)" : m.label}
                    className="w-full bg-transparent text-[12px] font-semibold text-foreground focus:outline-none border-b border-transparent focus:border-primary" />
                  <p className="text-[10px] text-foreground-muted truncate" title={m.hint}>{m.hint}</p>
                </div>
                <button type="button" className={iconBtn} onClick={() => move(i, i - 1)} disabled={i === 0} aria-label="Move up"><ArrowUp size={13} /></button>
                <button type="button" className={iconBtn} onClick={() => move(i, i + 1)} disabled={i === rows.length - 1} aria-label="Move down"><ArrowDown size={13} /></button>
                {m.mandatory ? (
                  <span className="p-1 text-foreground-muted" title="Required on every payslip"><Lock size={13} /></span>
                ) : (
                  <button type="button" className={iconBtn} onClick={() => setRow(i, { visible: !row.visible })}
                    aria-label={row.visible ? `Hide ${m.label}` : `Show ${m.label}`} aria-pressed={row.visible}>
                    {row.visible ? <Eye size={13} /> : <EyeOff size={13} />}
                  </button>
                )}
              </li>
            );
          })}
        </ol>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {SELECTS.map(([key, label, options]) => (
          <label key={key} className="block">
            <span className={caption}>{label}</span>
            <select value={String(layout[key])} className={field}
              onChange={(e) => set({ [key]: key === "columns" ? Number(e.target.value) : e.target.value })}>
              {options.map(([v, l]) => <option key={v} value={String(v)}>{l}</option>)}
            </select>
          </label>
        ))}
        <label className="block">
          <span className={caption}>Font size ({layout.fontSize} pt)</span>
          <input type="range" min={8} max={14} value={layout.fontSize || 10} className="w-full"
            onChange={(e) => set({ fontSize: Number(e.target.value) })} />
        </label>
        <label className="block">
          <span className={caption}>Amount column width ({layout.amountWidth}%)</span>
          <input type="range" min={15} max={50} value={layout.amountWidth || 30} className="w-full"
            onChange={(e) => set({ amountWidth: Number(e.target.value) })} />
        </label>
      </div>

      <div className="rounded-[12px] border border-border p-3">
        <p className="text-[12px] font-bold text-foreground mb-2">Page (PDF)</p>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          {PAGE.map(([key, label, options]) => (
            <label key={key} className="block">
              <span className={caption}>{label}</span>
              <select value={layout.page?.[key]} className={field}
                onChange={(e) => set({ page: { ...layout.page, [key]: e.target.value } })}>
                {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
          ))}
          <label className="block">
            <span className={caption}>Margins ({layout.page?.marginMm} mm)</span>
            <input type="range" min={5} max={25} value={layout.page?.marginMm || 10} className="w-full"
              onChange={(e) => set({ page: { ...layout.page, marginMm: Number(e.target.value) } })} />
          </label>
        </div>
      </div>

      <label className="block">
        <span className={caption}>Note on every payslip (Notes section)</span>
        <textarea rows={3} maxLength={1000} value={layout.notesText || ""} onChange={(e) => set({ notesText: e.target.value })}
          placeholder="For example: Salary revisions take effect from the next pay period."
          className="w-full rounded-[10px] border border-border bg-surface p-3 text-[12px] text-foreground focus:outline-none focus:border-primary" />
      </label>
      <label className="block">
        <span className={caption}>Payment note (Notes section)</span>
        <textarea rows={2} maxLength={300} value={layout.paymentNote || ""} onChange={(e) => set({ paymentNote: e.target.value })}
          placeholder="For example: Salaries are credited by the last working day of the month."
          className="w-full rounded-[10px] border border-border bg-surface p-3 text-[12px] text-foreground focus:outline-none focus:border-primary" />
      </label>
      <p className="text-[11px] text-foreground-muted">
        The Notes section also shows the payroll run&apos;s note and the employee&apos;s own payslip note when they have one.
        Employer contributions, payment status and statutory details come from the payslip itself.
      </p>
    </div>
  );
}
