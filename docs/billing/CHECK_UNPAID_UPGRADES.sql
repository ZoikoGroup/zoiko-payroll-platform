-- CHECK_UNPAID_UPGRADES.sql - organizations that may have moved to a paid plan without paying. READ-ONLY SELECTs: nothing here changes data.
-- Run against the target database and review each row by hand (Stripe dashboard + the org's audit trail). A row is a lead, not proof.
-- "Paid plan" = the plan has a PUBLISHED catalog price above 0. Contract (order form) organizations are excluded on purpose.

-- 1. Orgs ACTIVE or PAST_DUE on a paid plan (a trial is free by design and not listed) with NO Stripe subscription, NO paid invoice in the current period and NO order form. expect 0 rows
SELECT o.id AS organization_id, o.organization_name, s.status, p.code AS plan_code, s.stripe_subscription_id,
       s.current_period_start, s.current_period_end, s.billing_authority
FROM billing_subscriptions s
JOIN organizations o        ON o.id = s.organization_id
JOIN billing_plan_versions v ON v.id = s.plan_version_id
JOIN billing_plans p         ON p.id = v.plan_id
WHERE s.status IN ('ACTIVE', 'PAST_DUE')
  AND EXISTS (SELECT 1 FROM billing_price_catalog_items c
              WHERE c.component_type = p.code AND c.status = 'PUBLISHED' AND c.unit_amount > 0)
  AND (s.stripe_subscription_id IS NULL OR s.stripe_subscription_id = '')
  AND NOT EXISTS (SELECT 1 FROM billing_invoices i
                  WHERE i.organization_id = s.organization_id AND UPPER(i.status) = 'PAID'
                    AND COALESCE(i.paid_at, i.issued_at) >= s.current_period_start
                    AND COALESCE(i.paid_at, i.issued_at) <= s.current_period_end)
  AND NOT EXISTS (SELECT 1 FROM enterprise_order_forms f WHERE f.organization_id = s.organization_id)
ORDER BY o.id;

-- 2. ACTIVE orgs on a paid plan WITH a Stripe subscription but NO paid invoice in the current period (an upgrade whose payment never arrived,
--    or a period that has not billed yet). Check each in Stripe. expect 0 rows (a freshly renewed org can appear for a few minutes)
SELECT o.id AS organization_id, o.organization_name, s.status, p.code AS plan_code, s.stripe_subscription_id,
       s.current_period_start, s.current_period_end
FROM billing_subscriptions s
JOIN organizations o        ON o.id = s.organization_id
JOIN billing_plan_versions v ON v.id = s.plan_version_id
JOIN billing_plans p         ON p.id = v.plan_id
WHERE s.status = 'ACTIVE'
  AND s.stripe_subscription_id IS NOT NULL AND s.stripe_subscription_id <> ''
  AND EXISTS (SELECT 1 FROM billing_price_catalog_items c
              WHERE c.component_type = p.code AND c.status = 'PUBLISHED' AND c.unit_amount > 0)
  AND NOT EXISTS (SELECT 1 FROM billing_invoices i
                  WHERE i.organization_id = s.organization_id AND UPPER(i.status) = 'PAID'
                    AND COALESCE(i.paid_at, i.issued_at) >= s.current_period_start
                    AND COALESCE(i.paid_at, i.issued_at) <= s.current_period_end)
  AND NOT EXISTS (SELECT 1 FROM enterprise_order_forms f WHERE f.organization_id = s.organization_id)
ORDER BY o.id;

-- 3. Self-service plan changes with no payment reference (the audit row written since 2026-12-21 carries payment_reference for upgrades;
--    older rows never did, so every pre-fix upgrade will list here for review). Information only.
SELECT e.organization_id, e.created_at, e.actor_user_id,
       e.payload ->> 'from_plan_version_id' AS from_version, e.payload ->> 'to_plan_version_id' AS to_version,
       e.payload ->> 'scheduled_only' AS scheduled_only, e.payload ->> 'payment_reference' AS payment_reference
FROM billing_commercial_audit_events e
WHERE e.event_type = 'SELF_SERVICE_PLAN_CHANGED'
  AND COALESCE(e.payload ->> 'scheduled_only', 'false') <> 'true'
  AND (e.payload ->> 'payment_reference') IS NULL
ORDER BY e.created_at DESC;

-- 4. Upgrades requested but still unpaid (the org should still be on its old plan). Information only.
SELECT e.organization_id, e.created_at, e.payload ->> 'to_plan_version_id' AS wanted_version, e.payload ->> 'payment_reference' AS invoice
FROM billing_commercial_audit_events e
WHERE e.event_type = 'UPGRADE_PENDING_PAYMENT'
  AND NOT EXISTS (SELECT 1 FROM billing_commercial_audit_events later
                  WHERE later.organization_id = e.organization_id AND later.id > e.id
                    AND later.event_type IN ('PLAN_UPGRADED', 'SELF_SERVICE_PLAN_CHANGED'))
ORDER BY e.created_at DESC;
