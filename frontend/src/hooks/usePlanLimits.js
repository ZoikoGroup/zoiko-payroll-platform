import { useCallback, useEffect, useState } from "react";
import { getMySubscription } from "../service/billingService";

// The organization's usage vs plan limits (backend billing/plan_limits.py via /billing/my-subscription).
// `blocked(key)` is true only when that key is in Enforce and the next creation would be refused; the server enforces it
// again on every call, so this only decides whether to disable a button and say why.
export default function usePlanLimits() {
  const [items, setItems] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const refresh = useCallback(async () => {
    try {
      const res = await getMySubscription();
      setItems(res?.commercial_state?.plan_limits || []);
    } catch {
      setItems([]);
    } finally {
      setLoaded(true);
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh]); // eslint-disable-line react-hooks/set-state-in-effect
  const get = (key) => items.find((i) => i.key === key) || null;
  const blocked = (key) => Boolean(get(key)?.blocked_now);
  return { items, loaded, get, blocked, refresh };
}

/** "2 of 2 pay schedules used" / "Unlimited pay schedules" / "API access not included". */
export function usageText(l) {
  if (!l) return "";
  if (l.kind === "boolean") return l.included ? `${l.label} included` : `${l.label} not included`;
  if (!l.included) return `${l.label}: not included in your plan`;
  if (l.limit === null || l.limit === undefined) return `Unlimited ${l.noun_plural || l.label.toLowerCase()}`;
  return `${l.usage ?? 0} of ${l.limit} ${l.limit === 1 ? l.noun_singular : l.noun_plural}${l.key === "payroll_runs" ? " this month" : ""} used`;
}

/** The message shown next to a disabled button. */
export function blockedReason(l) {
  if (!l) return "";
  if (l.key === "payroll_runs") return `Your plan allows ${l.limit} payroll ${l.limit === 1 ? "run" : "runs"} per month and you have used them. ${l.upgrade_text}`;
  if (l.key === "api_access") return `API access isn't included in your plan. ${l.upgrade_text}`;
  return `Your plan allows ${l.limit} ${l.noun_plural}. ${l.upgrade_text}`;
}
