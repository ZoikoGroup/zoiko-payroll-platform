-- Pre-deploy check for the payment-terms range change (D8: 0 to 120 days). READ-ONLY SELECTs: nothing here changes data.
-- Run against the target database BEFORE deploying. Every query should return 0 rows.
-- A row here does not break the deploy: an out-of-range value is ignored at run time and the next rule applies
-- (an order form falls back to the saved default, a bad saved default falls back to 30 days). But the invoice due date
-- would then differ from what the Super Admin typed, so review each row and fix it from the Super Admin screens.

-- 1. A saved platform default outside 0-120 days (or not a whole number). expect 0 rows
SELECT key, value
FROM platform_settings
WHERE key = 'billing.payment_terms'
  AND (
        (value::jsonb ->> 'days') IS NULL
     OR (value::jsonb ->> 'days') !~ '^[0-9]+$'
     OR (value::jsonb ->> 'days')::numeric > 120
  );

-- 2. An order form carrying its own payment_terms_days outside 0-120 (or not a whole number). expect 0 rows
SELECT id, organization_id, status, negotiated_price_terms ->> 'payment_terms_days' AS payment_terms_days
FROM enterprise_order_forms
WHERE negotiated_price_terms::jsonb ? 'payment_terms_days'
  AND COALESCE(negotiated_price_terms::jsonb ->> 'payment_terms_days', '') <> ''
  AND (
        (negotiated_price_terms::jsonb ->> 'payment_terms_days') !~ '^[0-9]+$'
     OR (negotiated_price_terms::jsonb ->> 'payment_terms_days')::numeric > 120
  );
