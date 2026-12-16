# Billing email delivery tracking: setup

Billing emails are sent over plain SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`,
`SMTP_USE_TLS`). SMTP itself only says whether the server accepted the message. **Delivered / Bounced / Spam complaint
need your email provider to call our webhook.** Until you do the steps below, rows stay at Sent (or Failed when the server
refused them) and nothing claims "Delivered".

## What the code expects

- Endpoint: `POST https://<your-api-host>/api/billing/webhooks/email` (public route, protected by a signature).
- Signature header: `X-Zoiko-Email-Signature: sha256=<hex>`, where `<hex>` = HMAC-SHA256 of the **raw request body** keyed with the
  shared secret. Unsigned or wrongly signed requests get 401 and are not read.
- Body (JSON), one event or `{"events": [...]}`:

```json
{"event_id": "unique-per-event", "message_id": "<the Message-ID we sent>", "event": "delivered", "reason": "optional short text"}
```

  `event` is one of `delivered`, `soft_bounce`, `hard_bounce`, `complaint`, `failed`. `event_id` must be unique per event
  (a repeat is ignored). `message_id` is the `Message-ID` header of the email; we generate it and store it on the email log row.
  Angle brackets are optional.

## The one thing I could not determine

The repo does not say which provider sits behind `SMTP_HOST` (the deliverability doc only lists SES, SendGrid and Postmark as
examples). Providers send their own event format, not the one above, so one of these is needed:

1. **A small relay/adapter** (Lambda, Cloud Function, or a worker) that receives the provider's event, maps it to the body above,
   signs it with the shared secret and POSTs it to our endpoint, or
2. **A provider-specific adapter inside the backend**, which I can add once you tell me the provider.

Also check how your provider reports the message: it must echo our `Message-ID` header. SendGrid (`smtp-id`), Mailgun and Postmark
do. **Amazon SES replaces the Message-ID with its own id**, so for SES the adapter must match on the SES id (tell me and I will store
the SMTP reply id as well).

## Steps for you

1. Generate a long random secret (for example `openssl rand -hex 32`).
2. Production env: set `EMAIL_WEBHOOK_SECRET` to it (next to `STRIPE_WEBHOOK_SECRET`), then restart the backend. With the variable
   empty the endpoint rejects every request.
3. In the provider dashboard (or in the relay), point the delivery-event webhook at
   `https://<your-api-host>/api/billing/webhooks/email` and sign with the same secret as above.
4. Subscribe to: delivered, bounce (hard and soft), spam complaint, dropped/failed.
5. Send a test billing email (Super Admin > Subscriptions & Billing > a document > Resend) to an address you own and watch its
   Emails-tab status change from Sent to Delivered.
6. To test a bounce safely, send to the provider's bounce simulator address (for SES: `bounce@simulator.amazonses.com`). The
   address will appear as "Billing email bouncing" on that organization and future billing emails to it show as Suppressed.

## Behaviour to know

- Status only moves forward: Sent < Delivered < Bounced (soft) < Bounced (hard) < Spam complaint. A later Delivered never undoes a bounce.
- A hard bounce or complaint puts the address on the suppression list. Billing emails to it are logged as Suppressed and not sent.
  Super Admin can clear it (reason required, audited as `EMAIL_SUPPRESSION_CLEARED`).
- A dunning notice whose copies all bounced or were suppressed does not count as notice given: the stage does not advance and
  `DUNNING_ADVANCE_BLOCKED_NOTICE_UNDELIVERED` is recorded. Dunning notices remain OFF by default.
- No tracking pixels and no link rewriting: opens and clicks are not collected.
- Privacy: the suppression list and the delivery reason hold personal data (an email address and a short provider message). Flagged for review.
