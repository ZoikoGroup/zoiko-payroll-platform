# Billing overhaul: rollback plan

Written for: the engineer on call when a billing overhaul change has to be undone in production.

What each part changed, how to undo it, and what to check afterwards. Undo in this order:
**code first, then migrations, then the backfill**. Code from the overhaul must never run
against a database without its migrations, and an older code version runs fine against the
newer schema (every schema change is additive), so the code goes back first.

## 0. What shipped

| Part | Commit | Migration | Data written by scripts |
|---|---|---|---|
| P1 plan resolver, sign-up paths, INCOMPLETE status, trial lock-out fix | `ae448989` | `b6d41e9a2c73` (adds `organizations.signup_*`, `billing_subscriptions.scheduled_plan_version_id`) | — |
| P2 Revenue & Collections | `ae448989` | — | — |
| P3 registry, Stripe re-sync, date helper, backfill script | `ae448989` | — | `scripts/billing_signup_backfill.py --apply` (only if run) |
| P4 documents + email engine | P4 commit | `d304f3ca7228` (adds `billing_documents`, `billing_document_sequences`, `communication_events.billing_document_id`) | — |
| P5 tests + these documents | P5 commit | — | — |

Check the real commit ids with `git log --oneline -- backend/app/modules/billing` before
reverting.

## 1. Undo the code

1. On a branch from `main`, `git revert <commit>` for each part to undo, newest first
   (P4 commit, then `ae448989`). Open a PR; let the `test` check run; merge; deploy.
2. Leave the migrations in place for now (section 2 says when to remove them). The older
   code ignores the new columns and tables.

What happens to data created while the overhaul was live, once its code is gone:

| Data | After a code rollback |
|---|---|
| Trials created on Core (`plan_version_id` = Core) | **Stay on Core.** The old code grants the stored plan, so these orgs keep Core limits until their trial is converted. If they should get the old Professional trial, a Super Admin converts or the plan is set per org - decide before rolling back |
| `scheduled_plan_version_id` | Ignored by the old code. At the first real charge the old `invoice.paid` handler does not promote it, but `customer.subscription.updated` sets `plan_version_id` from the Stripe price, so card trials still end on the plan they pay for |
| Subscriptions in `INCOMPLETE` | The old code does not know this status: those orgs are blocked by `require_active_subscription`. **List them first** (`SELECT organization_id FROM billing_subscriptions WHERE status = 'INCOMPLETE'`) and resolve each (they pay → ACTIVE; abandon → CANCELLED) before the code rollback |
| Card trials past their end | The old trial sweep expires Stripe-backed trials again (the lock-out risk fixed in P1). Check none is past its end while waiting for Stripe |
| Zoiko documents / document emails | Stay in the tables; the old UI does not show them. Export them (section 2) if the tables will be dropped |
| Trial reminder job | Gone with the code. Nothing to clean up |

## 2. Undo the migrations (only after the code rollback is deployed)

Run from `backend/` on the target environment, after printing which database you are
connected to. Take a database backup first.

**P4 - `d304f3ca7228`.** Dropping it deletes every stored document PDF. First export them:

```
python -m scripts.export_billing_documents --out <safe folder>
```

(read-only; writes each PDF plus `index.csv` with checksums). Keep that folder. Then:

```
BILLING_DOCUMENTS_DOWNGRADE_CONFIRMED=1 alembic downgrade b6d41e9a2c73
```

Without the variable the downgrade refuses while Zoiko-issued documents exist. Customer-signed
contract PDFs uploaded on the Order Forms page (`kind = signed_contract`, `source = upload`) are
stored in the same table and are NOT counted by that check: the export above includes them, so
always run it first.

**P1 - `b6d41e9a2c73`.** Drops `organizations.signup_*` and
`billing_subscriptions.scheduled_plan_version_id`. The recorded sign-up intent is lost (it
cannot be re-derived exactly later). If unsure, keep this migration: it is harmless to the
old code.

```
alembic downgrade 49a6301fb17b
```

A downgrade on production must also be reflected in `main` (otherwise the next deploy
re-applies it). Never leave production on a migration `main` does not have: every deploy
from `main` fails until they match.

## 3. Undo the backfill (only if `--apply` was run)

The backfill only filled empty columns; its run file lists every value it wrote:

```
python -m scripts.billing_signup_backfill --revert backend/var/billing_backfill/run-<timestamp>.json
```

It restores only values that still hold what the run wrote, and reports the ones edited
since. Revert the backfill **before** downgrading `b6d41e9a2c73` (that drops the columns it
filled anyway).

## 4. Partial rollbacks

| Problem | Smallest undo |
|---|---|
| Trial reminder emails misbehave | `TRIAL_REMINDER_ENABLED=false`, restart. No code change |
| All automated trial handling must stop | `TRIAL_SWEEP_ENABLED=false` (also stops reminders) |
| A wrong document was issued | Void it (keeps its number); issue a credit note if money is involved. Numbers are never reused |
| Revenue page wrong | Revert only the P2 files (`billing/revenue_report.py`, the revenue endpoint, `RevenueCollectionsPage.jsx`); no data involved |
| Backfill classified some org wrongly | Revert the run, fix, dry-run again |

## 5. After any rollback, check

1. `alembic current` equals the head of the code that is deployed.
2. Service Health: trial sweep, dunning sweep (and trial reminder, if P4 is still deployed) healthy.
3. Super Admin > Subscriptions & Billing loads; no org shows an unknown status.
4. No org is unexpectedly read-only (`GRACE` / closed) - especially card trials.
5. A Stripe test webhook (`stripe trigger invoice.paid` in test mode) is accepted.
