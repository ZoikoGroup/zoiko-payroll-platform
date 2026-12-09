// Sweden tax tables (Option A, 2026-12-08): Skatteverket's published tables are held in the payroll engine
// (backend engine/jurisdictions/sweden/tax_tables.py), so nothing is entered here. Read-only notice.
export default function SETaxTablesTab() {
  return (
    <div className="space-y-3 text-xs text-foreground-secondary">
      <p className="rounded-xl border border-border bg-background px-4 py-3">
        Preliminary tax is calculated from Skatteverket&apos;s official tables, built into the payroll engine. Nothing
        needs to be entered or imported here.
      </p>
      <ul className="list-disc space-y-1 pl-5">
        <li>
          <span className="font-semibold text-foreground">2026 monthly tax tables:</span> tables 29–42, columns 1–6
          (Skatteverket open data, allmänna skattetabeller). Up to SEK 80,000 a month the table gives an amount; above
          it, a percentage of the whole monthly pay.
        </li>
        <li>
          <span className="font-semibold text-foreground">2026 one-time payment tables:</span> columns 1–6, by the
          employee&apos;s expected annual salary (Skatteverket, engångsbelopp).
        </li>
        <li>
          Each employee needs their tax table and column from their tax card (Employees → tax profile). Monthly pay
          only.
        </li>
        <li>Payroll for January 2027 onwards needs the 2027 tables, which Skatteverket publishes in December.</li>
      </ul>
    </div>
  );
}
