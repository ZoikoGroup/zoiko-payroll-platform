// Swiss tax-at-source tariffs (owner decision 2026-12-09): ESTV's official wage tariffs for all 26 cantons are built
// into the payroll engine (backend engine/jurisdictions/switzerland/qst_tariffs.py), so nothing is uploaded here.
// Read-only notice.
export default function CHQstTariffTab() {
  return (
    <div className="space-y-3 text-xs text-foreground-secondary">
      <p className="rounded-xl border border-border bg-background px-4 py-3">
        Tax at source (Quellensteuer) is calculated from ESTV&apos;s official tariffs, built into the payroll engine.
        Nothing needs to be uploaded or imported here.
      </p>
      <ul className="list-disc space-y-1 pl-5">
        <li>
          <span className="font-semibold text-foreground">2026 wage tariffs:</span> all 26 cantons, every tariff code
          (A, B, C, H, the cross-border codes, G and the categories HE / ME / NO / SF), with and without church tax, as
          ESTV publishes them for payroll systems.
        </li>
        <li>
          Each employee taxed at source needs their QST canton, tariff group, number of children and church-tax answer
          on their Switzerland profile.
        </li>
        <li>
          Until ESTV&apos;s 2027 tariffs are added, payroll for 2027 uses the 2026 tariffs.
        </li>
      </ul>
    </div>
  );
}
