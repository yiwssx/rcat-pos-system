# Identity, sessions and closed staff access

Canonical policy: only approved RCAT Google Workspace staff; no public signup, no automatic enrollment. Platform Super Admin/Admin/Merchant and tenant owner/manager/cashier/kitchen are independent authorization scopes; neither grants arbitrary RLS bypass. Public customer QR remains guest-only. Protected OAuth, distinct auth/tenant runtime roles, secure cookies, CSRF/Origin, session and role checks are mandatory. The accepted Restricted Pilot and wider gate are in [#13](https://github.com/yiwssx/rcat-pos-system/issues/13) and [#81](https://github.com/yiwssx/rcat-pos-system/issues/81). Old G1 development-only status and public-registration proposals do not describe current readiness and do not authorize implementing public signup.

See [Database tenancy](DATABASE.md) for schema migration and database role rules; [Merchant administration](MERCHANT-ADMINISTRATION.md) for scoped membership and store operations. Production authorization is distinct from any historical coding result. Never rerun accepted pilot provisioning merely to demonstrate these contracts.



## Current closed access policy

Original: [CLOSED-WORKSPACE-ACCESS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/CLOSED-WORKSPACE-ACCESS.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

**Owner policy (17 Nov 2026):** Only authorized `@rcat.ac.th` Google Workspace accounts may sign in to the private RCAT POS staff portal. **No public signup and no automatic staff enrollment.** This policy supersedes any suggestion to auto-register everyone in the Google Workspace domain.

## Role matrix (platform authority vs tenant scope)

| Identity | Platform access and user approvals | Merchant/tenant privileges |
|---|---|---|
| `admin@rcat.ac.th` — **Super Admin** | Unique, immutable bootstrap identity after a valid signed Google ID token; may grant/suspend Admin or Merchant, list all tenants; may explicitly enter any tenant with audited Owner membership | Can manage any store **after** explicitly entering that tenant; existing Tenant RLS/owner checks still apply |
| **Admin** — appointed by Super Admin | Can grant/suspend Merchant, list the approved roster and tenant list, assign Merchant to existing tenants; **cannot** grant or revoke Admin, modify Super Admin, or take over arbitrary tenants | Own separately granted tenant permissions only |
| **Merchant** — approved by Super Admin or Admin | No platform administration; may log in after approval | Tenant **owner** permissions when assigned to a tenant by central admin; existing merchant staff roles remain tenant-scoped |
| **Guest/customer** | Does not use staff login | Existing QR ordering remains guest-facing; no staff session or tenant administration |

Existing tenant roles `owner/manager/cashier/kitchen` remain intact. Platform roles **never automatically bypass RLS**. The initial Super Admin enters another tenant through an audited, explicit action before exercising tenant Owner rights; Admin does not inherit that power.

## First login and onboarding

1. Authorized operator applies checked migration `042_closed_platform_access.sql` to the existing isolated Staging PostgreSQL after verifying a valid safety backup. Do not reset or recreate the existing database.
2. The holder of **`admin@rcat.ac.th`** selects that Google Workspace identity. The API validates Google JWT signature, audience, issuer, nonce, `email_verified`, `hd=rcat.ac.th`, PKCE/state, and then the SQL function bootstraps **only this fixed identity** as Super Admin. An unrelated `@rcat.ac.th` address cannot bootstrap itself.
3. Super Admin opens **/platform** and adds a named `@rcat.ac.th` address as **Admin** or **Merchant**. Admin can add **Merchant** only. The API checks session, CSRF, exact Origin; the database rechecks the platform role in SECURITY DEFINER functions and records grants/suspensions with actor and subject.
4. Approved Merchant signs in, then Super Admin/Admin selects the Merchant and assigns them to an existing tenant; assignment creates an audited **tenant Owner** membership, not global access. To create a brand-new tenant, Super/Admin uses the existing authenticated **/settings** creation flow.
5. Suspension marks the user inactive and revokes all active sessions. Re-enabling is manual; a recreated Google Workspace subject does not silently overwrite a previously bound Google identity. Identity rebinds require an independently reviewed offboarding/recovery procedure.

**Important:** The Super Admin username is a role root, **not** a password bypass. It must be protected by Google Workspace admin controls and enforced MFA; it does not exist in CI/Host unless Google OAuth or the isolated synthetic test explicitly provisions it. Never expose OAuth client secrets, Google authorization codes, cookies or passwords in GitHub, shell outputs, screenshots or chat.

## Operator acceptance (Staging-only, no Production)

- Migration 042 schema and role grants, SQL rollback/backup constraints and pre-existing role checks.
- `admin@rcat.ac.th` real Google login -> `GET /api/auth/me` returns `platformRole=super_admin` -> `/platform` opens.
- Unknown `@rcat.ac.th` account is **denied**, without revealing whether it exists.
- Super creates Admin; Admin cannot create Admin, mutate or revoke root, or access other tenants.
- Super/Admin creates Merchant, assigns tenant; Merchant can access **only** assigned store/tenant.
- Suspend Merchant -> existing session revoked; login denied. Google subject recycling remains rejected.
- Password login remains disabled in Google-only Staging; guest QR ordering unaffected.
- No live PromptPay, bank receiver, offsite timer or Production release is activated by this change.

Real host deployment, OAuth provider configuration, Google MFA, real account UAT, backup/restore and G6 go/no-go remain separate owner-controlled #81 gates. Reuse CI evidence; do not duplicate full CI checks on IOT.

## Google OAuth protocol and trust boundary

Original: [GOOGLE-WORKSPACE-OAUTH](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/GOOGLE-WORKSPACE-OAUTH.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

The Merchant frontend provides a **Google Workspace sign-in** entry using
server-controlled Google OAuth 2.0 Authorization Code + PKCE S256. The
existing NestJS API sets its own scoped, HttpOnly session and independent
CSRF cookies after verifying a Google-issued **signed ID token**. This is
neither a public registration endpoint nor a tenant ID claimed by a browser.

## Required secrets and origins (not committed)

Configure these on the **API server** via a secret manager / protected
deployment configuration, not Angular build environment variables:

- `GOOGLE_OAUTH_CLIENT_ID`: OAuth 2.0 **Web application** client ID created
  in an authorized Google Cloud project
- `GOOGLE_OAUTH_CLIENT_SECRET`: client secret, kept server-side only
- `GOOGLE_OAUTH_REDIRECT_URI`: exact HTTPS URL
  `https://merchant.example/api/auth/google/callback`
- `AUTH_ALLOWED_ORIGINS`: includes the *exact* HTTPS origin of that callback
- `AUTH_DATABASE_URL`, `TENANT_DATABASE_URL`: separate least-privileged
  PostgreSQL pools as documented in [IDENTITY-ACCESS](IDENTITY-ACCESS.md)

Configure that exact callback URI in the Google Cloud OAuth client's
Authorized redirect URIs. The Merchant app and API must be behind a
consistent HTTPS origin so Secure host-only cookies and CSRF work.
The `GOOGLE_TEST_TOKEN_ENDPOINT` and `GOOGLE_TEST_JWKS_ENDPOINT` overrides
are rejected **unless CI=true, NODE_ENV=test and development auth are all
enabled**, and only isolated HTTP loopback endpoints are allowed. They must
not be set in staging or Production.

## Protocol and session lifecycle

1. Browser visits `GET /api/auth/google/start` (normal link navigation).
   Backend requires development-enabled data services and valid OAuth
   configuration; generates cryptographically random State, Nonce and PKCE
   code verifier, stores them in three `__Host-` cookies with
   `HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=300`, then redirects to
   Google's OAuth endpoint with `response_type=code`, `scope=openid email`,
   `code_challenge_method=S256` and `hd=rcat.ac.th` for UI hint.
2. Google redirects the browser back to the exact callback, including
   `state` and one-time `code`. API validates the State cookie with a
   constant-time comparison, uses server-side Client Secret and PKCE
   verifier to exchange the code at Google's token endpoint, then retrieves
   Google's public signing keys over HTTPS.
3. The returned ID token is checked for **RS256 signature** against a Google
   public JWKS key of adequate RSA size; acceptable issuer;
   `aud` and optional `azp` matching the fixed client ID; signed Nonce;
   current issuance/expiry; `email_verified=true`;
   `hd="rcat.ac.th"`; and an exact normalized `@rcat.ac.th` email.
   Merely putting `hd` or `login_hint` in a URL does not authorize staff.
   The Google `sub` is the stable identity binding, not email alone.
4. PostgreSQL migration 020 implements narrow SECURITY DEFINER
   `issue_google_workspace_session`. It requires a **pre-existing,
   active, pre-approved RCAT staff account** for ordinary staff, except the
   exact verified `admin@rcat.ac.th` identity which bootstraps as the sole
   Super Admin under migration 042. See [Closed Workspace Access](IDENTITY-ACCESS.md). and binds the first verified
   Google `sub` permanently to that user. A later different `sub` using
   the same email (e.g. Workspace account deletion/re-creation) is denied
   to prevent account takeover. A Google `sub` may never be reused by
   another platform account. Neither `rcat_auth` nor `rcat_app` can
   directly read the private Google identity table.
5. Backend creates a new opaque Session and CSRF secret with 256-bit
   CSPRNG, stores SHA-256 digests, and returns Secure host-only cookies.
   All further Store access is checked through the existing backend
   session and tenant/role authorization on every operation. OAuth State
   cookies are cleared whether sign-in succeeded or failed; failures
   redirect to `/?login=failed` without tokens, staff email or provider
   error details. Browser never handles Google ID Token or Client Secret.

## Security boundaries and outstanding release gates

This is a **tested code increment, not Production-enablement**. The
existing DatabaseAccess module intentionally blocks
`ENABLE_DEVELOPMENT_AUTH=true` in `NODE_ENV=production`, and
`/api/ready` remains 503. Password registration and development login
still exist behind the development database gate; no claim is made that
a Google-only Production login policy is enforced yet. Before
production, #3/#10/#11 must replace this gate with a reviewed
Google-only auth mode, disable password/registration in Production,
implement distributed throttling, OAuth and session audit,
logout/device session management, user offboarding and password-reset
policy, verified HTTPS/CSP/proxy headers, and incident response.

An employee's Google account alone does not grant access to stores.
Existing role membership, staff invitations and tenant RBAC continue to
control Store authorization. Staff account provisioning, identity rebind
after Google Workspace account recreation, and deactivation require
administrator review; there is intentionally no unauthenticated
Google-signup-to-merchant path.

## Automated validation

- Pure unit tests sign synthetic JWTs with a test-only RSA key; verify
  rejection of wrong issuer/audience/azp, spoofed hosted domain,
  unverified email, future/expired claims, tampered signatures, missing
  signing key, mismatched Nonce and incorrect algorithms. OAuth cookie
  attribute/clear semantics are also tested.
- PostgreSQL rollback tests verify session issuance, sub-to-user
  uniqueness, email-recycling resistance, external/unknown/disabled account
  denial and direct table access refusal by runtime DB roles.
- Isolated HTTP integration runs a **loopback mock Google token+JWKS server**,
  exercises the actual NestJS OAuth redirects, PKCE verifier exchange,
  signed ID token, Google Session cookie, Merchant membership scope, forged
  State, non-RCAT hosted domain, changed Google subject, unapproved email
  and authorization code replay. CI mock keys/credentials are synthetic.
  No real Google credentials, accounts or user information are used.

No PromptPay/Payment is implemented; the G5 rule remains unchanged.

## Legacy development HTTP login / restricted DB identities

Original: [AUTH-HTTP](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/AUTH-HTTP.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This adds a real PostgreSQL-backed authentication slice, but production authentication is explicitly disabled until cross-replica throttling, audit, password reset/invitations, TLS deployment, observability and incident handling are complete.

## Endpoints (only when ENABLE_DEVELOPMENT_AUTH=true and NODE_ENV is not production)
- POST /api/auth/login — email and password; generic invalid-credentials response; strict Origin allowlist and bounded development-only login throttling.
- GET /api/auth/me — validates opaque HttpOnly session cookie on every request.
- POST /api/auth/logout — requires Origin, session and CSRF cookie/header; revokes persistent session.
- GET /api/tenants/:tenantId/stores — checks signed-in user membership before stores query with transaction-scoped PostgreSQL RLS.

## Role boundaries
Configure two distinct PostgreSQL login identities: one permitted to SET ROLE rcat_auth, another permitted to SET ROLE rcat_app. Do not use DB superuser, schema owner or migration credentials. The API rejects superuser/BYPASSRLS login roles and uses SET LOCAL ROLE with transaction-scoped scope. User ID for membership lookup is obtained only after verifying the session, not from the request.

Both Session and CSRF tokens are CSPRNG 256-bit secrets; only SHA-256 digests are stored. The session cookie uses Secure, HttpOnly, SameSite=Lax, host-only __Host- prefix. CSRF cookie is readable by JS, also Secure/host-only, checked against the stored digest plus an X-CSRF-Token header. Mutations require an explicitly allowed Origin.

## Development-only env configuration
- ENABLE_DEVELOPMENT_AUTH=true
- NODE_ENV=development or test; production fails closed.
- AUTH_DATABASE_URL: restricted auth-role PostgreSQL login.
- TENANT_DATABASE_URL: separate restricted tenant-role PostgreSQL login.
- AUTH_ALLOWED_ORIGINS: exact comma-separated allowed browser origins.

Never commit real credentials. Local access should be via HTTPS or localhost browser Secure-cookie exception. Do not weaken cookies for public HTTP.

## CI integration verification
Temporary PostgreSQL login identities and fixture user are provisioned in CI. A compiled NestJS API is started and tested: missing Origin denied, wrong password denied, valid login, secure cookies, session lookup, Tenant A store access, Tenant B denied, missing CSRF denied, valid logout and session revocation. Separate SQL tests enforce database role boundaries.

## Remaining Issue #3
- Authenticated signup/onboarding/invitations, account recovery and password resets.
- Distributed rate limiting, abuse monitoring and audit for login/security events.
- Session rotation after sensitive changes, invalidation and device/session management.
- Production TLS/CSRF security review, remove development gate after signoff.
- Role-aware audit and negative HTTP tests for future mutation APIs.

API readiness remains HTTP 503. No bank or PromptPay work until G5.

## Session storage foundation

Original: [AUTH-BASELINE](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/AUTH-BASELINE.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

The PostgreSQL 002 migration introduces a separate authentication service role and a private session table. It **does not implement merchant login endpoints or authenticate users yet**.

## Security architecture

- rcat_auth: NOLOGIN and NOBYPASSRLS; can read only selected credential fields from rcat.users and manage auth session rows.
- rcat_app: tenant-scoped database role for store operations; **no** access to rcat_private or password hashes.
- Sessions store a 32-byte token digest and independent CSRF-token digest, not cleartext tokens. A future authentication service must generate at least 256 bits of CSPRNG randomness and hash the opaque token before storage.
- Session query must check revoked_at IS NULL AND expires_at > now() and is_active account state on every request.
- Future password hashing should use a calibrated algorithm (e.g. Argon2id) with server-side input validation, rate limiting, account recovery and logging protections; password hashes in migration tests are deliberately invalid fixtures.
- Session cookie rules (HttpOnly, Secure, SameSite, scoped Path, rotation, expiration) and Origin/CSRF validation must be added and tested before exposing a login route.
- Future login role credentials must not be shared with the tenant store-operations DB pool; never run public API database requests with migration/superuser authority.
- The application cannot trust any client-provided tenant id; verify membership and role then derive tenant scope from trusted session.

## Tested in CI

The isolated auth database role can validate an account's password-hash record, create a digest-only session, revoke it and reject expired sessions. The same role cannot query stores; the tenant app role cannot query authentication sessions. These are database privilege tests, **not an HTTP login flow**.

## Remaining #3

Implement API-side password verification, secure registration/invitations, sessions/revocation, CSRF, login throttling, authorization and account recovery; test real HTTP tenant separation with restricted PostgreSQL connections. The current NestJS readiness status stays HTTP 503.

No PromptPay, paid status or financial transaction API is implemented. Payment remains last at G5.

## Server-side cryptographic primitives

Original: [AUTH-PRIMITIVES](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/AUTH-PRIMITIVES.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This module implements **server-only building blocks**; it does **not** add or expose login, sign-up, password reset or merchant account APIs.

## Implemented
- Password hashing using the asynchronous Node.js scrypt KDF with a random per-password salt (32768/8/1 parameters); constant-time digest check.
- CSPRNG 256-bit opaque session and CSRF tokens; 32-byte SHA-256 digests for persistence, matching PostgreSQL migration 002.
- Secure host-only HttpOnly cookies using the __Host- prefix, SameSite=Lax, Secure and 12-hour Max-Age.
- Minimal permission matrix (owner, manager, cashier, kitchen), denied by default outside explicitly listed permissions.
- Unit tests for password verification/rejection, secret randomness/digests, cookie flags and RBAC defaults.

## Pending Security Work Before Public Use
1. Implement tenant-backed invitation/registration and user provisioning.
2. Integrate a restricted auth database service for verifying hashes and saving session digests.
3. Check user status, session expiry, revocation and active tenant membership on every protected request.
4. Add email/account-enumeration resistance, throttling and temporary lockouts.
5. Validate Origin and CSRF header/token on state-changing operations; SameSite alone is not CSRF protection.
6. Add password reset flow, session rotation, logout revocation and invalidation after credential changes.
7. Ensure tenant-scoped database transactions use verified membership and an RLS-bound role; add negative HTTP tests.
8. Perform an additional security review before introducing live credential endpoints.

These server-auth utilities must never be imported into any Angular browser bundle. Role policies are initial defaults awaiting product owner/merchant approval. Consider Argon2id if operational benchmarks and maintained packages support it; do not silently change the password hash format.

Payment remains G5 and is not part of this module.

## Historical test-only email registration

Original: [EMAIL-REGISTRATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/EMAIL-REGISTRATION.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This milestone adds **test-only** registration and email-verification state transitions. The application still does **not** offer public self-registration or send email.

## Flow

1. An isolated automated test calls `POST /api/auth/register` with an email address and password.
2. The password is salted and hashed server-side with the existing scrypt implementation; PostgreSQL stores a pending email claim, a token **digest** (not the raw token), and a 30-minute deadline. No active user is inserted yet.
3. The CI-only response exposes a verification token under `testVerificationToken`. This is safe **only in an ephemeral isolated CI environment**.
4. `POST /api/auth/verify-email` consumes the token once; its transaction creates an active user with the pending password hash.
5. Only after successful verification can the new account log in and create its tenant/store.

## Security properties

- Both test endpoints require an exact allowed Origin and fail closed unless **all** flags are present: `CI=true`, `NODE_ENV=test`, `ENABLE_DEVELOPMENT_AUTH=true`, and `ENABLE_REGISTRATION_TEST_MODE=true`.
- A real environment may never return verification tokens in the HTTP response. These are **not** production APIs.
- `rcat_auth` can only execute narrowly scoped SECURITY DEFINER registration functions. The auth role cannot select from or write the pending password-hash/token table directly.
- Pending email claims expire in 30 minutes; repeated requests on the same email are throttled transactionally for at least 60 seconds; existing accounts are not modified.
- Verification uses a random 256-bit token represented by a 32-byte SHA-256 digest in the database. Wrong, expired and reused tokens cannot create accounts.
- A 202 response does not mean an account exists or any email was sent. No email provider is configured.

## Remaining before a usable signup feature

Select and integrate an email delivery provider through a server-only adapter, store no plaintext verification tokens after transmission, implement request/IP throttling across replicas, resend and recovery policies, non-enumerating public response behavior, abuse monitoring and audit. Test delivery failures and recovery before enabling any public registration endpoint. Add CSRF/origin policy appropriate to public browser signup and reviewed production infrastructure.

Payment/PromptPay remains the final functional milestone, G5.

## Isolated developer account provisioning

Original: [DEV-ACCOUNT-BOOTSTRAP](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/DEV-ACCOUNT-BOOTSTRAP.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

Merchant onboarding in `POST /api/tenants` requires an **existing authenticated account**. Until the public account registration, verification and recovery workflow has passed security review, developers may create a first test account using this **local-only operator CLI**.

## Prerequisites

- PostgreSQL 16 development database `rcat_pos_dev`, migrated with `bash scripts/db/migrate.sh`.
- PostgreSQL running on `127.0.0.1` or `localhost`.
- Dedicated **local development database owner** `rcat_dev_admin`; do not use in API request pools.
- Set `PGHOST`, `PGDATABASE`, `PGUSER`, `PGPASSWORD`, and optionally `PGPORT` in the operator's shell.

## Create a test account

```bash
# A securely obtained secret in the shell, not placed directly on the command line.
# Do not echo or log passwords in a real production pipeline.
printf '%s\n' "$DEVELOPMENT_TEST_PASSWORD" | \
  pnpm exec tsx scripts/dev/provision-account.ts --email owner@example.invalid
```

The tool reads the password from stdin, validates length, stores the existing scrypt hash format, inserts a normalized account and prints **only the user ID**. It does not create the tenant yet; log in via development-only API and call `POST /api/tenants` to create the tenant, store and owner membership atomically.

## Safety

- Refuses `NODE_ENV=production`, remote PostgreSQL hosts, unexpected database names and unexpected database role names.
- Rejects duplicate emails; does not overwrite/upgrade existing accounts.
- Never accepts password as a command-line argument; never commits user credentials.
- Available on isolated CI fixtures as well, with `rcat_ci_test` and explicit CI mode.
- This is **not** the public SaaS signup flow, email verification, invitation mailing or password recovery.
- Do not use database administrator credentials from a web-serving process.

See [Merchant Onboarding](MERCHANT-ADMINISTRATION.md). Public registration will require a separate security-reviewed implementation. Payment remains G5.
