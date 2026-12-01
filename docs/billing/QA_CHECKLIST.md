# Billing overhaul: QA checklist

Written for: whoever signs off the billing overhaul (P1-P4) before it is merged to `main`.

**Run this on a LOCAL SQLite backend only, never against production:**

```
cd backend;  .\scripts\local_dev.ps1 -Sqlite -SeedSuperAdmin      # first time
cd frontend; npm run dev
```

Do not use `run_dev_prod_db.ps1`: production has not had migrations `b6d41e9a2c73` /
`d304f3ca7228`, and its startup jobs write real rows. Use Stripe **test mode** keys only, and
`stripe listen --forward-to localhost:8000/api/billing/webhooks/stripe` for webhooks
(docs/billing/EMAIL_AND_BILLING_SETTINGS.md section 7). Optional: Mailpit to see the emails
(same document, section 6).

Mark each row Pass / Fail and note anything unexpected.

## 0. The originally reported problems

| # | Reported | Steps | Now shows | P/F |
|---|---|---|---|---|
| 0.1 | Trial org shows "Professional $50/month" as Current Plan | Register, choose Professional, **Start free trial**; open Org Admin > Subscription | **Current Plan: Core**, "$0 during your trial", Core features; separate **Scheduled Plan: Professional $50/month · USD** card | |
| 0.2 | MRR "$200" under Country = India (INR) | Super Admin > Revenue & Collections, filter Billing currency = INR | "No paying subscriptions billed in INR"; with All currencies the India org's MRR is labelled **USD** | |
| 0.3 | Paying orgs show $0 collected / 0 invoices | Revenue & Collections > Paying subscriptions | Each row shows **Billed by** (Card / Manual / Order form) and invoice counts; manual rows say "No Stripe subscription, so no automatic invoices" | |
| 0.4 | Trial orgs not listed | Revenue & Collections > Trials & pending payments | Every trial as a **$0** row: plan now → scheduled plan, scheduled price, currency, trial end, card | |
| 0.5 | "Revenue by country" hides rows | Revenue & Collections > By country | Every country shown, including zero rows (Orgs / Paying / Trial / MRR / Paid / Outstanding) | |
| 0.6 | Invoices column 0 everywhere | Subscriptions & Billing | Real counts; 0 with "billed manually" / "per contract" explained | |
| 0.7 | "Renews 22 Oct, 40 days ago" yet Paying | An ACTIVE org whose period ended (edit `current_period_end` in the local DB) | **Paying · renewal overdue**, "Renewal overdue since …" in red, counted in **Needs attention** and **Renewal overdue** cards | |
| 0.8 | Day counts off by one | A trial ending 4 calendar days from today (UTC) | "in 4 days" on the Super Admin registry, the Org Admin trial banner **and** the Org Admin Subscription page (all three match) | |
| 0.9 | Trial workspaces labelled Professional | Registry | New trials: **Core → Professional from <date>** | |
| 0.10 | Duplicate "rugvedh" rows identical | Two local orgs with the same name | Org code + country under each name, **Same name ×1** badge (tooltip: email, created date); search by code finds each | |
| 0.11 | "Email is not reaching inboxes", nothing logged | Open **Invoices & emails** after any billing action | Banner explains local mode and the Mailpit option; the Emails tab lists every attempt as **Suppressed (not sent)** | |
| 0.12 | Paid plan forced into a trial | Register, choose Professional, **Continue to Payment**, pay with test card 4242… | Charged now; Subscription shows **Professional, Active**; no trial anywhere | |

## 1. Org Admin: Plan Review (after registration)

| # | Step | Expected | P/F |
|---|---|---|---|
| 1.1 | Choose Core or Professional | Two buttons: **Continue to Payment** and **Start 30-day free trial — no card required**; the explainer says pay now = charged today, trial = Core features for 30 days | |
| 1.2 | Choose Business | Only **Continue to Payment** (no trial for Business) | |
| 1.3 | Continue to Payment | Stripe Checkout charges now; no "trial" wording, no `trial_end` | |
| 1.4 | Use test card 4000 0000 0000 0002 (declined) | Checkout shows the decline; nothing becomes active | |

## 2. Org Admin: Subscription page

| # | Step | Expected | P/F |
|---|---|---|---|
| 2.1 | Free trial, no card | Current Plan Core ($0 during your trial); Scheduled Plan card says "Add a card before <date> to start …" | |
| 2.2 | Trial org chooses Professional (card) | Scheduled Plan: "Your card is on file. Professional starts on <trial end>, when the first charge … is taken"; Current Plan still Core | |
| 2.3 | After the first real charge (Stripe test clock or `stripe trigger`) | Current Plan Professional; Scheduled Plan card gone | |
| 2.4 | Paid sign-up | Current Plan = chosen plan, price/month, "Renews <date>"; no Scheduled Plan card | |
| 2.5 | Change plan during a card trial | Toast: "The <plan> plan is now scheduled. It starts on …"; Current Plan unchanged | |

## 3. Super Admin: Subscriptions & Billing

| # | Step | Expected | P/F |
|---|---|---|---|
| 3.1 | Page loads | No console errors; segment cards All / Paying / Renewal overdue / In trial / Trial ended / Needs attention / No subscription | |
| 3.2 | Filters (status, plan, country, sign-up path, renewal) | Results narrow; the URL keeps the filters (reload keeps them) | |
| 3.3 | **Re-sync from Stripe** on an overdue card-paying org | Confirm dialog explains it never charges or changes Stripe; row updates; audit row records who ran it | |
| 3.4 | Export CSV | Includes code, email, sign-up path, plan now, scheduled plan, renewal overdue, paid invoices | |

## 4. Super Admin: Revenue & Collections

| # | Step | Expected | P/F |
|---|---|---|---|
| 4.1 | Cards | MRR · paying only, Trial pipeline, Collected, Outstanding - each with an ⓘ definition; definitions box at the bottom | |
| 4.2 | Two currencies present | One line per currency in every card; never one combined total | |
| 4.3 | Past-due org | Listed under **Needs action**, even before a dunning stage exists ("Payment failed") | |
| 4.4 | A payment that failed then succeeded | Invoice shows **Paid**, not Payment failed; Outstanding drops | |

## 5. Super Admin: Billing documents & emails drawer

| # | Step | Expected | P/F |
|---|---|---|---|
| 5.1 | Record an Enterprise order form | Documents tab: **ZP-OF-<year>-000001**, Zoiko, PDF downloads and opens | |
| 5.2 | Issue a credit note (Stripe test mode) | **ZP-CN-<year>-000001**, reason and the invoice it applies to on the PDF | |
| 5.3 | A card payment (webhook) | The invoice appears with source **Stripe**; Download opens Stripe's PDF | |
| 5.4 | Preview email on a document / a trial org | Modal shows the real email (subject, recipient, attachment name); the Emails tab gains **no** new row | |
| 5.5 | Resend a document | Result per recipient; a new row appears (Suppressed locally, Sent with Mailpit) | |
| 5.6 | Status chips (Queued / Sent / Failed / Suppressed / Duplicate skipped) and the email filter | Filter correctly; there is no "Delivered" (needs decision D7) | |
| 5.7 | Mailpit on (`LOCAL_MAIL_SANDBOX_ENABLED=true`, any `SMTP_HOST`) | Banner says emails go to the sandbox; resent emails show **Sent** and appear in Mailpit | |
| 5.8 | A no-card trial 7 days / 1 day before its end | One **Trial ending** email each (the job runs every 6 h; no repeats, no duplicate rows) | |

## 6. Order Forms page

| # | Step | Expected | P/F |
|---|---|---|---|
| 6.1 | Record a signed order form | Org becomes commercially active; its sign-up path shows **Order form** in the registry; BIL-006 logged | |

## 7. Before merging to `main`

| # | Check | P/F |
|---|---|---|
| 7.1 | GitHub PR `test` check (full backend suite) green | |
| 7.2 | `alembic heads` is a single head (`d304f3ca7228`), re-parented if `main` moved | |
| 7.3 | Backfill dry-run reviewed on production (owner runs `python -m scripts.billing_signup_backfill`; read-only) | |
| 7.4 | D7 (mail provider) noted as open; `delivered` not claimed anywhere | |
