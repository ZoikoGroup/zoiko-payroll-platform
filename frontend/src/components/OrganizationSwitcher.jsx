import { useEffect, useRef, useState } from "react";
import { ArrowLeftRight, Check, Plus } from "lucide-react";
import { apiFetch, clearSession, getRefreshToken, setSession } from "../api/client";
import { ROLE_DEFAULT_REDIRECT, ROLE_LABELS } from "../config/roles";
import { useOpenRegistrationCountries } from "../utils/pausedCountries";
import { getJurisdictionTaxFields, primaryTaxValue, validateJurisdictionTaxIds } from "../utils/jurisdictionTax";
import { getDefaultTimezoneForCountry } from "../utils/registrationRegions";
import Modal from "./Modal";

// Multi-organization sign-in (shown only when the server has it switched on).
// One email can belong to several organizations; the browser works in ONE of
// them at a time. Switching asks the server for a session in the other
// organization (it checks the person really belongs there), ends the current
// session, and reloads the whole app so nothing from the old organization stays
// on screen or in memory.
function homeFor(role) {
  return ROLE_DEFAULT_REDIRECT[role] || "/payroll";
}

async function switchTo(organizationId) {
  const data = await apiFetch("/api/auth/switch-organization", {
    method: "POST",
    body: { organizationId, refreshToken: getRefreshToken() },
  });
  if (data.access_token) {
    setSession(data);
    window.location.assign(homeFor(data.user?.role));
    return;
  }
  // The other organization needs the second factor first: finish it on the sign-in page.
  clearSession();
  const fragment = new URLSearchParams({
    mfa_token: data.mfa_token || "",
    mfa_mode: data.mfa_enrollment_required ? "enroll" : "challenge",
  });
  window.location.assign(`/login#${fragment.toString()}`);
}

function CreateOrganizationModal({ onClose, onCreated }) {
  const countries = useOpenRegistrationCountries();
  const [organization, setOrganization] = useState("");
  const [country, setCountry] = useState("");
  // The country's own registration IDs, same fields and format rules as the
  // public sign-up page (Germany, for example, needs its Steuernummer).
  const [taxIds, setTaxIds] = useState({});
  const [taxNo, setTaxNo] = useState("");
  const [terms, setTerms] = useState(false);
  const taxFields = getJurisdictionTaxFields(country);
  const missingRequired = taxFields.some((f) => f.required && !(taxIds[f.key] || "").trim());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function submit(e) {
    e.preventDefault();
    const formatErrors = validateJurisdictionTaxIds(country, taxIds);
    if (formatErrors.length) {
      setError(formatErrors.map((x) => x.message).join(" "));
      return;
    }
    setBusy(true);
    setError(null);
    const hasTaxIdentifiers = taxFields.length > 0;
    const cleanIds = Object.fromEntries(
      Object.entries(taxIds).map(([k, v]) => [k, String(v || "").trim()]).filter(([, v]) => v),
    );
    try {
      const created = await apiFetch("/api/auth/organizations", {
        method: "POST",
        body: {
          organization: organization.trim(),
          country,
          timezone: getDefaultTimezoneForCountry(country) || undefined,
          terms_accepted: terms,
          tax_no: hasTaxIdentifiers ? primaryTaxValue(country, cleanIds) || undefined : taxNo.trim() || undefined,
          tax_identifiers: hasTaxIdentifiers && Object.keys(cleanIds).length ? cleanIds : undefined,
        },
      });
      await onCreated(created);
    } catch (err) {
      setError(err.message || "Could not create the organization.");
      setBusy(false);
    }
  }

  return (
    <Modal title="Create another organization" onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <p className="text-sm text-foreground-muted">
          The new organization uses your current login. You become its Organization Admin, and its payroll data is
          kept completely separate from your other organizations.
        </p>
        <label className="block text-sm font-medium text-foreground">
          Organization name
          <input
            required maxLength={200} value={organization} onChange={(e) => setOrganization(e.target.value)}
            className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm"
          />
        </label>
        <label className="block text-sm font-medium text-foreground">
          Country
          <select
            required value={country}
            onChange={(e) => {
              setCountry(e.target.value);
              setTaxIds({});
            }}
            className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm"
          >
            <option value="">Select country</option>
            {countries.map((name) => <option key={name} value={name}>{name}</option>)}
          </select>
        </label>
        {taxFields.map((field) => (
          <label key={field.key} className="block text-sm font-medium text-foreground">
            {field.label}{field.required ? " *" : ""}
            <input
              required={Boolean(field.required)} maxLength={60} spellCheck={false} autoCapitalize="characters"
              value={taxIds[field.key] || ""} placeholder={`e.g. ${field.example}`}
              onChange={(e) => setTaxIds((prev) => ({ ...prev, [field.key]: e.target.value }))}
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm"
            />
          </label>
        ))}
        {country && taxFields.length === 0 && (
          <label className="block text-sm font-medium text-foreground">
            Tax registration no.
            <input
              maxLength={60} value={taxNo} onChange={(e) => setTaxNo(e.target.value)} placeholder="e.g. EIN, VAT no."
              className="mt-1 w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm"
            />
          </label>
        )}
        <label className="flex items-start gap-2 text-sm text-foreground">
          <input type="checkbox" checked={terms} onChange={(e) => setTerms(e.target.checked)} required className="mt-0.5" />
          I accept the registration terms for this organization.
        </label>
        {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-lg border border-border px-3 py-2 text-sm">Cancel</button>
          <button
            type="submit" disabled={busy || !organization.trim() || !country || !terms || missingRequired}
            className="rounded-lg bg-blue-600 px-3 py-2 text-sm font-semibold text-white disabled:opacity-60"
          >
            {busy ? "Creating…" : "Create and open"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export default function OrganizationSwitcher() {
  const [state, setState] = useState(null);
  const [open, setOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const menuRef = useRef(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch("/api/auth/organizations")
      .then((data) => !cancelled && setState(data))
      .catch(() => !cancelled && setState(null));
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const close = (event) => {
      if (menuRef.current && !menuRef.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const organizations = state?.organizations || [];
  if (!state?.multi_org_enabled || (organizations.length < 2 && !state.can_create_organization)) return null;

  async function choose(org) {
    if (org.current) {
      setOpen(false);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await switchTo(org.organization_id);
    } catch (err) {
      setError(err.message || "Could not switch organization.");
      setBusy(false);
    }
  }

  return (
    <div className="relative" ref={menuRef}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Switch organization"
        className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-border bg-surface px-2.5 text-xs font-semibold text-foreground-muted transition hover:bg-surface-muted hover:text-foreground"
      >
        <ArrowLeftRight size={14} aria-hidden="true" />
        <span className="hidden sm:inline">Switch organization</span>
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-30 mt-2 w-72 rounded-xl border border-border bg-surface p-1 shadow-lg">
          {organizations.map((org) => (
            <button
              key={org.organization_id}
              type="button"
              role="menuitem"
              disabled={busy}
              onClick={() => choose(org)}
              className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm hover:bg-surface-muted disabled:opacity-60"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold text-foreground">{org.organization_name}</span>
                <span className="block truncate text-xs text-foreground-muted">
                  {[ROLE_LABELS[org.role] || org.role, org.country].filter(Boolean).join(" · ")}
                </span>
              </span>
              {org.current && <Check size={16} className="text-blue-600" aria-label="Current organization" />}
            </button>
          ))}
          {state.can_create_organization && (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false);
                setCreating(true);
              }}
              className="mt-1 flex w-full items-center gap-2 rounded-lg border-t border-border px-3 py-2 text-left text-sm font-semibold text-blue-700 hover:bg-surface-muted"
            >
              <Plus size={16} aria-hidden="true" /> Create another organization
            </button>
          )}
          {error && <p role="alert" className="px-3 py-2 text-xs text-red-700">{error}</p>}
        </div>
      )}
      {creating && (
        <CreateOrganizationModal
          onClose={() => setCreating(false)}
          onCreated={(created) => switchTo(created.organization_id)}
        />
      )}
    </div>
  );
}
