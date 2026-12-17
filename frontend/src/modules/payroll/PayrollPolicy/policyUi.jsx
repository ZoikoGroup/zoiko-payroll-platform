// Small UI pieces shared by the Payroll Policy tabs.
import { useState } from "react";
import { ChevronDown, HelpCircle } from "lucide-react";
import { inputClass } from "./policyStyles";

export function Toggle({ checked, onChange, disabled = false, title, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={!!checked}
      aria-label={label}
      title={title}
      disabled={disabled}
      onClick={() => !disabled && onChange(!checked)}
      className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-error/40 ${
        checked ? "bg-error" : "bg-border"
      } ${disabled ? "opacity-40 cursor-not-allowed" : "cursor-pointer"}`}
    >
      <span
        className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform duration-200 ${
          checked ? "translate-x-6" : "translate-x-1"
        }`}
      />
    </button>
  );
}

export function Card({ children, className = "", ...rest }) {
  return (
    <div className={`rounded-[16px] border border-border bg-surface p-5 shadow-[0_1px_3px_rgba(0,0,0,0.04)] ${className}`} {...rest}>
      {children}
    </div>
  );
}

export function CardTitle({ icon: Icon, children, help }) {
  return (
    <div className="mb-3 flex items-center gap-2">
      <Icon size={16} className="text-foreground-muted" />
      <h2 className="text-[14px] font-bold text-foreground">{children}</h2>
      {help && <HelpTip text={help} />}
    </div>
  );
}

export function ExpandableCard({ title, subtitle, badge, defaultOpen = false, hasError = false, children }) {
  const [open, setOpen] = useState(defaultOpen);
  const shown = open || hasError;              // a card with a problem never hides it
  return (
    <Card className="!p-0 overflow-hidden">
      <button type="button" aria-expanded={shown} onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between gap-3 px-5 py-4 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-error/40">
        <div>
          <p className="text-[14px] font-bold text-foreground">{title}</p>
          {subtitle && <p className="text-[12px] text-foreground-muted mt-0.5">{subtitle}</p>}
        </div>
        <div className="flex items-center gap-3">
          {badge}
          <ChevronDown size={18} className={`text-foreground-muted transition-transform duration-200 ${shown ? "rotate-180" : ""}`} />
        </div>
      </button>
      {shown && <div className="border-t border-border px-5 py-4 space-y-4">{children}</div>}
    </Card>
  );
}

export function Field({ label, children }) {
  return (
    <label className="block">
      <span className="block text-[12px] font-semibold text-foreground-muted mb-1.5">{label}</span>
      {children}
    </label>
  );
}

export function FieldError({ message }) {
  if (!message) return null;
  return <p className="mt-1 text-[11px] font-medium text-error">{message}</p>;
}

// A labelled number box with its unit inside and its error below. The help button stays outside the label, so clicking it never focuses the box.
export function NumberField({ label, unit, help, error, value, onChange, disabled, max, step = "1", placeholder, testId }) {
  return (
    <div>
      <div className="mb-1.5 flex items-center gap-1">
        <span className="text-[12px] font-semibold text-foreground-muted">{label}</span>
        {help && <HelpTip text={help} />}
      </div>
      <div className="relative">
        <input type="number" min="0" max={max} step={step} aria-label={label} aria-invalid={!!error} disabled={disabled} placeholder={placeholder}
          data-testid={testId} value={value ?? ""} onChange={(e) => onChange(e.target.value)}
          className={`${inputClass} pr-14 ${error ? "!border-error" : ""} ${disabled ? "opacity-60 cursor-not-allowed" : ""}`} />
        {unit && <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-foreground-muted">{unit}</span>}
      </div>
      <FieldError message={error} />
    </div>
  );
}

// Help text on hover, keyboard focus or tap.
export function HelpTip({ text }) {
  return (
    <span className="group relative inline-flex">
      <button type="button" aria-label={`Help: ${text}`}
        className="rounded-full text-foreground-muted hover:text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-error/40">
        <HelpCircle size={13} />
      </button>
      <span role="tooltip"
        className="pointer-events-none invisible absolute left-1/2 top-full z-30 mt-1.5 w-56 max-w-[70vw] -translate-x-1/2 rounded-[10px] border border-border bg-surface px-3 py-2 text-[11px] font-normal leading-relaxed text-foreground opacity-0 shadow-lg transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100">
        {text}
      </span>
    </span>
  );
}
