// A3: test organizations (flagged by a Super Admin, never matched by name) are hidden from billing KPIs, counts and
// lists. These two small pieces let the operator include them on purpose and always recognise them when shown.
export function TestBadge({ show }) {
  if (!show) return null;
  return (
    <span className="ml-1.5 inline-flex rounded bg-amber-100 px-1.5 py-0.5 align-middle text-[10px] font-bold uppercase tracking-wide text-amber-800 dark:bg-amber-500/20 dark:text-amber-300"
      title="A Super Admin marked this organization as a test organization">
      TEST
    </span>
  );
}

export function IncludeTestToggle({ checked, onChange }) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-foreground-secondary"
      title="Test organizations are left out of every figure unless this is on">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 rounded border-border" />
      Include test orgs
    </label>
  );
}
