// Registration countries the server has paused (GET /api/auth/paused-countries).
// Italy is paused by default (IT_TENANT_ONBOARDING_ENABLED off, 2026-12-08), so the
// sign-up list hides it before the server answers; the server refuses it anyway.
import { useEffect, useState } from "react";
import { API_BASE } from "../api/client";
import { REGISTRATION_COUNTRIES } from "./registrationRegions";

// Mexico and Brazil are paused by default too (MX_ / BR_JURISDICTION_ENABLED off, 2026-12-10).
export const DEFAULT_PAUSED_COUNTRIES = ["Italy", "Mexico", "Brazil"];
let pausedPromise = null;

export function loadPausedCountries() {
  if (!pausedPromise) {
    pausedPromise = fetch(`${API_BASE}/api/auth/paused-countries`, { credentials: "include" })
      .then((res) => (res.ok ? res.json() : { countries: DEFAULT_PAUSED_COUNTRIES }))
      .then((body) => (Array.isArray(body?.countries) ? body.countries : DEFAULT_PAUSED_COUNTRIES))
      .catch(() => {
        pausedPromise = null;
        return DEFAULT_PAUSED_COUNTRIES;
      });
  }
  return pausedPromise;
}

export function openRegistrationCountries(paused = DEFAULT_PAUSED_COUNTRIES) {
  return REGISTRATION_COUNTRIES.filter((name) => !paused.includes(name));
}

export function usePausedCountries() {
  const [paused, setPaused] = useState(DEFAULT_PAUSED_COUNTRIES);
  useEffect(() => {
    let alive = true;
    loadPausedCountries().then((list) => { if (alive) setPaused(list); });
    return () => { alive = false; };
  }, []);
  return paused;
}

export function useOpenRegistrationCountries() {
  return openRegistrationCountries(usePausedCountries());
}
