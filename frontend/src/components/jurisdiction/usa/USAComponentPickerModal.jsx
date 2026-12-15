import { useMemo, useState } from "react";
import { Search, ChevronRight, CornerDownRight } from "lucide-react";
import Modal from "../../Modal";
import { inputClass } from "../constants";
import { PAYROLL_COMPONENT_CATALOG, PAYROLL_COMPONENT_CATEGORIES, classifyContributionRate } from "./usaComponentConfig";
import { matchesSearch } from "../../../utils/search";
import { useSearchInput } from "../../../utils/useSearchInput";

// Step 1 of "+ Add Component" — the admin picks a PAYROLL component by
// business name (Social Security, FUTA, ...), never a technical UI type.
// The technical shape (how many fields, which labels) is looked up
// automatically from usaComponentConfig's classification — this modal
// never shows or sends it anywhere. Reuses `rates` already fetched for
// this pack (no new API calls) to know which entries are already
// configured, so clicking one opens Edit instead of creating a duplicate.
export default function USAComponentPickerModal({ pack, rates, onEditExisting, onAddNew, onNavigateIncomeTax, onCustom, onClose }) {
  const [search, setSearch, query] = useSearchInput();
  const [pendingMulti, setPendingMulti] = useState(null); // catalog entry with 2+ existing rows to disambiguate

  const scopeLabel = pack.jurisdictionState || "Federal";

  const entries = useMemo(() => {
    return PAYROLL_COMPONENT_CATALOG
      .map((entry) => ({ entry, rows: rates.filter((r) => r.componentKey === entry.componentKey) }))
      .filter(({ entry }) => matchesSearch(query, [entry.displayName, entry.description]));
  }, [rates, query]);

  const grouped = useMemo(() => {
    const map = new Map();
    for (const item of entries) {
      const cat = item.entry.category;
      if (!map.has(cat)) map.set(cat, []);
      map.get(cat).push(item);
    }
    return map;
  }, [entries]);

  function handleClick(entry, rows) {
    if (entry.navigatesTo) { onNavigateIncomeTax(); return; }
    if (rows.length === 1) { onEditExisting(rows[0]); return; }
    if (rows.length > 1) { setPendingMulti({ entry, rows }); return; }
    onAddNew(entry);
  }

  if (pendingMulti) {
    return (
      <Modal title={pendingMulti.entry.displayName} onClose={() => setPendingMulti(null)} maxWidth="max-w-lg">
        <p className="mb-3 text-xs text-foreground-muted">
          {pendingMulti.rows.length} existing configurations for this component (e.g. by filing status) — pick one to edit, or add another.
        </p>
        <div className="space-y-1.5">
          {pendingMulti.rows.map((r) => (
            <button
              key={r.id} onClick={() => onEditExisting(r)}
              className="flex w-full items-center justify-between rounded-lg border border-border px-3 py-2.5 text-left text-sm hover:border-primary hover:bg-primary/5"
            >
              <span className="font-medium text-foreground">{r.filingStatus || "Any filing status"}</span>
              <span className="text-xs text-foreground-muted">{r.flatAmount ?? (r.employeeRatePct != null ? `${r.employeeRatePct}%` : "—")}</span>
            </button>
          ))}
          <button
            onClick={() => onAddNew(pendingMulti.entry)}
            className="w-full rounded-lg border border-dashed border-border px-3 py-2.5 text-left text-sm font-medium text-primary hover:bg-primary/5"
          >
            + Add another {pendingMulti.entry.displayName} configuration
          </button>
        </div>
        <div className="mt-5 flex justify-end">
          <button onClick={() => setPendingMulti(null)} className="rounded-lg border border-border px-4 py-2 text-sm text-foreground-secondary hover:bg-surface-muted">Back</button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title="Select Payroll Component" onClose={onClose} maxWidth="max-w-2xl">
      <div className="relative mb-4">
        <Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-foreground-disabled" />
        <input
          autoFocus className={inputClass + " pl-9"} value={search} onChange={(e) => setSearch(e.target.value)}
          placeholder="Search components…"
        />
      </div>

      <div className="max-h-[28rem] space-y-5 overflow-y-auto pr-1">
        {Object.keys(PAYROLL_COMPONENT_CATEGORIES).map((catKey) => {
          const items = grouped.get(catKey);
          if (!items || items.length === 0) return null;
          return (
            <div key={catKey}>
              <p className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-foreground-muted">
                {scopeLabel} {PAYROLL_COMPONENT_CATEGORIES[catKey]}
              </p>
              <div className="space-y-1">
                {items.map(({ entry, rows }) => (
                  <button
                    key={entry.componentKey}
                    onClick={() => handleClick(entry, rows)}
                    className={`flex w-full items-center justify-between rounded-lg border border-border px-3 py-2.5 text-left hover:border-primary hover:bg-primary/5 ${entry.parentKey ? "ml-5" : ""}`}
                  >
                    <div className="flex items-start gap-2">
                      {entry.parentKey && <CornerDownRight size={13} className="mt-0.5 text-foreground-disabled" />}
                      <div>
                        <p className="text-sm font-medium text-foreground">{entry.displayName}</p>
                        <p className="text-xs text-foreground-muted">{entry.description}</p>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <StatusBadge entry={entry} configured={rows.length > 0} />
                      <ChevronRight size={14} className="text-foreground-disabled" />
                    </div>
                  </button>
                ))}
              </div>
            </div>
          );
        })}

        {entries.length === 0 && (
          <p className="py-6 text-center text-xs text-foreground-disabled">No components match &quot;{search}&quot;.</p>
        )}

        <div>
          <button
            onClick={onCustom}
            className="flex w-full items-center justify-between rounded-lg border border-dashed border-border px-3 py-2.5 text-left hover:border-primary hover:bg-primary/5"
          >
            <div>
              <p className="text-sm font-medium text-foreground">Other / Custom Component</p>
              <p className="text-xs text-foreground-muted">Not in the list above — configure a component manually.</p>
            </div>
            <ChevronRight size={14} className="text-foreground-disabled" />
          </button>
        </div>
      </div>

      <div className="mt-5 flex justify-end">
        <button onClick={onClose} className="rounded-lg border border-border px-4 py-2 text-sm text-foreground-secondary hover:bg-surface-muted">Cancel</button>
      </div>
    </Modal>
  );
}

function StatusBadge({ entry, configured }) {
  if (entry.navigatesTo) {
    return <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary">Managed in Income Tax Brackets</span>;
  }
  return configured
    ? <span className="rounded-full bg-success-light px-2 py-0.5 text-[11px] font-medium text-success">✓ Configured</span>
    : <span className="rounded-full bg-surface-muted px-2 py-0.5 text-[11px] font-medium text-foreground-disabled">Not configured</span>;
}
