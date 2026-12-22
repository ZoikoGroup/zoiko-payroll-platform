import { useCallback, useEffect, useState } from "react";
import { getIndiaStatutoryRecordsOverview } from "../../../service/payrollService";

// India employees and their Form 122 / 124 / 123 records for one tax year (status line + import template).
// `forbidden` (403: not an org / payroll admin) hides the India helpers quietly; Generate keeps working.
// The last answer is kept with the request it answers, so "loading" is derived (no state set inside the effect).
export function useIndiaRecordsOverview(taxYear, enabled = true) {
  const [tick, setTick] = useState(0);
  const [answer, setAnswer] = useState({ key: null, overview: null, error: "", forbidden: false });
  const reload = useCallback(() => setTick((n) => n + 1), []);
  const key = enabled && taxYear ? `${taxYear}#${tick}` : null;

  useEffect(() => {
    if (!key) return undefined;
    let cancelled = false;
    getIndiaStatutoryRecordsOverview(taxYear)
      .then((overview) => { if (!cancelled) setAnswer({ key, overview, error: "", forbidden: false }); })
      .catch((err) => {
        if (cancelled) return;
        const forbidden = err?.status === 403;
        setAnswer({ key, overview: null, forbidden, error: forbidden ? "" : (err?.message || "Could not load the India records.") });
      });
    return () => { cancelled = true; };
  }, [key, taxYear]);

  // While a reload is in flight the previous overview stays on screen (same tax year), so nothing flickers.
  const sameYear = answer.key && key && answer.key.split("#")[0] === taxYear;
  return {
    overview: sameYear ? answer.overview : null,
    error: sameYear ? answer.error : "",
    forbidden: sameYear ? answer.forbidden : false,
    loading: Boolean(key) && answer.key !== key,
    reload,
  };
}
