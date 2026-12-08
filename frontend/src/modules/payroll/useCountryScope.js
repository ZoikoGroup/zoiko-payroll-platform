import { useCallback, useEffect, useMemo, useState } from "react";
import { getCountryNameFromCode } from "../../utils/currency";
import { useEntitledCountries, toEmployeeCountryCode } from "./EntitledCountriesContext";

// Page-level country filter shared by Attendance and Leave.
//
// * An employee's country is the EFFECTIVE country the server roster returns
//   (their own, else the organization's — the rule the payroll run's
//   attendance check uses). `fallbackCountry` only covers rows without one.
// * Options are the org's plan-entitled countries, each with its employee
//   count. Employees in a country the plan no longer covers (after a
//   downgrade) are grouped under "Not on your plan" instead of vanishing.
// * The dropdown only shows when there is a choice to make; "" = every
//   country, which is exactly the page as it was before the filter.
// * The choice is remembered per page for the browser session.

export const ALL_COUNTRIES = "";
export const OTHER_COUNTRIES = "__other__";

export function employeeCountryOf(emp, fallbackCountry = "") {
  return toEmployeeCountryCode(emp?.countryCode || emp?.country_code || emp?.country || fallbackCountry);
}

export function useCountryScope({ employees, storageKey, fallbackCountry = "" }) {
  const { entitledEmployeeCodes, primaryEmployeeCode, loaded } = useEntitledCountries();
  const fallback = toEmployeeCountryCode(fallbackCountry || primaryEmployeeCode || "");
  const countryOf = useCallback((emp) => employeeCountryOf(emp, fallback), [fallback]);

  const [country, setCountryState] = useState(() => {
    try { return sessionStorage.getItem(storageKey) || ALL_COUNTRIES; } catch { return ALL_COUNTRIES; }
  });
  const setCountry = useCallback((next) => {
    const value = next || ALL_COUNTRIES;
    setCountryState(value);
    try { sessionStorage.setItem(storageKey, value); } catch { /* storage unavailable — non-fatal */ }
  }, [storageKey]);

  const counts = useMemo(() => {
    const map = new Map();
    (employees || []).forEach((emp) => {
      const code = countryOf(emp);
      map.set(code, (map.get(code) || 0) + 1);
    });
    return map;
  }, [employees, countryOf]);

  // Until entitlements load (or if they fail), offer the countries the
  // employees are actually in, so the filter still works.
  const entitled = useMemo(() => {
    const list = loaded && entitledEmployeeCodes?.length
      ? entitledEmployeeCodes
      : [...counts.keys()].filter(Boolean);
    return Array.from(new Set(list.map(toEmployeeCountryCode).filter(Boolean)));
  }, [loaded, entitledEmployeeCodes, counts]);

  const otherCount = useMemo(
    () => [...counts.entries()].reduce((n, [code, c]) => (entitled.includes(code) ? n : n + c), 0),
    [counts, entitled],
  );

  const matches = useCallback((emp) => {
    if (!country) return true;
    const code = countryOf(emp);
    return country === OTHER_COUNTRIES ? !entitled.includes(code) : code === country;
  }, [country, countryOf, entitled]);

  // Drop a stale choice (a country removed from the plan, or an "other"
  // bucket that is now empty).
  useEffect(() => {
    if (!loaded || !country) return;
    const stale = country === OTHER_COUNTRIES ? otherCount === 0 : !entitled.includes(country);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (stale) setCountry(ALL_COUNTRIES);
  }, [loaded, country, entitled, otherCount, setCountry]);

  const options = useMemo(() => {
    const total = (employees || []).length;
    const list = [
      { value: "ALL", label: `All countries (${total})` },
      ...entitled.map((code) => ({
        value: code, code, label: `${getCountryNameFromCode(code) || code} (${counts.get(code) || 0})`,
      })),
    ];
    if (otherCount > 0) list.push({ value: OTHER_COUNTRIES, label: `Not on your plan (${otherCount})` });
    return list;
  }, [employees, entitled, counts, otherCount]);

  const serverCountry = !country
    ? undefined
    : country === OTHER_COUNTRIES
      ? [...counts.keys()].filter((code) => code && !entitled.includes(code)).join(",") || undefined
      : country;

  const label = !country
    ? ""
    : country === OTHER_COUNTRIES ? "countries not on your plan" : getCountryNameFromCode(country) || country;

  return {
    country,
    setCountry,
    countryOf,
    matches,
    options,
    label,
    // What to send as the server's `country` parameter: the code, or for the
    // "Not on your plan" bucket the comma-separated codes it covers.
    serverCountry,
    show: entitled.length > 1 || otherCount > 0,
    isOther: country === OTHER_COUNTRIES,
  };
}
