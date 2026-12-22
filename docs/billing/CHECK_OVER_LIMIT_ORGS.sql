-- CHECK_OVER_LIMIT_ORGS.sql - which organizations are over a plan limit TODAY. READ-ONLY SELECTs: nothing here changes data.
-- Run it against production BEFORE switching a limit to "Enforce" (Subscriptions & Billing -> Billing settings -> Plan limits).
-- Switching to Enforce never deletes or downgrades anything: an over-limit organization keeps everything it has and is only
-- refused NEW creation (a new payroll run, a run on a new pay schedule, a new API client) until it is back within the limit or upgrades.
--
-- How the limit is resolved (same order as the app): a live per-organization override, else the contract's negotiated limits
-- (order-form organizations), else the plan version's flag. A limit of NULL = Unlimited (never over). 0 or "no row" = not in the plan.
-- A contract only lists what was negotiated: a count it never mentions is NOT capped (api_access it never mentions is off).
-- Usage definitions (billing/plan_limits.py):
--   payroll_runs   runs CREATED in the current calendar month in the organization's timezone (regular + off-cycle), corrections and reversals excluded
--   max_schedules  distinct pay schedules (NULL = Monthly) among runs whose period started in the last 12 months, corrections excluded
--   api_access     API clients that are not revoked (an org with api_access off but clients in use)

WITH keys(feature_key) AS (VALUES ('payroll_runs'), ('max_schedules'), ('api_access')),

resolved AS (
  SELECT s.organization_id, k.feature_key, ov.id AS override_id, fl.id AS flag_id,
         CASE WHEN ov.id IS NOT NULL THEN 'override'
              WHEN s.billing_authority = 'ENTERPRISE_ORDER_FORM' THEN 'contract'
              ELSE 'plan' END AS source,
         CASE
           WHEN ov.id IS NOT NULL THEN ov.limit_value
           WHEN s.billing_authority = 'ENTERPRISE_ORDER_FORM' THEN (f.negotiated_scale_limits::jsonb ->> k.feature_key)::int
           ELSE fl.limit_value END AS limit_value,
         CASE
           WHEN ov.id IS NOT NULL THEN COALESCE(ov.limit_value, 1) <> 0
           WHEN s.billing_authority = 'ENTERPRISE_ORDER_FORM' THEN
                CASE WHEN f.negotiated_scale_limits::jsonb ? k.feature_key
                     THEN COALESCE((f.negotiated_scale_limits::jsonb ->> k.feature_key)::int, 1) <> 0
                     ELSE k.feature_key <> 'api_access' END
           ELSE fl.id IS NOT NULL AND COALESCE(fl.limit_value, 1) <> 0 END AS included
  FROM billing_subscriptions s
  CROSS JOIN keys k
  LEFT JOIN enterprise_order_forms f ON f.organization_id = s.organization_id
  LEFT JOIN LATERAL (SELECT o.* FROM billing_entitlement_overrides o
                     WHERE o.organization_id = s.organization_id AND o.feature_key = k.feature_key AND o.expires_at > now()
                     ORDER BY o.created_at DESC LIMIT 1) ov ON true
  LEFT JOIN LATERAL (SELECT e.* FROM billing_entitlement_flags e
                     WHERE e.plan_version_id = s.plan_version_id
                       AND e.feature_key IN (k.feature_key, CASE WHEN k.feature_key = 'max_schedules' THEN 'max_payroll_schedules' END)
                     ORDER BY (e.feature_key = k.feature_key) DESC LIMIT 1) fl ON true
),

runs_this_month AS (
  SELECT r.organization_id, count(*) AS used
  FROM payroll_runs r
  JOIN organizations o ON o.id = r.organization_id
  WHERE (r.created_at AT TIME ZONE COALESCE(NULLIF(o.timezone, ''), 'UTC')) >= date_trunc('month', now() AT TIME ZONE COALESCE(NULLIF(o.timezone, ''), 'UTC'))
    AND (r.created_at AT TIME ZONE COALESCE(NULLIF(o.timezone, ''), 'UTC')) <  date_trunc('month', now() AT TIME ZONE COALESCE(NULLIF(o.timezone, ''), 'UTC')) + interval '1 month'
    AND r.period_label NOT ILIKE '%correction%' AND r.period_label NOT ILIKE '%reversal%'
  GROUP BY r.organization_id
),
schedules_in_use AS (
  SELECT r.organization_id, count(DISTINCT COALESCE(r.pay_schedule, 'Monthly')) AS used,
         string_agg(DISTINCT COALESCE(r.pay_schedule, 'Monthly'), ', ') AS schedules
  FROM payroll_runs r
  WHERE r.period_start >= (current_date - 366)
    AND r.period_label NOT ILIKE '%correction%' AND r.period_label NOT ILIKE '%reversal%'
  GROUP BY r.organization_id
),
api_clients AS (
  SELECT organization_id, count(*) AS used FROM machine_clients WHERE revoked_at IS NULL GROUP BY organization_id
)

-- 1. One row per organization and limit that is NOT comfortably inside it, with a verdict:
--    OVER         usage is above the limit today: Enforce refuses its next creation
--    AT_LIMIT     usage equals the limit: allowed today, the NEXT creation would be refused under Enforce
--    NOT_IN_PLAN  the plan/contract has no entry (or 0) for this key: Enforce refuses a new run / second schedule; review before switching
--                 (contract organizations are never capped by omission, so they do not appear here for the count keys)
--    API_IN_USE   api_access is off but the organization has live API clients (they would get 403 under Enforce)
SELECT * FROM (
  SELECT o.id AS organization_id, o.organization_name, o.organization_code, res.feature_key, res.source,
         CASE WHEN res.included THEN COALESCE(res.limit_value::text, 'Unlimited') ELSE 'not in plan' END AS limit_value,
         u.used AS usage, si.schedules AS schedules_in_use,
         CASE
           WHEN res.feature_key = 'api_access' THEN CASE WHEN NOT res.included AND u.used > 0 THEN 'API_IN_USE' END
           WHEN NOT res.included THEN CASE WHEN res.source = 'contract' THEN NULL WHEN u.used > 0 THEN 'OVER' ELSE 'NOT_IN_PLAN' END
           WHEN res.limit_value IS NULL THEN NULL
           WHEN u.used > res.limit_value THEN 'OVER'
           WHEN u.used = res.limit_value THEN 'AT_LIMIT'
         END AS verdict
  FROM resolved res
  JOIN organizations o ON o.id = res.organization_id
  LEFT JOIN runs_this_month rm ON rm.organization_id = res.organization_id
  LEFT JOIN schedules_in_use si ON si.organization_id = res.organization_id
  LEFT JOIN api_clients ac ON ac.organization_id = res.organization_id
  CROSS JOIN LATERAL (SELECT CASE res.feature_key WHEN 'payroll_runs' THEN COALESCE(rm.used, 0)
                                                  WHEN 'max_schedules' THEN COALESCE(si.used, 0)
                                                  ELSE COALESCE(ac.used, 0) END AS used) u
  WHERE o.is_active IS NOT FALSE
) t
WHERE verdict IS NOT NULL
ORDER BY feature_key, CASE verdict WHEN 'OVER' THEN 0 WHEN 'API_IN_USE' THEN 0 WHEN 'AT_LIMIT' THEN 1 ELSE 2 END, organization_id;

-- 2. Warn-mode evidence: who has already been recorded as exceeding a limit (ENTITLEMENT_LIMIT_EXCEEDED) in the last 30 days.
SELECT organization_id, payload->>'feature_key' AS feature_key, count(*) AS times, max(created_at) AS last_seen,
       max((payload->>'usage')::int) AS max_usage, max((payload->>'limit')::int) AS limit_value
FROM billing_commercial_audit_events
WHERE event_type = 'ENTITLEMENT_LIMIT_EXCEEDED' AND created_at >= now() - interval '30 days'
GROUP BY organization_id, payload->>'feature_key'
ORDER BY times DESC;
