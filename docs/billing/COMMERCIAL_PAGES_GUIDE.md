# Zoiko Commercial: how to use the four pages

Written for: Super Admins and the Zoiko operations / finance team who run customer billing day to day.

Super Admin › **Zoiko Commercial** is where Zoiko runs **its own business**: what it sells, who is
paying, and what money comes in. It never shows customers' payroll money. That is
Payroll Operations › Funding & Payments, and the two are never mixed.

| Page | Use it to | Typical use |
|---|---|---|
| [Plans & Entitlements](#1-plans--entitlements) | Define what can be sold: plans, prices, limits, one-off exceptions | Rarely (pricing changes, exceptions) |
| [Subscriptions & Billing](#2-subscriptions--billing) | See every organization's billing state and fix problems | Daily |
| [Revenue & Collections](#3-revenue--collections) | See the money: MRR, collected, outstanding, trials | Weekly / month end |
| [Order Forms](#4-order-forms) | Run Enterprise customers who pay by signed contract | When a contract is signed, changed, invoiced or ends |

How they connect:

```
Plans & Entitlements  - what can be sold
        |
        v
Card checkout / free trial ----+
Order Forms (Enterprise) ------+-->  Subscriptions & Billing  - who has what, and in what state
                               |              |
                               |              v
                               +--------->  Revenue & Collections  - how much money
```

---

## Words used on these pages

| Term | Meaning |
|---|---|
| **Plan** | Core, Professional, Business, Enterprise. Each plan has **versions**; customers stay on the version they bought. |
| **Entitlement** | Something a plan allows: a feature (Assist, API access, multiple currencies…) or a limit (countries, entities, worker-months). |
| **Effective plan / Scheduled plan** | The plan the organization has **now**, and the plan it **moves to** (a trial runs on Core; its chosen plan starts at the first charge). |
| **Sign-up path** | How the organization started: **Trial**, **Paid immediately** (card at sign-up), or **Order form** (Enterprise contract). |
| **Billing route** | How it is billed: **Card** (Stripe), **Manual**, or **Order form**. |
| **MRR** | Monthly recurring revenue from **paying** organizations only, **per currency**. |
| **Dunning** | What happens after a card payment fails: retry, then restrict expansion, restrict new payroll runs, read-only. |
| **ZP-INV / ZP-RCT / ZP-CN / ZP-OF** | Zoiko-numbered documents: invoice, receipt, credit note, order form. Numbers are never reused. For card payments, Stripe's invoice is the legal document. |

Amounts are **never added across currencies**. Every total is shown once per currency.

---

## 1. Plans & Entitlements

**Purpose:** the catalogue: which plans exist, what they cost, and what each one allows.
Exceptions for a single organization are also made here.

> Changing a plan changes what customers can do. Make catalogue changes only when pricing or
> packaging has been agreed. Ask engineering if you are unsure.

### What you see
- **Published Plans**: one column per published plan version, with code, version and monthly price.
  Each row is an entitlement:
  - ✓ means included, no limit.
  - A number is the limit.
  - "—" means not included.
- **Create Plan**, **Create Plan Version (DRAFT)**, **Approve / Publish a Plan Version**,
  **Add Entitlement Flag to a Plan Version**: the steps for changing the catalogue.
- **Entitlement Overrides (per organization)**: exceptions for one organization.

### How to: change a plan (new price or new limits)
Plans are versioned, so existing customers are never changed by accident.
1. **Create Plan Version (DRAFT)** for the plan (enter its Plan ID). The new version is a draft:
   nobody can buy it yet.
2. **Add Entitlement Flag** to the draft for each feature or limit. Use the feature keys:
   `max_jurisdictions`, `max_entities`, `max_billable_worker_months`, `multi_entity`,
   `multi_currency`, `api_access`, `assist`. Leave *Limit Value* empty for "included, no limit";
   enter a number for a cap; enter `0` for "off".
3. **Approve** it (DRAFT → APPROVED), then **Publish** it (APPROVED → PUBLISHED). Only published
   versions are offered to new customers.
4. Check the **Published Plans** table shows what you expect.

### How to: give one organization an exception
Examples: an extra country for a quarter, Assist during a pilot.
1. Under **Entitlement Overrides**, enter the **Organization ID** and click **Load Overrides** to
   see what it already has.
2. Enter the feature key, the limit (empty = no limit, `0` = off), a **reason** and an **expiry
   date**, then create it.
3. The organization gets an email. The override ends automatically on its expiry date.
4. If the new limit is **below what the organization already uses** (for example fewer countries
   than it has), you are asked to confirm an **override** with a reason. This is recorded in the audit
   log.

**Tip:** find an organization's ID on Subscriptions & Billing (CSV export) or on the Organizations
page.

---

## 2. Subscriptions & Billing

**Purpose:** the register of every organization and its billing state. It is the first place to
look when someone asks "is this customer OK?".

### What you see
- **Segment cards**: All organizations · Paying · Renewal overdue · In trial · Trial ended ·
  Needs attention · No subscription. Click a card to show only those organizations.
- **Filters**: Status, Plan, Country, and **More filters** (Workspace, Classification, Charging,
  Dunning, Currency, Country limit, Renewal, Sign-up path). Filters are kept in the page address,
  so you can bookmark or share a filtered view.
- **Search**: by name, code, email or plan. Organizations with the same name show their code and
  country, and a "Same name" badge.
- **The table**: organization, status, plan now → scheduled plan, the key date (trial ends, renews,
  renewal overdue since…), countries used / limit, invoices, dunning.
- **Export CSV**: the filtered list, with sign-up path, plans, renewal overdue and paid invoices.

### What the statuses mean
| Status | Meaning | What to do |
|---|---|---|
| **Paying** | Active paid subscription | Nothing |
| **Paying · renewal overdue** | Active, but the period ended and no renewal was recorded | **Re-sync** if card-paid; check Order Forms if Enterprise |
| **Payment pending** | Paid sign-up whose first payment has not gone through; Core access meanwhile | Wait, or contact the customer |
| **In trial** | Free trial on Core; the chosen plan starts at the first charge | Nothing (reminders go out automatically 7 and 1 days before the end) |
| **Trial ended · grace** | Trial over; read-only until the grace period ends | Contact the customer about converting |
| **Trial closed** | Trial and grace both ended | Convert, or leave closed |
| **Past due** | A card payment failed; dunning is running | See Revenue & Collections › Needs action |
| **Suspended / Cancelled** | No paid access | Only if the customer returns |
| **No subscription** | Never subscribed (often created before billing existed) | Decide with sales |

### Row actions
- **Re-sync**: reads the organization's subscription from Stripe and updates this page. It **never
  charges** anyone and never changes Stripe. Use it when the page looks out of date (for example
  "renewal overdue" for a customer you know paid). Who ran it is recorded.
- **Invoices & emails**: opens the billing documents and email log for that organization:
  - **Documents** tab: every invoice, receipt, credit note, order form and signed contract.
    Download the PDF, **Preview** the email (nothing is sent), **Resend** it.
  - **Emails** tab: every billing email with its status:

    | Status | Meaning |
    |---|---|
    | Queued | Waiting to be sent |
    | Sent | Our mail server accepted it |
    | Failed | It could not be sent |
    | Suppressed (not sent) | Mail delivery is turned off on this server |
    | Duplicate skipped | The same email had already gone out |

    There is no "Delivered" yet; that needs a mail provider decision (D7).

### Daily routine
1. Click **Needs attention**: past due, renewal overdue, over the country limit, trial ended.
2. Work through it: Re-sync card customers, contact the rest.
3. Glance at **In trial** for trials ending this week.

---

## 3. Revenue & Collections

**Purpose:** the money view: what Zoiko earns, what it has collected, what is owed, and what
trials could turn into.

### Choosing the period
Use **This month / Last month / This quarter / Custom** at the top, plus the filters (country,
plan, currency, invoice status). **Export CSV** downloads everything on screen.

### The four cards
Hover over the ⓘ on each card for its definition. A definitions box at the bottom repeats them.

| Card | What it counts |
|---|---|
| **MRR · paying only** | Each paying organization's monthly price, **one line per currency**. Enterprise contracts count at their fee per month (annual ÷ 12, quarterly ÷ 3, a one-time fee spread over the term). Trials and pending payments are **not** included. |
| **Trial pipeline** | What trials would bring in if they convert: the monthly price of their scheduled plan. **Not revenue.** |
| **Collected** | Invoices issued in the period and **paid**. |
| **Outstanding** | Invoices issued in the period and **not paid**: open, past due, failed. Contract invoices stay here until marked paid on Order Forms. |

### The sections
- **Needs action**: past-due organizations, even before dunning has started. **Send reminder**
  emails the open invoice to the billing contact. A note shows when a payroll run in progress
  is pausing dunning.
- **Paying subscriptions**: each paying organization, how it is billed (**Card / Manual / Order
  form**), its monthly amount and invoices. "$0 collected" is explained, for example "No Stripe
  subscription, so no automatic invoices".
- **Trials & pending payments**: every trial as a **$0** row: plan now → scheduled plan, price,
  currency, trial end, card on file or not.
- **Invoices**: every invoice issued in the period, with its status.
- **Paying subscriptions by plan**: share and MRR per plan.
- **By country**: every country with organizations, **including zero rows**: organizations,
  paying, in trial, MRR, paid, outstanding, in that country's billing currency.

### Month-end routine
1. Set the period to **Last month** and click **Export CSV** for finance.
2. Check **Outstanding** and the **Needs action** list. Send reminders.
3. For Enterprise customers, make sure every contract invoice that was paid is **marked paid** on
   Order Forms, or it stays outstanding here.

---

## 4. Order Forms

**Purpose:** Enterprise customers who sign a contract instead of paying by card. This is the only
way an organization becomes commercially active by a person's decision. Everything about the
contract (terms, invoices, signed PDF, history) is managed here.

### What you see
- **Cards**:
  - **Active contracts**
  - **Ending within 60 days**: it turns red when a contract's term has **ended but it is still
    active**
  - **Contract value per year**, per currency
  - **Outstanding contract invoices**

  Click a card to filter.
- **Status chips**:

  | Chip | Includes |
  |---|---|
  | All | Every contract |
  | Active | Includes contracts ending soon |
  | Ending soon | Ends within 60 days |
  | Term ended | End date passed and not renewed or ended |
  | Starts later | Start date in the future |
  | Ended | Ended by a Super Admin |

  The search box finds an organization, code or contract reference.
- **The list**: organization, contract reference (and whether the signed PDF is on file), status
  ("Ends in 23 days"), term, price, invoices and any amount due. **Click a row** to open the contract.

### How to: record a new contract
1. Click **Record order form**.
2. **Organization**: search and pick it. Organizations that already pay by card, or already have
   an order form, are greyed out with the reason. The country count shown is what the organization
   already uses.
3. **Contract**: the reference from the signed document, the **term start**, and the **term end**.
   Use the **1 / 2 / 3 years** shortcuts, or tick **Open-ended**.
4. **What the contract includes**:
   - **Countries**, **Companies / entities**, **Billable worker-months**: *Up to N*,
     *Unlimited*, or *Not included*.
   - Feature switches: Multiple entities, Multiple currencies, API access, Zoiko Assist. They
     **start switched on**; switch off only what the contract excludes.

   **Anything switched off is not available to the customer.**
5. **Price**: the amount, currency and **per year / per quarter / per month / one-time**. The page
   shows the monthly and yearly equivalent. Without a price, the contract is not counted in MRR and
   the PDF says "Per signed order form".
6. **Signed contract (optional)**: attach the customer-signed PDF, or add it later.
7. Click **Review**, check the summary and any warnings, then **Confirm and record**.

What happens next:
- The organization becomes **commercially active** on these terms. Card checkout is no longer
  offered to it.
- An order form document (**ZP-OF**) is issued and emailed to its billing contacts.
- It appears on Subscriptions & Billing as **Paying**, billing route **Order form**.

If the contract allows **fewer countries than the organization already uses**, you are asked to
confirm an override with a reason, because some countries would be paused.

### The contract panel (click a row)
- **Overview**: term and days left, price and monthly equivalent, outstanding invoices, signed
  PDF, who recorded it, and what is included (green = on, struck out = off).
- **Invoices**: contract invoices with download and **Mark paid**.
- **Documents**: order form PDFs (one per version), signed contracts, invoices.
- **History**: every change with the reason, who made it and **before → after**.

### How to: change a contract mid-term (Amend)
Use this when an addendum adds countries, changes the price, or corrects the reference.
1. Open the contract › **Amend**.
2. Change what the addendum changes, and enter a **reason** (for example "Addendum 2: two more
   countries").
3. **Save amendment**. A new ZP-OF document is issued and the change is in **History**.

### How to: renew
1. Open the contract › **Renew**. The new term is pre-filled: it starts the day after the current
   one ends and runs for one year.
2. Adjust the dates or terms if they changed at renewal, check the reason, and click **Renew contract**.
3. Renewing also **re-activates an ended contract**.

### How to: invoice the customer
1. Open the contract › **Issue invoice**. The period and amount are pre-filled from the contract
   and the previous invoice.
2. Check them, add a note if needed (for example "Payment due within 30 days"), and click
   **Issue & email invoice**.
3. A **ZP-INV** invoice is created, emailed to the organization, and counted as **Outstanding**
   on Revenue & Collections.
4. When the money arrives, open the **Invoices** tab › **Mark paid**, with the payment date and a
   reference such as the bank transfer ID. It then counts as **Collected**.

Card invoices cannot be marked paid here; Stripe settles them.

### How to: end a contract
1. Open the contract › **End contract**.
2. Enter the reason, tick the confirmation, and click **End contract**.
3. The organization **loses paid access today**. Its subscription is cancelled and it counts as
   churn. Nothing is deleted. **Renew** later to bring it back.

To end on a **future** date, **Amend** the term end instead.

### Reminders and alerts (automatic)
- **60, 30 and 7 days before a term ends**: an email to the customer's billing contacts ("contact
  your account manager about renewing") and to Super Admins ("renew or end it").
- **Command Center › Alerts & Incidents**:
  - **Medium** when a contract ends within 30 days.
  - **High** when the term has ended but the contract is still active.
- **Nothing changes automatically when a term ends.** Someone must Renew or End the contract.

### Good practice
- Record the contract **the day it is signed**, with the signed PDF attached.
- Always write a clear **reason** on amendments. It is the audit trail.
- Issue contract invoices on the schedule in the contract. Mark them paid as soon as payment
  arrives, so Revenue & Collections is right.
- Each week, check the **Ending within 60 days** card and start renewal conversations early.

---

## Quick answers

| Question | Where |
|---|---|
| Is customer X paying? | Subscriptions & Billing › search X |
| Why does X show "renewal overdue"? | Subscriptions & Billing › **Re-sync** (card) or Order Forms (Enterprise) |
| Did X get our invoice email? | Subscriptions & Billing › **Invoices & emails** › Emails tab |
| Send the invoice again | Invoices & emails › Documents › **Resend** |
| What is our MRR? | Revenue & Collections › MRR card (one line per currency) |
| Who owes us money? | Revenue & Collections › Outstanding card and Needs action |
| Which trials end soon? | Subscriptions & Billing › In trial (sorted by date) |
| Give X one more country | Plans & Entitlements › Entitlement Overrides (or Amend, for an Enterprise contract) |
| Enterprise customer signed | Order Forms › **Record order form** |
| Enterprise customer paid | Order Forms › contract › Invoices › **Mark paid** |
| Contracts ending soon | Order Forms › **Ending within 60 days** |

## Things these pages do not do (yet)
- Show whether an email was **delivered** or bounced (needs a mail provider decision, D7).
- Issue contract invoices **automatically on a schedule**, or match bank payments: both are
  manual today.
- Edit Plans & Entitlements through a friendly form: that page still uses IDs and JSON.

Related documents: [EMAIL_AND_BILLING_SETTINGS.md](EMAIL_AND_BILLING_SETTINGS.md) (emails and
settings), [QA_CHECKLIST.md](QA_CHECKLIST.md), [ROLLBACK_PLAN.md](ROLLBACK_PLAN.md).
