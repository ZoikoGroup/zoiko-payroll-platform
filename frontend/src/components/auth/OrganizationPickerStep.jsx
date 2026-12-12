import { useEffect, useState } from "react";
import { Building2, ChevronRight } from "lucide-react";
import { apiFetch } from "../../api/client";
import { AuthAlert } from "./authUi";
import { ROLE_LABELS } from "../../config/roles";

// Multi-organization sign-in: the password (or Google / Microsoft / Apple)
// step proved who the person is, and they belong to more than one
// organization. They pick one; the server checks the single-use selection
// token and that the person really has an active account there, then returns
// the usual next step (MFA or a session) for THAT organization only.
//
// organizations: the list from the login response, or null after a provider
// redirect (then it is fetched with the token, without using the token up).
export default function OrganizationPickerStep({ selectionToken, organizations, onResult, onCancel }) {
  const [choices, setChoices] = useState(organizations || null);
  const [busyId, setBusyId] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (organizations) return undefined;
    let cancelled = false;
    apiFetch("/api/auth/organization-choices", { method: "POST", body: { selectionToken } })
      .then((data) => !cancelled && setChoices(data.organizations || []))
      .catch((err) => !cancelled && setError(err.message || "Your sign-in step has expired. Please sign in again."));
    return () => {
      cancelled = true;
    };
  }, [organizations, selectionToken]);

  async function choose(organizationId) {
    setBusyId(organizationId);
    setError(null);
    try {
      const data = await apiFetch("/api/auth/select-organization", {
        method: "POST",
        body: { selectionToken, organizationId },
      });
      await onResult(data);
    } catch (err) {
      setError(err.message || "Could not open that organization. Please sign in again.");
      setBusyId(null);
    }
  }

  return (
    <div>
      <span className="mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-blue-50 text-blue-700">
        <Building2 size={24} aria-hidden="true" />
      </span>
      <h2 className="text-[28px] font-extrabold leading-tight tracking-[-0.02em] text-slate-900">Choose an organization</h2>
      <p className="mt-2 text-[15px] leading-relaxed text-slate-600">
        Your login belongs to more than one organization. Choose the one to open. You can switch later from the top bar.
      </p>

      {error && <div className="mt-4"><AuthAlert>{error}</AuthAlert></div>}

      <ul className="mt-5 space-y-2" aria-label="Your organizations">
        {choices === null && !error && (
          <li className="rounded-xl border border-slate-200 px-4 py-3 text-[14px] text-slate-500">Loading your organizations…</li>
        )}
        {(choices || []).map((org) => (
          <li key={org.organization_id}>
            <button
              type="button"
              disabled={busyId !== null}
              onClick={() => choose(org.organization_id)}
              className="flex w-full items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left transition hover:border-blue-400 hover:bg-blue-50 focus-visible:outline-2 focus-visible:outline-blue-600 disabled:cursor-wait disabled:opacity-60"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[15px] font-semibold text-slate-900">{org.organization_name}</span>
                <span className="block truncate text-[13px] text-slate-500">
                  {[ROLE_LABELS[org.role] || org.role, org.country, org.organization_code].filter(Boolean).join(" · ")}
                </span>
              </span>
              <span className="text-[13px] font-medium text-blue-700">
                {busyId === org.organization_id ? "Opening…" : <ChevronRight size={18} aria-hidden="true" />}
              </span>
            </button>
          </li>
        ))}
      </ul>

      <button
        type="button"
        onClick={onCancel}
        className="mt-5 text-[14px] font-medium text-blue-700 hover:text-blue-800"
      >
        Back to sign in
      </button>
    </div>
  );
}
