import CountrySelect from "../../components/jurisdiction/CountrySelect";
import { ALL_COUNTRIES } from "./useCountryScope";

// The page-level country dropdown for a useCountryScope() scope; renders
// nothing when the org has only one country to choose from.
export default function CountryScopeSelect({ scope, testId, className = "sm:w-60" }) {
  if (!scope.show) return null;
  return (
    <CountrySelect
      value={scope.country || "ALL"}
      onChange={(v) => scope.setCountry(v === "ALL" ? ALL_COUNTRIES : v)}
      ariaLabel="Country"
      testId={testId}
      className={className}
      buttonClassName="rounded-[12px] text-[13px]"
      options={scope.options}
    />
  );
}
