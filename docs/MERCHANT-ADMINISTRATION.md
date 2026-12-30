# Merchant and tenant staff administration
Central approval and assignment are governed by [Identity and access](IDENTITY-ACCESS.md), not public self-enrollment. A tenant owner may manage only scoped staff; central platform access does not bypass tenant authorization. Historical development status and proposed invitation delivery are not live work. Preserve transaction-level RLS, CSRF, role changes, audit and no self-approval. See [#3](https://github.com/yiwssx/rcat-pos-system/issues/3) and [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) for approved scope and deferred work.



## Tenant Owner console and existing API routes

Original: [OWNER-ADMIN-CONSOLE](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/OWNER-ADMIN-CONSOLE.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This is an authenticated **tenant-owner console**, NOT a global platform-admin
role. The server's secure staff Session, CSRF/Origin checks and PostgreSQL RLS
are authoritative. The UI cannot grant privileges simply by knowing a
tenant ID, store ID or user ID.

## Journeys and API

- Merchant staff authenticate via same-origin
  `/api/auth/google/start` (Workspace `@rcat.ac.th`); no Google token in
  Angular or client storage.
- `GET /api/auth/merchant-stores` lists server-scoped stores and roles.
  Only owner membership shows a Staff Management link.
- `POST /api/tenants` creates a merchant tenant/store under the
  existing database owner quota after backend CSRF/session verification.
  UI slugs and names are validated and the store list refreshed.
- `POST /api/invitations/accept` takes a one-time opaque token from a
  password field. It is never stored in a URL, persistent browser storage
  or log. A fresh staff list is requested after server success.
- Owner-only `POST /api/tenants/:tenantId/invitations` creates an
  invitation for an existing approved `@rcat.ac.th` account with a role of
  manager, cashier or kitchen. The token is displayed once in-memory
  for secure manual sharing; **this endpoint does not email invitations**.
- `GET /api/tenants/:tenantId/staff`, `PATCH /staff/:userId` and
  `DELETE /staff/:userId` support review, owner-confirmed role changes
  and removal. The API returns only user IDs and roles; the UI uses
  shortened IDs and never invents/discloses staff emails.
- `POST /api/auth/logout` revokes the server-side Session with CSRF.

## Security and release boundaries

The UI's `@rcat.ac.th` email/owner checks are for safe input and
discoverability; **backend** membership and restricted SQL functions
decide access. Do not treat a frontend role or URL as authorization.
No app code or PR can imply all-tenants/platform-admin access. A global
support console will require a separate privileged role, explicit
audit, incident and approval policy.

This remains development-gated by `ENABLE_DEVELOPMENT_AUTH` and
production readiness is still 503; configure real Google OAuth Client,
HTTPS reverse proxy, distributed throttling, audit and staging reviews
before production. Browser E2E, screen-reader, device/mobile acceptance
and email invitation delivery also remain work items.

The console does not change Payment, PromptPay, Order monetary state,
financial reporting or guest QR; per-Order Payment remains LAST G5.

## Onboarding and invitations

Original: [MERCHANT-ONBOARDING](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/MERCHANT-ONBOARDING.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

The first authenticated merchant onboarding vertical slice is now implemented, protected by PostgreSQL 16 stored routines, verified opaque sessions and mandatory CSRF.

## Endpoints (development/test only)

| Endpoint | Who can call | Effect |
| --- | --- | --- |
| POST `/api/tenants` | Existing authenticated user | Creates a tenant, its first store, and the signed-in user as owner in **one database transaction** |
| POST `/api/tenants/:tenantId/invitations` | Owner of that tenant | Creates an expiring, single-use invitation for an existing user's email; manager/cashier/kitchen only |
| POST `/api/invitations/accept` | Signed-in user whose email matches | Adds the existing user to the tenant with invited role; token cannot be replayed |
| GET `/api/tenants/:tenantId/stores` | Existing authorized member | Read-only, RLS-scoped existing API |

## Example JSON bodies

Create merchant: `{"tenantSlug":"my-cafe","tenantName":"ร้านกาแฟ","storeSlug":"main","storeName":"สาขาหลัก"}`

Invite staff: `{"email":"staff@example.invalid","role":"cashier"}`

Accept invitation: `{"invitationToken":"<one-time 256-bit token>"}`

## Transactional / security guarantees

- The session is revalidated **inside a SECURITY DEFINER database function** before a new owner, tenant, store or invitation can be inserted. Caller cannot provide another user ID as owner.
- Function owner is a reviewed elevated migration identity; SECURITY DEFINER search path is pinned to `pg_catalog` and objects are schema-qualified. PUBLIC cannot execute the functions; only restricted `rcat_auth` can.
- Direct table INSERT/UPDATE remains unavailable to `rcat_auth` and `rcat_app`. Audit entries are written atomically with tenant creation and invitation acceptance.
- The owner's active tenant limit is 5 for this development implementation. Up to 20 outstanding invitations per tenant, each valid 72 hours.
- Invitation token is a random 256-bit secret. Only a digest is saved; the raw token is returned **once** to the owner for secure manual delivery, not emailed or logged. Staff cannot invite an owner or elevate their own role.
- Only an existing signed-in account with an exactly matching email can accept an invitation. An existing membership cannot be silently replaced/downgraded.
- The API requires Origin allowlist, session, CSRF token+cookie for mutations. SQL errors map to safe API responses without leaking database details.
- These endpoints are **disabled in production** because `ENABLE_DEVELOPMENT_AUTH=true` fails on `NODE_ENV=production`.

## Deliberately deferred

- Public self-signup and email verification: users must currently be provisioned by a trusted operator. Do not call this public merchant registration.
- Automated invitation emailing, invitation revocation/resend and onboarding of brand new staff accounts.
- Password reset/account recovery, production rate limiting, audit review, notifications, production deployment.
- Merchant UI for these flows, menu/QR ordering and Payment (Payment remains G5).

## Verification

PostgreSQL SQL integration tests cover permissions, actor session, one-transaction tenant+store+owner creation, invite recipient binding/replay. CI HTTP tests cover real login, CSRF, duplicate/invalid store creation, owner invitation, wrong recipient, staff acceptance, cashier unauthorized invitation, tenant isolation.

This is **not** release-ready. `/api/ready` must remain 503.

## Owner-only membership control

Original: [STAFF-ADMINISTRATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/STAFF-ADMINISTRATION.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This increment extends the existing authenticated Merchant API. Staff administration operates on **existing verified accounts and memberships only**; it does not enable public signup, email delivery, or payments.

| Endpoint | Required authority | Behavior |
| --- | --- | --- |
| `GET /api/tenants/:tenantId/staff` | Signed-in tenant owner | List member IDs and roles only |
| `PATCH /api/tenants/:tenantId/staff/:userId` | Owner + Origin + CSRF | Change a non-owner to manager, cashier or kitchen |
| `DELETE /api/tenants/:tenantId/staff/:userId` | Owner + Origin + CSRF | Remove a non-owner membership |

Mutations verify the **actual active session again inside PostgreSQL** and require the initiating user to be a current tenant owner. They execute in one database transaction, lock the tenant row to serialize owner administration, and append a tenant-scoped audit event with the previous/new roles. `rcat_auth` has EXECUTE access only to the SQL functions, not direct INSERT/UPDATE/DELETE membership grants.

Existing owners are immutable through these endpoints. Owner transfer, deletion and account recovery require a separate audited multi-factor process; these endpoints cannot accidentally remove the last owner.

Removed users' sessions may remain valid for their other tenants, but access to the removed tenant fails on the next membership check. Store read permissions change immediately on role mutation. Tokens/cookies are not returned by these management routes.

CI covers SQL owner/cashier privileges, one-time active sessions, attempts to remove owner or reassign removed users, real HTTP CSRF denial, role changes and immediate authorization revocation, and recorded audit actions.

**Production authentication remains disabled; `/api/ready` stays HTTP 503. Payment/PromptPay remains G5.**
