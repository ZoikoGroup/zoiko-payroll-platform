# Plan changes and the "Card" column (2026-12-21)

## Rules (enforced by the API, not only by hidden buttons)
| Situation | What happens | The plan changes when |
|---|---|---|
| Trial / no-card org picks a plan | Stripe Checkout (card required). The page shows "Scheduled: <plan> – starts after payment" | the first payment succeeds (`invoice.paid` with money collected / `checkout.session.completed`) |
| Paying card org upgrades (dearer plan) | Stripe subscription update, invoiced now (`payment_behavior=pending_if_incomplete`) | Stripe confirms the payment. Until then: old plan, "Payment needed to complete upgrade" + Pay / Update card |
| Paying org downgrades (or same price) | Stripe subscription schedule; nothing changes now. "Changes to Core on 15 Jan 2027" + Cancel scheduled change | the renewal at the end of the period |
| No card on file | Nothing changes; a Stripe billing-portal link to add a card | – |
| Contract (order form) org | Refused (409 `PLAN_SET_BY_CONTRACT`): "Your plan is set by your contract - contact us." | never, by the Org Admin |
| Overdue (past due) | Refused (409 `PAYMENT_OVERDUE`) until the open invoice is paid | – |

Every refusal and every change writes a `billing_commercial_audit_events` row: `PLAN_CHANGE_REFUSED`, `UPGRADE_PENDING_PAYMENT`,
`SELF_SERVICE_PLAN_CHANGED` (already paid), `PLAN_UPGRADED` (webhook, with `payment_reference` = Stripe invoice), `DOWNGRADE_SCHEDULED`,
`SCHEDULED_CHANGE_CANCELLED`. Every Stripe call carries an idempotency key.

## Stripe dashboard: events the webhook endpoint must receive
Existing: `checkout.session.completed`, `checkout.session.async_payment_succeeded/failed`, `customer.subscription.updated/deleted/trial_will_end`,
`invoice.paid`, `invoice.payment_succeeded`, `invoice.payment_failed`, `invoice.upcoming`, `charge.refunded`, `refund.created`, `charge.dispute.*`.
**New (card column):** `payment_method.attached`, `payment_method.detached`, `payment_method.updated`, `customer.updated`, `setup_intent.succeeded`.
Without them the Card column still fills at checkout / subscription events, but a card changed in the Stripe portal is not noticed until the next such event.

## Card column
`billing/card_status.py` keeps brand, last 4 digits and expiry only (two `platform_settings` rows per org, no migration).
Contract org: "Contract (no card needed)". Known card: "Visa •••• 4242 · exp 08/28". No card: "No card" (grey for a trial or free plan, red for a paying org).
Expired card: red for a paying org. A Stripe subscription whose card has not been read yet: "Card on file".
A trial sign-up does not ask for a card (`POST /billing/start-trial` is no-Stripe), so "No card" is expected for trials.
