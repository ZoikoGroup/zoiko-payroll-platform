import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";

// D1: a labelled drop-down so a crowded page header can group related actions (Settings, Tools) instead of one flat row
// of nine buttons. `items` = [{ key, label, icon, onClick, to? }]. Closes on outside click and Escape.
export default function ToolbarMenu({ label, icon: Icon, items }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button type="button" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className="inline-flex items-center gap-2 rounded-lg border border-border bg-surface px-3 py-2 text-sm font-medium text-foreground-secondary hover:bg-surface-muted">
        {Icon && <Icon size={15} />} {label} <ChevronDown size={14} />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-20 mt-1 w-56 overflow-hidden rounded-lg border border-border bg-surface py-1 shadow-lg">
          {items.map((it) => {
            const I = it.icon;
            return (
              <button key={it.key} type="button" role="menuitem" onClick={() => { setOpen(false); it.onClick(); }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm text-foreground-secondary hover:bg-surface-muted">
                {I && <I size={15} />} {it.label}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
