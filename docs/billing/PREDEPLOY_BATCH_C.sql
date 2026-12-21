-- Batch C pre-deploy checks (all migrations added since a822e4ae). READ-ONLY SELECTs: nothing here changes data.
-- Run against the target database BEFORE deploying. Every query marked "expect 0 rows" should return nothing.
--
-- Migrations since a822e4ae (single alembic head after them: d1a7e3c9f5b6):
--   c7a3e1d9f5b4  billing_invoices: add number, due_date, paid_at, subtotal (nullable); backfill; UNIQUE (number)   <- risky: unique on existing rows
--   d8b4f2a6c1e3  new table inapp_notifications                                                                      <- no existing rows touched
--   e9c5a3b7d1f2  enterprise_order_forms: add acceptance_status NOT NULL default 'ACCEPTED', sent_at, accepted_at   <- NOT NULL, but has a server default
--   d1a7e3c9f5b6  attendance/overtime override + weekly hours columns (all nullable)                                 <- not billing; nullable adds only
-- The billing migrations skip bad rows instead of failing. A row below means "that invoice will show no number", not "the deploy breaks".
-- No migration was added by the billing fix batch of 21 Dec 2026 (settings live in platform_settings JSON).

-- 1. c7a3e1d9f5b4: two invoices pointing at the same Zoiko invoice document number would collide on the UNIQUE constraint. expect 0 rows
SELECT d.number, COUNT(DISTINCT d.billing_invoice_id) AS invoices
FROM billing_documents d
WHERE d.source = 'zoiko' AND d.kind = 'invoice' AND d.number IS NOT NULL AND d.billing_invoice_id IS NOT NULL
GROUP BY d.number
HAVING COUNT(DISTINCT d.billing_invoice_id) > 1;

-- 2. c7a3e1d9f5b4: number is VARCHAR(40); longer document numbers are skipped by the backfill. expect 0 rows
SELECT d.id, d.number, LENGTH(d.number) AS length
FROM billing_documents d
WHERE d.source = 'zoiko' AND d.kind = 'invoice' AND d.billing_invoice_id IS NOT NULL AND LENGTH(d.number) > 40;

-- 3. c7a3e1d9f5b4: subtotal = total - tax_amount; a NULL total gives a NULL subtotal. expect 0 rows
SELECT id FROM billing_invoices WHERE total IS NULL;

-- 4. e9c5a3b7d1f2: existing order forms are marked ACCEPTED (they were already signed). Draft order forms that were never signed would be
--    mislabelled. List any form that has no signed document, then decide by hand. expect 0 rows
SELECT f.id, f.organization_id, f.contract_reference, f.created_at
FROM enterprise_order_forms f
WHERE NOT EXISTS (
  SELECT 1 FROM billing_documents d
  WHERE d.organization_id = f.organization_id AND d.kind = 'order_form'
);

-- 5. After deploy (information only): exactly one row, and it must be d1a7e3c9f5b6.
-- SELECT version_num FROM alembic_version;
