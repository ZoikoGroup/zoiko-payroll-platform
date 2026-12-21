# Email and billing settings

Written for: engineers and operators running Zoiko Payroll (production, staging, a laptop).

How billing emails are sent, logged and suppressed, which settings control it, and how to
see every email locally without it reaching a real inbox.

All settings live in `backend/app/config.py` and are read from the environment
(`backend/.env` locally, the deployment's environment elsewhere). Never commit real values.

## 1. Delivery mode

`backend/app/core/outbound.py` decides, per process, whether an email may leave the server:

| Mode | When | What happens to an email |
|---|---|---|
| `production` | `ENVIRONMENT` / `APP_ENV` set to anything other than the names below | Sent through the configured SMTP server |
| `local` | `ENVIRONMENT` / `APP_ENV` = `development`, `dev` or `local`; or neither set and `DEBUG=true` | **Not sent.** Logged as *Suppressed*. With `LOCAL_MAIL_SANDBOX_ENABLED=true` it goes to the local mail sandbox instead (see section 4) |
| `test` | Running under pytest, or `ENVIRONMENT` / `APP_ENV` = `test` / `testing` / `ci` | Not sent (same as local) |

`ENVIRONMENT` / `APP_ENV` are read from the process environment, not from `config.py`.
If no SMTP host is configured, nothing is sent in any mode (the email is logged as
*Suppressed*).

The current mode, and every configuration problem, is shown by
`GET /api/super-admin/platform/email-health` (Super Admin) and in the banner of the
Super Admin **Billing documents & emails** drawer. The endpoint never returns a password,
key or secret value.

## 2. Settings

### Email

| Setting | Default | Notes |
|---|---|---|
| `SMTP_HOST` | `""` | Empty = no email leaves the server. Can be overridden by the Super Admin `smtp_*` platform settings |
| `SMTP_PORT` | `587` | |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | `""` | Secrets - environment only |
| `SMTP_FROM_EMAIL` | `no-reply@payroll.zoiko.example` | The default `.example` domain is flagged as a problem: set a real sending domain in production |
| `SMTP_USE_TLS` | `true` | |
| `LOCAL_MAIL_SANDBOX_ENABLED` | `false` | Local / test mode only: deliver to the sandbox below instead of suppressing |
| `LOCAL_MAIL_SANDBOX_HOST` / `_PORT` | `127.0.0.1` / `1025` | Mailpit / MailHog SMTP port |
| `STAGING_MODE` + `STAGING_SANDBOX_EMAIL` | `false` / `""` | Staging: every email is redirected to one sandbox address |
| `EMAIL_LOGO_URL` | `""` | Optional hosted logo; the bundled logo is embedded otherwise |
| `FRONTEND_URL` | `http://localhost:5173` | Links inside emails |

### Billing

| Setting | Default | Notes |
|---|---|---|
| `STRIPE_SECRET_KEY` | `""` | Secret. Checkout, re-sync, refunds and credit notes need it |
| `STRIPE_WEBHOOK_SECRET` | `""` | Secret. Without it Stripe webhooks are rejected - no invoices, no payment emails |
| `STRIPE_CHECKOUT_SUCCESS_URL` / `_CANCEL_URL` | `""` | Frontend routes Stripe Checkout returns to |
| `STRIPE_AUTOMATIC_TAX_ENABLED` | `true` | Stripe Tax on Zoiko's own invoices (never payroll tax) |
| `BILLING_ENFORCEMENT_MODE` | `warn` | `off` / `warn` (log "would have blocked") / `enforce` for plan feature gates. The country limit is always enforced |
| `TRIAL_GRACE_PERIOD_DAYS` | `7` | Read-only window after a no-card trial ends, before it closes |
| `TRIAL_SWEEP_ENABLED` / `_INTERVAL_HOURS` | `true` / `24` | Expires no-card trials. Trials with a card are ended by Stripe, never by this sweep |
| `TRIAL_REMINDER_ENABLED` / `_DAYS` / `_INTERVAL_HOURS` | `true` / `7,1` / `6` | BIL-005 "trial ends soon" for no-card trials, N calendar days (UTC) before the end. Off when `TRIAL_SWEEP_ENABLED` is off. Each reminder is sent once however often the job runs |
| `DUNNING_WARN_AFTER_DAYS` / `_RESTRICT_AFTER_DAYS` / `_SUSPEND_AFTER_DAYS` | `1` / `7` / `21` | Default cadence; the Super Admin sets the real one on the Dunning policy screen |
| `DUNNING_SWEEP_ENABLED` / `_INTERVAL_HOURS` | `true` / `24` | |

## 3. Billing emails

| ID | Event | Sent when | Attachment |
|---|---|---|---|
| COM-001 / COM-003 | `commercial.organization_created` / `commercial.evaluation_created` | Self-service sign-up / trial sign-up | - |
| BIL-001 | `billing.payment_succeeded` | Stripe `invoice.paid` with money collected | - |
| BIL-002 | `billing.invoice_issued` | Same | Stripe's invoice PDF when it downloads |
| BIL-003 | `billing.payment_failed` | Stripe `invoice.payment_failed` (each attempt) | - |
| BIL-004 | `billing.renewal_upcoming` | Stripe `invoice.upcoming` (enable "Upcoming renewal events" in Stripe) | - |
| BIL-005 | `billing.trial_ending` | No-card trial: the reminder job, 7 and 1 days before the end. Card trial: Stripe `customer.subscription.trial_will_end` | - |
| BIL-006 | `billing.order_form_issued` | A Super Admin records an Enterprise order form | ZP-OF PDF |
| BIL-007 | `billing.credit_note_issued` | A Super Admin issues a credit note | ZP-CN PDF |
| BIL-008 | `billing.contract_invoice_issued` | A Super Admin issues an invoice for an Enterprise contract (Order Forms) | ZP-INV PDF |
| BIL-009 | `billing.contract_expiring` | Reminder job: an Enterprise contract ends in 60 / 30 / 7 days (customer billing contacts + Super Admins; the Super Admin copies are not logged against the customer) | - |

Recipients: the organization's active Org Admins; else its registered email; else the
email Stripe has for the customer.

## 4. Documents

Decision D4: for card payments Stripe's invoice (its number and PDF) is the legal document.
The document center lists it with source **Stripe**; Download opens Stripe's copy.

Documents Zoiko issues itself get a Zoiko number and a stored PDF (`billing_documents`):
`ZP-INV-<year>-<n>` (manually billed invoice), `ZP-RCT` (receipt), `ZP-CN` (credit note),
`ZP-OF` (order form). Numbers are sequential per kind and calendar year, allocated under a
row lock, and never reused; a voided document keeps its number.

## 5. The email log and what each status means

Every send attempt writes a `communication_events` row **before** anything is sent. The log
(Super Admin drawer, Org Admin Subscription & Billing) shows:

| Status | Meaning |
|---|---|
| **Queued** | Accepted, being sent (in-process background task) |
| **Sent** | The SMTP server accepted it |
| **Failed** | The SMTP server refused it, or every retry failed; the reason is in the row |
| **Suppressed (not sent)** | Local / test mode, or no SMTP host configured: logged only, never sent |
| **Duplicate skipped** | The same email (same idempotency key) was already logged; not sent again |

There is no **Delivered** status yet: "accepted by our SMTP server" is not "delivered to the
inbox". Delivery needs the production mail provider's delivery / bounce webhooks (open
decision D7). When that provider is chosen, its webhook sets the status on the row and the
mapping in `billing/notifications.py` (`DELIVERY_STATUS`) gains `delivered`.

Preview (Super Admin) renders an email exactly as it would be sent - same template, same
data - without sending it and without writing a log row.

## 6. Seeing every email locally (Mailpit)

1. Start Mailpit: `docker run -p 1025:1025 -p 8025:8025 axllent/mailpit`
2. In the local environment set `LOCAL_MAIL_SANDBOX_ENABLED=true` (host `127.0.0.1`, port `1025`
   are the defaults) and give `SMTP_HOST` any value.
3. Restart the backend. Emails now show as **Sent** in the log and appear at
   <http://localhost:8025>. Nothing reaches a real inbox.

## 7. Stripe webhooks locally

Billing emails and invoices are driven by Stripe webhooks, which cannot reach `localhost`
on their own:

```
stripe listen --forward-to localhost:8000/api/billing/webhooks/stripe
```

Put the signing secret it prints into `STRIPE_WEBHOOK_SECRET` (test mode keys only) and
restart the backend. A Stripe account shared by several environments is fine: each
checkout is tagged with its environment and organization code, and another environment's
events are acknowledged and ignored.

## 8. Never

- Never point a local backend at the production database (`scripts/run_dev_prod_db.ps1`)
  to test billing: its startup jobs write real production rows, and code with an
  unapplied migration fails there.
- Never put live Stripe keys or SMTP credentials in a local `.env`.
