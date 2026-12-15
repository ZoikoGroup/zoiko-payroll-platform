-- Batch B pre-deploy checks. READ-ONLY SELECTs: nothing here changes data.
-- Run against the target database BEFORE deploying migrations c7a3e1d9f5b4, d8b4f2a6c1e3, e9c5a3b7d1f2.
-- Every query should return 0 rows. The migrations also handle these cases themselves (they skip the bad rows
-- instead of failing), so a row here means "that invoice will show no number", not "the deploy breaks".

-- 1. c7a3e1d9f5b4 adds a UNIQUE constraint on billing_invoices.number, backfilled from the Zoiko invoice document.
--    Two invoices pointing at the same document number would collide. expect 0 rows
SELECT d.number, COUNT(DISTINCT d.billing_invoice_id) AS invoices
FROM billing_documents d
WHERE d.source = 'zoiko' AND d.kind = 'invoice' AND d.number IS NOT NULL AND d.billing_invoice_id IS NOT NULL
GROUP BY d.number
HAVING COUNT(DISTINCT d.billing_invoice_id) > 1;

-- 2. The number column is VARCHAR(40). Document numbers longer than that are skipped by the backfill. expect 0 rows
SELECT d.id, d.number, LENGTH(d.number) AS length
FROM billing_documents d
WHERE d.source = 'zoiko' AND d.kind = 'invoice' AND d.billing_invoice_id IS NOT NULL AND LENGTH(d.number) > 40;

-- 3. subtotal is backfilled as total - tax_amount; a NULL total would give a NULL subtotal (harmless, shown for information). expect 0 rows
SELECT id FROM billing_invoices WHERE total IS NULL;

-- 4. e9c5a3b7d1f2 adds enterprise_order_forms.acceptance_status NOT NULL with default 'ACCEPTED' (every existing form
--    was already signed) and backfills accepted_at = created_at. Nothing can fail; this lists the rows it will mark ACCEPTED. information only
SELECT id, organization_id, contract_reference, created_at FROM enterprise_order_forms ORDER BY id;

-- d8b4f2a6c1e3 only creates the new inapp_notifications table: no existing rows are touched.
