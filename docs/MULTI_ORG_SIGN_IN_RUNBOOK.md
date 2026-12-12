# Multi-organization sign-in: design, safety rules and rollout

One email can belong to several organizations. Each organization keeps its own
`users` row for the person (role, active flag, `organization_id`), and every row
of one person points at one `login_identities` row.

## What does not change (tenant isolation)

- A token is still minted for exactly one user row and one organization.
- `core/dependencies._resolve_access_user` re-checks that row, its role and its
  organization on every request.
- Organization-scoped queries keep filtering on `user.organization_id`. None of
  them were changed.
- An organization admin only ever sees and edits the rows of their own
  organization. Deactivating a person in organization B leaves their access to
  organization A untouched.

## Rules

| # | Rule | Where it is enforced |
|---|------|----------------------|
| D1 | One identity per person, one user row per organization | `login_identities`, unique `(identity_id, organization_id)` and `(email, organization_id)` |
| D2 | Password and MFA belong to the person | `memberships.set_password_for_person`, `mfa.factor_user_id` |
| D3 | Public sign-up with an existing email is refused ("sign in, then Create another organization") | `service._refuse_existing_login` |
| D4 | Inviting an existing login adds the person and emails a notice. No link is sent and no new password is set | `service._add_existing_person`, template `organization_access_added.html` |
| D5 | At most `MULTI_ORG_MAX_ORGS_PER_EMAIL` organizations per email (default 200) | `memberships.new_membership` |
| D6 | Platform and temporary support accounts never share an email with organization accounts | `memberships._platform_conflict`, partial unique index `uq_users_email_platform` |
| D7 | One trial per email | `register_trial` refuses any existing login, letter case ignored |
| D8 | Switching organization switches the whole browser | `/auth/switch-organization` ends the old session; the frontend reloads the app |

Further safety rules:

- **No silent joining.**
  - The model listener refuses a second row for an existing email (any letter
    case) with an `IntegrityError`.
  - The only exception is a row that `memberships.new_membership` marks on
    purpose, after its own checks.
- **Choosing an organization at sign-in:**
  - A selection token is issued only after the first factor succeeds
    (password, Google, Microsoft or Apple).
  - It is bound to one identity, lives `ORG_SELECTION_TOKEN_MINUTES` (default 5),
    is single-use (its jti is revoked) and has its own token type. An access
    token is never accepted in its place, and it is never accepted as one.
  - The chosen organization must have an active row of that identity in an
    active organization. Otherwise the response is 403 and the attempt is audited.
- **Switching organization:**
  - It needs a live session of the same identity.
  - The current access token and its refresh family are revoked.
  - The person's verified second factor (`mfa_at`) carries over, because the
    factor is the person's.
- **Invite links:**
  - An invite link never sets a password for a person who is already set up in
    any organization.
  - Reset links set the person's password, because the link was emailed to the
    person.
- **Authenticator kept when an organization goes.**
  - The person's MFA authenticator and recovery codes are stored on one of their
    account rows.
  - Before that row is deleted (user delete or organization delete), they move
    to another account row of the same person (`models.hand_over_person_factor`).
  - A person with only one account loses the factor with it, as before.
- **Create another organization asks for the country's registration IDs.** It
  uses the same fields and format rules as public sign-up (for example the
  Germany Steuernummer).
- **Legacy unlinked rows.** Rows left unlinked by the M1 backfill (case-variant
  duplicate emails) keep working alone. They can never join another organization.
- **Audit.** Events are written to `auth_audit_events`:
  - `ORG_SELECTION_ISSUED`, `ORG_SELECTED`, `ORG_SELECTION_REFUSED`
  - `ORG_SWITCHED`, `ORG_SWITCH_REFUSED`
  - `MEMBERSHIP_ADDED`, `ORGANIZATION_CREATED_BY_MEMBER`

## API (all under `/api/auth`)

| Method | Path | Who | Purpose |
|--------|------|-----|---------|
| POST | `/login` | public | Returns either the usual result, or `organization_selection_required` with a `selection_token` and an `organizations` list |
| POST | `/organization-choices` | selection token | Lists the organizations without using the token (after a provider redirect) |
| POST | `/select-organization` | selection token | Uses the token once and returns an MFA step or a session for that organization |
| GET | `/organizations` | signed in | Lists the caller's organizations, plus `multi_org_enabled` and `can_create_organization` |
| POST | `/switch-organization` | signed in | Returns a session in another organization of the same person and ends the old session |
| POST | `/organizations` | signed in | Creates another organization with the caller as its Organization Admin |

The Google, Microsoft and Apple callbacks redirect to `/login#selection_token=…`
when the person must choose. The token is placed in the URL fragment only.

## Database

Two migrations are involved:

- `9d4b6e2f7a1c` (M1) adds `login_identities` and `users.identity_id`, and
  backfills one identity per unique email.
- `e5b8c2a7d9f4` (M2) replaces the unique index on `users.email` with:
  - `uq_users_email_organization`
  - `uq_users_email_platform`
  - `uq_users_identity_organization`

  `ix_users_email` becomes a plain look-up index. No data changes.

  Downgrade restores the unique email index. It fails if an email already has
  rows in two organizations, so remove those memberships first.

## Rollout

1. Deploy with `MULTI_ORG_ENABLED=false` (the default). Behaviour is unchanged.
   The two migrations run during the normal deploy.
2. Optional read-only check on production (needs owner OK): count the users the
   backfill left unlinked (`identity_id IS NULL`). Each one is a case-variant
   duplicate email to tidy up by hand.
3. Turn the setting on in a test environment and walk through:
   - sign in and choose an organization;
   - switch organization from the top bar;
   - invite an existing login;
   - create another organization;
   - Google sign-in with two organizations;
   - an MFA-enforced organization admin.
4. Set `MULTI_ORG_ENABLED=true` in production, then watch `auth_audit_events`
   for `ORG_SELECTION_REFUSED` and `ORG_SWITCH_REFUSED`.
5. To roll back, set `MULTI_ORG_ENABLED=false`. People with several
   organizations then sign in to their first matching row only. The other rows
   stay in place but cannot be opened until the setting is on again.

## Tests

- `backend/tests/privacy/test_multi_org_isolation.py` (31 tests, synthetic data,
  real HTTP auth chain).
- `backend/tests/test_login_identities_m1.py`.
- `frontend/scripts/multi-org-ui-validation.mjs`.
