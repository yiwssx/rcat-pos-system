# Guest ordering, catalog and QR security
Current requirements and compatibility, not a delivery tracker. See [#13](https://github.com/yiwssx/rcat-pos-system/issues/13), [#102](https://github.com/yiwssx/rcat-pos-system/issues/102) and [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) for accepted Restricted Pilot scope and deferred wider gates. Do not repeat accepted tests or infer Production or payment authorization. Related core contracts: [Customer ordering](CUSTOMER-ORDERING.md), [Catalog lifecycle](CATALOG-PRODUCT-LIFECYCLE.md), [Order engine](ORDER-ENGINE.md), [Inventory](INVENTORY-LEDGER.md).

**Precedence:** the cart-only review supersedes the earlier full-menu preflight; the legacy full resolver remains compatible. Manual sold-out and stock consumption on merchant acceptance were approved (9 Nov; #82), not automated sold-out or reservation at checkout. The later Store QR, Bill closure and Quick session rules are in [Store service modes](STORE-SERVICE-MODES.md). TCP peer is default, with only explicitly trusted ingress CIDRs allowed under [Operations and recovery](OPERATIONS-RECOVERY.md). Printed QR is a public locator, not a payment credential.

## Checkout preflight and stock policy

Original contract: [G2-CART-REVIEW-STOCK-POLICY](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G2-CART-REVIEW-STOCK-POLICY.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Scope:** Checkout preflight optimization and safety coverage only. This PR
does **not** implement a checkout-time reservation or automatic sold-out
algorithm; no Payment or Production is enabled.

## Cart validation

1. The Guest loads at most 24 products at a time from the server. The in-memory
   cart retains the exact product/option snapshots the guest selected.
2. Before checkout, the customer sends `POST
   /api/guest/ordering-visit/review-cart`, body `{token,items}`. This uses the
   same fixed Origin and cross-instance request budget as visit resolution.
   The backend allows at most 20 cart lines, 32 options per line and 100
   units total, then returns a read-only snapshot containing **only requested
   products, their current categories, all applicable modifier group rules,
   and only the selected currently-available options**. No whole-store
   product or option snapshot is downloaded.
3. PostgreSQL validates the active QR/grant and table in the same restricted
   security-definer scope as the existing Guest menu endpoint. Missing or
   withdrawn products/options are intentionally **absent** from the snapshot
   and trigger explicit review. The client merges the scoped review with
   previously loaded unrelated pages without resurrecting removed cart items.
4. When anything relevant changed (product/category/option identity, option
   name or price, group rule, availability, per-line amount), the UI stops
   checkout and requests reconfirmation. The UI never claims success or
   Payment verification on preflight.
5. **Critically:** Preflight is advisory / read-only. The existing
   `place_guest_order` PostgreSQL transaction re-locks and revalidates
   the active visit, all products, quantities, modifiers and satang prices.
   Replayed identical Idempotency-Keys remain deterministic. A race between
   preflight and checkout is resolved at the Order transaction, not by
   trusting the browser.

## Sold-out operational policy awaiting operator approval

- The existing Merchant product `available` switch is the intentional
  manual sold-out control; withdrawn items do not appear in new Guest pages
  or scoped checkout reviews.
- Tracked ingredient stock is consumed on **merchant acceptance**, not
  guest submission. A shortage rejects acceptance atomically without
  partially deducting the stock ledger or marking the Order accepted.
- **No automatic inventory-based product deactivation, no advance
  reservation, no stock quantity exposed to guests.** Untracked or
  incomplete optional recipes make an automatic sold-out claim unreliable.
- Before automatic sold-out is considered, owners must approve policy for
  shared ingredients, modifier recipe stock, outstanding submitted orders,
  reconciliation, restocking and what guests should see on rejection.
  Do not silently change this financial/fulfilment invariant.

## Qualification

- PostgreSQL CI: bounded cart-only snapshot, selected option visibility,
  withdrawn product removal, invalid QR and restricted role safety.
- Angular tests: old cart snapshot reconfirmation and preservation of
  unrelated paginated products.
- Browser/HTTP CI: compare JSON response bytes against full Guest resolve
  with 31 products and reject over-limit cart, forged token and bad Origin.
- Remaining Staging gates: measured end-to-end p95 on realistic 500+ product
  stores, NAT/proxy fairness, mobile QR/slow network and accessibility.

## Menu paging and shared request budgets

Original contract: [G2-GUEST-PAGING-AND-BUDGETS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G2-GUEST-PAGING-AND-BUDGETS.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Engineering scope (2026-11-08):** #5, #38, #8 and Tracker #13. Does not
enable Payment/PromptPay and does not deploy Production or Staging.

## Real Guest Catalog paging (not just browser DOM batching)

- `POST /api/guest/ordering-visit/page` with JSON
  `{token,search:"",categoryId:null,cursor:null,limit:24}`.
  Requires exact allowed Origin; no guest login. The 43-char QR/grant secret
  is carried only inside the JSON body and never in URLs, logs, localStorage
  or cache. Every response is `Cache-Control: no-store`.
- PostgreSQL `rcat_private.guest_catalog_page` enforces a currently active
  visit/grant AND active table. It searches only available, unarchived products
  of the matched tenant/store, returns at most 50 rows, bounded matching
  Modifier groups and available options, and a stable `(created_at,id)`
  keyset cursor. Search is bounded to 80 characters. The browser defaults
  to 24 products and requests subsequent pages on demand.
- Search/category changes **reset the cursor** and require a fresh server
  page; stale responses are ignored, including during 300ms Thai search
  debounce. Only current filtered page products are displayed. The
  in-memory cart keeps previously reviewed product/Modifier snapshots
  across pages; page merges never silently reprice a cart line.
- Before checkout the existing full visit resolver revalidates the **entire
  cart** against current server catalog and selected option rules, then the
  PostgreSQL Order Engine revalidates and saves immutable satang snapshots.
  Thus keyset paging is not a trust boundary or a change to payment status.
  Legacy `POST /guest/ordering-visit/resolve` remains available for backward
  compatibility and checkout preflight; on large catalogs it is still
  heavy, so a future batch cart-validation endpoint is an optimization.

## Cross-instance Guest rate budgets

- `rcat_private.claim_guest_request_budget` stores counters atomically
  in PostgreSQL with `INSERT ... ON CONFLICT ... WHERE hits < limit`. There
  is no per-Nest-instance rate-limit Map that can be bypassed by using
  another worker. Fixed policies (not supplied by clients) apply to
  redemption, visit resolution, pages, checkout and tracking.
- Per-peer and per-token subjects are derived by domain-separated
  HMAC-SHA256 using **existing** `GUEST_TABLE_CODE_PEPPER`, so neither
  raw IP addresses nor guest tokens appear in the counter table.
  No extra application secret is required; missing/invalid pepper or peer
  identity makes public Guest endpoints fail closed (503). The runtime
  database role only gets EXECUTE on the single budget function; table data
  is not exposed.
- Current quotas:

  | Lane | Peer per window | Token/table per window |
  | --- | --- | --- |
  | redeem code | 30 / 5 min | 60 / 5 min |
  | resolve visit | 300 / min | 120 / min |
  | page | 300 / min | 120 / min |
  | checkout | 600 / min | 150 / min |
  | tracking | 600 / min | 180 / min |

  A limit rejection returns HTTP **429**; a shared staff QR address does
  not bypass table-specific failed-code attempt caps or guest-grant limits.
  True checkout idempotency and stock policy remain inside PostgreSQL.

### Deployment boundary and operational caveats

- The peer identity is the **TCP socket remote address**. Neither
  `X-Forwarded-For` nor another user-set header is trusted in application
  code. Behind a reverse proxy this may be the same IP for many guests:
  enforce client-IP edge limits on the **trusted ingress** and validate NAT
  fairness in Staging. This PostgreSQL limiter provides a shared secondary
  budget, not a substitute for authenticated edge filtering, DDoS protection
  or distributed load qualification.
- A DBA/scheduler must call
  `SELECT rcat_private.prune_guest_request_budgets();` daily using a
  privileged maintenance identity; never grant this function or direct table
  SELECT/DELETE to `rcat_auth` or `rcat_app`. Confirm maintenance and
  retention on staging backup/restore before public enablement.
- Hashed subjects are retained in buckets for at most a day **only when
  scheduled housekeeping runs**. Do not claim an automatic retention SLA
  without proving the scheduler.
- CI verifies 55-row Guest keyset + Thai search + tenant bearer denial +
  fixed quota boundary + RLS and real HTTP 31-row paged menu/search/timing,
  with Chromium guest ordering through the new endpoint. These are
  ephemeral CI results, **not** a real mobile radio/proxy/Production SLO.

## Printable table QR and catalog media

Original contract: [G2-PRODUCT-MEDIA-PRINTABLE-QR](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G2-PRODUCT-MEDIA-PRINTABLE-QR.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

**Boundary:** Hardware-free RCAT POS Ordering; no payment request, PromptPay QR,
real-money settlement or Production deployment.

## 1. Printable table QR is a PUBLIC locator, never an ordering credential

- The Merchant owner/manager opens **พิมพ์ QR โต๊ะและออกรหัสรอบโต๊ะ**,
  creates/chooses a table and prints the A5 sign.
- The QR is an actual encoded SVG QR matrix for the configured HTTPS Customer
  `/order` URL. Its query contains only `tenant`, `store`, `table`
  public UUIDs; it contains **no session, login, code, payment reference
  or visit bearer**.
- Scanning QR opens a code-entry page with NO product/checkout permission.
  A manager/owner separately presses **ออกรหัสโต๊ะใหม่**, confirms rotation
  and communicates the eight-digit code to customers of that active table.
- The server requires `GUEST_TABLE_CODE_PEPPER` (64 lowercase hex characters,
  generated using `openssl rand -hex 32`). It HMAC-SHA256 binds the code to
  tenant/store/table; only the digest is stored. **Keep the pepper identical
  across API replicas**, secret from logs and never expose it to the browser.
- Guest `POST /api/guest/ordering-code/redeem` validates eight digits, tenant,
  store and table. A PostgreSQL `FOR UPDATE` lock and **12 invalid tries per
  ten-minute window per active table** prevent high-speed guessing even across
  API replicas. Failures are recorded using normal transaction results, not
  raised exceptions that would roll back the failed counter.
- A valid redemption receives a **separate, random 256-bit guest visit
  token**; it is returned only in the HTTPS response and kept in page
  memory. Two guests never receive a shared bearer. The static QR URL is
  unchanged and is not promoted to a credential.
- A staff code rotation revokes the parent visit and therefore ALL previous
  guest grants automatically, without deleting Orders already committed.
  Issuing a new code resets the cap for the new visit. Up to 200 distinct
  guest grants are allowed per visit to bound server-side storage.
- The original high-entropy dynamic QR/visit code path is preserved for
  backward compatibility and remains independent from the printable QR.
- The code **is not proof of physical proximity**: someone who learns a
  valid code can share it. Operational controls are staff distribution,
  short visit lifetime, code rotation on customer turnover, revocation and
  per-table attempted-guess limits. Rotating a code does not revoke an
  already submitted Order tracking token.
- Known limitation: shared invalid attempts may temporarily lock out a
  legitimate guest; staff can rotate to a fresh code. Distributed edge
  abuse/WAF, physical-device testing and real TLS are Staging acceptance
  gates, not CI claims.

## 2. Product Media

- Merchant owner/manager can upload JPEG, PNG or WebP from a phone/desktop.
  Browser Canvas decodes, resizes and re-encodes to WebP (lossy, no source
  EXIF), and sends raw `image/webp` bytes with secure Session, Origin,
  CSRF and `X-Expected-Revision`. No base64 or arbitrary file paths.
- Chromium's Canvas encoder may insert an sRGB ICCP profile even for
  opaque output. The Merchant client rebuilds a baseline RIFF WebP
  from the single encoded VP8/VP8L image chunk, removing its VP8X/ICCP
  wrapper and profile bytes before upload. Unsupported ICC/EXIF/XMP/
  animation combinations fail closed. The API independently rejects
  any remaining metadata instead of storing it; CI covers this behavior.
- API's separate raw body parser caps WebP requests at **192 KiB** while
  leaving JSON limits unchanged. Server rejects RIFF mismatches,
  unsupported multi-chunk/polyglot/metadata/animated/unknown signatures,
  dimensions outside 1–1600 and anything over 196608 bytes. Canonical
  VP8/VP8L and metadata-free VP8X with only an optional alpha chunk
  are supported for Chromium-generated WebP. Browser-side
  processing is **not** a security boundary.
- PostgreSQL `rcat.menu_product_media` has exactly one current image per
  product, tenant/store/product foreign keys, digest, immutable bytes during
  delivery and FORCE ROW LEVEL SECURITY. Only narrow authenticated
  SECURITY DEFINER operations may mutate. Image updates/deletion increment
  the product revision and append audit records (no raw bytes in audit).
- A public UUID-addressed image route only returns pictures when the product
  is **active and unarchived**. Archived/sold-out products return HTTP 404
  publicly; staff-scoped read can still show a sold-out product photo.
  `Content-Type:image/webp`, `nosniff`, CSP, same-origin resource policy,
  no-store and digest ETag are set on binary responses.
- Image references are presentation-only in the public Guest menu and do
  not change product price, Order item snapshots, inventory or payment state.
- Current G2 media storage is **inside PostgreSQL**, ensuring it participates
  in the existing G4 `pg_dump` and isolated restore integrity tests, but
  may increase DB backup volume. An S3/R2-backed CDN, malware/image
  canonicalization worker, lifecycle/retention policy and large-scale
  storage limits require separate Staging/operations evaluation.

## 3. API contract

| Action | Route | Trust boundary |
| --- | --- | --- |
| List printable tables | `GET /api/tenants/:t/stores/:s/tables` | Staff session, tenant/store membership |
| Print QR SVG | `GET /api/tenants/:t/stores/:s/tables/:id/print-qr.svg` | Staff session, scoped active table, no-store |
| Issue new code | `POST /api/tenants/:t/stores/:s/tables/:id/issue-code` | Owner/Manager, Origin + CSRF; reveals code **once** |
| Redeem code | `POST /api/guest/ordering-code/redeem` | Public Origin, HMAC code, persistent DB attempt cap; returns new bearer |
| Resolve token | `POST /api/guest/ordering-visit/resolve` | Existing high-entropy token OR independently granted client token |
| Put media | `PUT /api/tenants/:t/stores/:s/catalog/products/:id/image` | Owner/Manager, raw WebP, CSRF, exact product revision |
| Remove media | `DELETE /api/tenants/:t/stores/:s/catalog/products/:id/image` | Owner/Manager, CSRF, exact revision |
| Staff image | `GET /api/tenants/:t/stores/:s/catalog/products/:id/image` | Verified staff membership, including sold-out |
| Guest image | `GET /api/guest/catalog-media/:t/:s/:id` | Public only if current product is available and not archived |

## 4. Release tests and remaining dependencies

CI must validate checked migrations 027–028, SQL role isolation,
12-attempt code lock, per-client grant, cross-tenant denial, rotation and
immutable existing Orders; bounded WebP format rejection and active-only
delivery; real Chromium mobile browse/print/code flow and upload/conversion,
plus original HTTPS/CSRF/SSE/Backup-Restore E2E.

**Before Staging signoff:** configure live OAuth and TLS, safe secret
distribution/rotation, scan real printed QR with physical phones, test public
code forwarding/lockout handling, scope external rate controls, evaluate
PostgreSQL image/backup growth and establish offsite backup plus on-call
recovery. **No production or real payments until G5/G6 gates.**

## Original source records

- [G2-CART-REVIEW-STOCK-POLICY](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G2-CART-REVIEW-STOCK-POLICY.md)
- [G2-GUEST-PAGING-AND-BUDGETS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G2-GUEST-PAGING-AND-BUDGETS.md)
- [G2-PRODUCT-MEDIA-PRINTABLE-QR](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/G2-PRODUCT-MEDIA-PRINTABLE-QR.md)

## Legacy rotating visit token foundation

Original: [ORDERING-VISITS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/ORDERING-VISITS.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

**Ordering QR is not a Payment/PromptPay QR.** This milestone creates table-specific, rotatable visit links but does not produce QR bitmap/SVG images, submit Orders, validate payments, or accept customer money.

## Mechanism
1. An authenticated **Owner or Manager** creates a table for a particular store.
2. Owner/Manager issues a new 256-bit visit token using POST `/api/tenants/:tenantId/stores/:storeId/tables/:tableId/rotate`.
3. PostgreSQL locks that specific table, revokes any existing visit, inserts the new digest-only bearer token record and appends `table.visit.rotated` to the tenant audit log in one transaction.
4. The API returns a **one-time visible Ordering URL** of the form `https://your-guest-site.example/order#token=<secret>`. The fragment is not transmitted in the HTTP URL. The Angular Guest app must read it, immediately remove it from browser history, and POST it to `/api/guest/ordering-visit/resolve`.
5. The resolve operation verifies the digest, table activity, expiry (6 hours) and non-revocation, then returns that store's safe public menu (excluding sold-out products), table label and visit ID. No Session cookie required for the Guest resolution.
6. Once the visit is rotated, the previous token is unusable. Multiple simultaneous rotations serialize on the table row.

## Endpoint access
- `POST /api/tenants/:tenantId/stores/:storeId/tables` — authenticated Owner/Manager, CSRF + exact Origin.
- `POST /api/tenants/:tenantId/stores/:storeId/tables/:tableId/rotate` — authenticated Owner/Manager, CSRF + exact Origin.
- `POST /api/guest/ordering-visit/resolve` — bearer visit token, allowed Origin, no login, returns store-specific public menu only. **No placing Orders**.

The trusted server environment must supply `GUEST_ORDER_BASE_URL`. It must be HTTPS (except 127.0.0.1/localhost in isolated CI). No client input may alter the destination URL. The token is not logged, not sent in URL query parameters and never stored in cleartext.

## Static QR vs rotating visits: important UX constraint
A **permanently printed static table QR cannot on its own prove that a new guest physically occupies that table**. These rotatable visit links require staff to display/print a new Ordering QR per visit, or an additional fresh table PIN/merchant-approval step. Do not represent a permanent printed QR as preventing reuse by previous guests. A stable/printed QR flow and rendering should be designed and tested before pilot; this PR implements only the rotating link/token foundation.

## Security + tests
- Real PostgreSQL tests: 256-bit hashed token constraints, tenant-aware FK/RLS, SQL role denial, cross-tenant rotation, revoked/forged/expired token rejection, multi-visit history, and serializable per-table rotation.
- Real HTTP tests: CSRF protection, duplicate table rejection, one-time token visibility in URL fragment, Guest public menu filtered for unavailable items, previous visit invalid after rotation, and removed-staff/cross-tenant denial.
- Public deployment remains **disabled by the current development-auth backend gate**. Distributed rate limiting, bot controls, visited-token abuse monitoring, customer frontend and Order placement are pending.
- `/api/ready` remains HTTP 503.

## Remaining Issue #4
QR artwork/rendering and printable table placement, stable QR + per-visit challenge design, option groups/add-ons and availability, product images and editing, table deactivate/archive, guest mobile UX and stale URL/scan/weak-network E2E. Order creation/snapshots are #6; PromptPay per Order remains G5.
