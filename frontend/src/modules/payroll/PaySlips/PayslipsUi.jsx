// Shared look for the Payslips module — same tokens and card / table styles
// as the existing Payslips page.

export const cardCls = "bg-surface border border-border rounded-[18px] shadow-[0_1px_3px_rgba(0,0,0,0.04)]";
export const btnGhost =
  "flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] text-[12px] font-semibold border border-border bg-surface text-foreground hover:bg-surface-muted transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed";
export const btnPrimary =
  "flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] text-[12px] font-semibold bg-primary text-white hover:bg-primary/90 transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed";
export const selectCls =
  "rounded-[10px] border border-border bg-surface px-2.5 py-1.5 text-[12px] text-foreground focus:outline-none focus:border-primary";

// Sub-navigation inside a main tab (pill bar, scrolls on narrow screens).
export function SubTabs({ tabs, active, onChange, label }) {
  return (
    <div className="overflow-x-auto -mx-1 px-1">
      <div className="flex w-max gap-1 rounded-[14px] bg-surface-muted p-1" role="tablist" aria-label={label}>
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={active === t.id} onClick={() => onChange(t.id)}
            className={`flex items-center gap-1.5 whitespace-nowrap rounded-[10px] px-3.5 py-1.5 text-[12px] font-semibold transition-all duration-200 ${
              active === t.id ? "bg-surface text-primary shadow-[0_1px_3px_rgba(0,0,0,0.08)]" : "text-foreground-muted hover:text-foreground"}`}>
            {t.icon && <t.icon size={13} aria-hidden="true" />}
            {t.label}
            {t.badge ? <span className="rounded-full bg-warning/15 px-1.5 text-[10px] font-bold text-warning" aria-label={`${t.badge} open`}>{t.badge}</span> : null}
            {t.phase && <span className="rounded bg-foreground-muted/10 px-1 text-[9px] font-bold text-foreground-muted">P{t.phase}</span>}
          </button>
        ))}
      </div>
    </div>
  );
}

export function SectionHeader({ icon: Icon, title, description, children }) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div className="flex items-start gap-3">
        {Icon && <div className="rounded-[12px] bg-primary/10 p-2.5 text-primary"><Icon size={18} aria-hidden="true" /></div>}
        <div>
          <h2 className="text-[15px] font-bold text-foreground">{title}</h2>
          {description && <p className="mt-0.5 max-w-3xl text-[12px] text-foreground-muted">{description}</p>}
        </div>
      </div>
      {children && <div className="flex shrink-0 flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

export function StatCard({ icon: Icon, label, value, tone = "primary", note }) {
  const tones = {
    primary: "bg-primary/10 text-primary", success: "bg-success/10 text-success", warning: "bg-warning/10 text-warning",
    error: "bg-error/10 text-error", info: "bg-info/10 text-info", muted: "bg-surface-muted text-foreground-muted",
  };
  return (
    <div className={`${cardCls} flex items-center gap-3 p-4`}>
      <div className={`rounded-[12px] p-2.5 ${tones[tone] || tones.primary}`}><Icon className="h-5 w-5" aria-hidden="true" /></div>
      <div className="min-w-0">
        <p className="text-[22px] font-bold text-foreground">{value}</p>
        <p className="text-[12px] text-foreground-muted">{label}</p>
        {note && <p className="text-[10px] text-foreground-muted/80">{note}</p>}
      </div>
    </div>
  );
}

// An honest placeholder for a capability that is planned but not built yet.
export function NotYetAvailable({ icon: Icon, title, phase, children }) {
  return (
    <div className={`${cardCls} p-8 text-center`}>
      {Icon && <Icon size={36} className="mx-auto mb-3 text-foreground-muted/40" aria-hidden="true" />}
      <p className="text-[15px] font-bold text-foreground">{title}</p>
      <p className="mx-auto mt-1 max-w-xl text-[12px] text-foreground-muted">{children}</p>
      {phase && (
        <p className="mt-3 inline-block rounded-full bg-surface-muted px-3 py-1 text-[11px] font-semibold text-foreground-muted">
          Planned for phase {phase} — not available yet
        </p>
      )}
    </div>
  );
}

export function EmptyRow({ icon: Icon, title, text }) {
  return (
    <div className="py-14 text-center">
      {Icon && <Icon size={36} className="mx-auto mb-3 text-foreground-muted/40" aria-hidden="true" />}
      <p className="text-[14px] font-bold text-foreground">{title}</p>
      {text && <p className="mt-1 text-[12px] text-foreground-muted">{text}</p>}
    </div>
  );
}
