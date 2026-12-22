import { Link } from "react-router-dom";
import { blockedReason } from "../hooks/usePlanLimits";

// Shown under a disabled "create" button: why it is disabled and where to go (contract organizations are told to
// contact Zoiko instead, because their plan is changed by the contract, not by checkout).
export default function PlanLimitHint({ limit }) {
  if (!limit?.blocked_now) return null;
  return (
    <p role="status" className="mt-1 text-xs text-foreground-muted" data-testid={`plan-limit-hint-${limit.key}`}>
      {blockedReason(limit)}{" "}
      {!limit.contract && (
        <Link to="/organization-admin/subscription" className="font-medium text-primary hover:underline">Upgrade plan</Link>
      )}
    </p>
  );
}
