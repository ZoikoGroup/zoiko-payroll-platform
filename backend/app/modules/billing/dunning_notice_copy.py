"""All customer-facing dunning notice wording lives in this one file.

DRAFT - pending finance approval.
Nothing here has been approved by Finance or Legal. Every email built from
this file carries a visible "DRAFT" line until DRAFT is set to False, which
should only happen after sign-off. Edit wording here, nowhere else.

`{org}` style placeholders are filled by the caller; keep them intact.
"""

DRAFT = True
DRAFT_MARKER = "DRAFT - pending finance approval"

REMINDER = {
    "subject": "Payment reminder",
    "heading": "Payment reminder",
    "intro": "A payment is still outstanding for",
    "consequence": "Please pay or update your payment method to avoid restrictions.",
}

PRE_DUE_REMINDER = {
    "subject": "Payment due soon",
    "heading": "Payment due soon",
    "intro": "A payment is due soon for",
    "consequence": "Invoice {number} is due on {date}. Please pay it on or before that day to avoid restrictions.",
}

WARNING = {
    "subject": "Action needed: payment overdue",
    "heading": "Your payment is overdue",
    "intro": "Payment is still outstanding for",
    "consequence": "If it is not paid by {date}, {loss}.",
}

RESTRICTED = {
    "subject": "Restriction applied",
    "heading": "A restriction has been applied",
    "intro": "A payment is still outstanding for",
    "consequence": "As of today, {loss}.",
}

# What the customer loses at each stage (inserted into WARNING / RESTRICTED).
LOSS_BY_STAGE = {
    "RESTRICT_EXPANSION": "adding new legal entities or jurisdictions is paused",
    "RESTRICT_NEW_RUN": "creating new payroll runs is paused (runs that are already approved can still be completed)",
    "READ_ONLY": "your workspace becomes read-only",
}

# Shown as a footer on every dunning email while DRAFT is True.
EMAIL_FOOTER_DRAFT = (
    "DRAFT - pending finance approval. This wording has not been approved for customers."
)
