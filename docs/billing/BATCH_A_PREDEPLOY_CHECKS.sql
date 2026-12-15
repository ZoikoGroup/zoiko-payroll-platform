-- =====================================================================
-- Batch A pre-deploy checks  (READ-ONLY: SELECT statements only)
-- Run in pgAdmin against the database that is about to be migrated, BEFORE
-- `alembic upgrade head`. Nothing here writes, locks for long, or changes data.
--
-- Covers migrations: d1a7c3e9b5f2, e2b8d4f6a1c3, f3c9e5a7b1d4,
--                    a5d1f7c3e9b2, b6e2a8d4f0c1
-- Each query states what it should return. Any rows returned = look before deploying.
-- The migrations themselves are written so that none of these can make them FAIL
-- (see notes per check); these queries tell you which legacy rows are affected.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 0. Where is the database now?
--    Should return exactly 1 row with c0f6d2b8e4a5 (the revision d1a7c3e9b5f2 builds on),
--    unless other migrations on main were already applied after it; any other
--    value means the migration chain has to be checked before deploying.
-- ---------------------------------------------------------------------
SELECT version_num AS current_alembic_revision FROM alembic_version;


-- ---------------------------------------------------------------------
-- 1. d1a7c3e9b5f2  billing_stripe_events (new table, UNIQUE event_id)
--    Should return 0 rows. A row here means the table already exists
--    (migration is idempotent-unsafe if someone created it by hand).
-- ---------------------------------------------------------------------
SELECT table_name
FROM information_schema.tables
WHERE table_schema = current_schema() AND table_name = 'billing_stripe_events';


-- ---------------------------------------------------------------------
-- 2. e2b8d4f6a1c3  billing_dunning_notices (new table, UNIQUE org+cycle+kind)
--    Should return 0 rows (same reason as check 1).
-- ---------------------------------------------------------------------
SELECT table_name
FROM information_schema.tables
WHERE table_schema = current_schema() AND table_name = 'billing_dunning_notices';


-- ---------------------------------------------------------------------
-- 3a. f3c9e5a7b1d4  ck_billing_invoice_credited_range
--     CHECK (credited >= 0 AND refunded >= 0 AND credited + refunded <= max(total,0))
--     Credits are summed from billing_credit_notes; refunds from the
--     REFUND_ISSUED audit rows (that is what the migration backfills from).
--     Should return 0 rows. Rows returned are invoices whose HISTORY already
--     exceeds the total (for example a refund submitted twice before idempotency
--     keys). The migration does not fail on them: it clamps the backfilled
--     amounts to the total. Review each row (compare with Stripe) so the
--     clamped figure is the right one.
-- ---------------------------------------------------------------------
WITH credits AS (
    SELECT invoice_id, SUM(amount) AS credited
    FROM billing_credit_notes
    GROUP BY invoice_id
),
refunds AS (
    SELECT organization_id,
           payload ->> 'stripe_invoice_id' AS stripe_invoice_id,
           SUM(COALESCE((payload ->> 'amount_cents')::numeric, 0)) / 100 AS refunded
    FROM billing_commercial_audit_events
    WHERE event_type = 'REFUND_ISSUED'
    GROUP BY organization_id, payload ->> 'stripe_invoice_id'
)
SELECT i.id AS invoice_id, i.organization_id, i.stripe_invoice_id, i.total,
       COALESCE(c.credited, 0) AS credited_from_notes,
       COALESCE(r.refunded, 0) AS refunded_from_audit,
       COALESCE(c.credited, 0) + COALESCE(r.refunded, 0) AS credits_plus_refunds
FROM billing_invoices i
LEFT JOIN credits c ON c.invoice_id = i.id
LEFT JOIN refunds r ON r.organization_id = i.organization_id AND r.stripe_invoice_id = i.stripe_invoice_id
WHERE COALESCE(c.credited, 0) + COALESCE(r.refunded, 0) > GREATEST(i.total, 0)
ORDER BY i.id;

-- 3b. Invoices with a NEGATIVE total (the check treats the cap as 0 for these).
--     Informational. Expected: 0 rows (a credit note against such an invoice is refused).
SELECT id AS invoice_id, organization_id, stripe_invoice_id, total
FROM billing_invoices
WHERE total < 0;

-- 3c. f3c9e5a7b1d4  uq_billing_credit_notes_stripe_id (new nullable column, UNIQUE)
--     Cannot be violated: the column is created empty (all NULL; NULLs never collide).
--     Informational only: credit notes that exist today (they will have no Stripe id).
--     Expected: any number; just confirms what the backfill will read.
SELECT COUNT(*) AS existing_credit_notes FROM billing_credit_notes;


-- ---------------------------------------------------------------------
-- 4. a5d1f7c3e9b2  ck_plan_version_maker_checker / ck_price_item_maker_checker
--    CHECK (approver <> author AND publisher <> author, ignoring NULLs)
--    The author/approver/publisher columns do not exist yet and are created
--    empty (NULL), so the check cannot fail on any existing row. This is the
--    equivalent "would break" test on the NEW columns: it will be 0 by construction.
--    What matters for legacy data is shown below instead:
--
--    4a. Plan versions that are already PUBLISHED/APPROVED but will have NO
--        recorded author. Expected: any number (all existing published versions).
--        They stay live. They cannot be re-approved/published through the API
--        (the API fails closed when the author is unknown), which is intended.
-- ---------------------------------------------------------------------
SELECT status, COUNT(*) AS versions_without_author_after_migration
FROM billing_plan_versions
GROUP BY status
ORDER BY status;

--    4b. Price catalog items by status (same reasoning). Informational.
SELECT status, COUNT(*) AS price_items_without_author_after_migration
FROM billing_price_catalog_items
GROUP BY status
ORDER BY status;


-- ---------------------------------------------------------------------
-- 5. b6e2a8d4f0c1  ck_billing_plan_code_format
--    CHECK (code ~ '^[A-Z0-9_]{2,30}$')   -- added NOT VALID
--    Should return 0 rows. Rows returned are plans whose code does not match
--    (for example a lowercase code created before this release). The migration
--    still succeeds: NOT VALID means existing rows are not rejected. But PostgreSQL
--    re-checks a row whenever it is UPDATEd, so such a plan could not be edited
--    until its code is corrected. Decide per row: rename the code, or leave the
--    plan untouched.
-- ---------------------------------------------------------------------
SELECT id AS plan_id, code, name
FROM billing_plans
WHERE code !~ '^[A-Z0-9_]{2,30}$'
ORDER BY id;

-- 5b. Codes that would collide once compared case-insensitively. Should return 0 rows.
SELECT UPPER(code) AS code_upper, COUNT(*) AS plans
FROM billing_plans
GROUP BY UPPER(code)
HAVING COUNT(*) > 1;
