# Catalog, product lifecycle and modifiers
The later editing, paging, archive and modifier contracts supersede original foundation gaps; do not infer missing functionality from older chapters. Catalog prices are immutable Order snapshots at checkout; product availability is manual, not an automatic ingredient sold-out inference. [Guest ordering](GUEST-ORDERING-CONTRACTS.md), [Inventory](INVENTORY-LEDGER.md), and [Order Engine](ORDER-ENGINE.md) specify related boundaries. Original lifecycle file and two early foundation records are preserved at the immutable baseline. See [#4](https://github.com/yiwssx/rcat-pos-system/issues/4), [#38](https://github.com/yiwssx/rcat-pos-system/issues/38), [#81](https://github.com/yiwssx/rcat-pos-system/issues/81). The current scope is tracked only in Issues.

Original lifecycle specification: [CATALOG-PRODUCT-LIFECYCLE](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/CATALOG-PRODUCT-LIFECYCLE.md)

## Merchant Catalog editing and archive (G2 follow-up #38)

## Delivery boundary

- `db/migrations/026_catalog_product_lifecycle.sql` introduces an
  `archived_at` soft-delete marker and monotonically increasing `revision`.
- Owners/managers can add categories and products, edit a product's name,
  category and **integer satang price**, toggle availability, and archive a
  product in the Angular Merchant mobile/tablet/desktop view.
- **Archiving is irreversible through ordinary Merchant APIs**: it sets
  `available=false`, preserves the original product UUID, inventory recipes,
  audit trail and preexisting immutable Order snapshot, and removes the
  product from the public Guest menu and future checkout.
- The database constrains `archived_at IS NULL OR available=false`. A prior
  availability route cannot reactivate an archived product.
- Every modified row serializes on `FOR UPDATE`; edit/archive operations
  require an exact `expectedRevision`. Stale requests fail with HTTP 409,
  instead of silently overwriting another merchant tab.
- A no-op edit does not increment revision or create an extra audit event.
  Updates and archiving emit owner/manager-attributed tenant audit records
  in the same transaction; restricted database roles cannot modify rows.
- Customer checkout stays server-authoritative and snapshots the current
  price. Editing a current product **does not reprice already submitted Orders**
  or mark them paid; Payment state stays `not_requested`.

## HTTP routes

All routes are scoped to `/api/tenants/:tenantId/stores/:storeId/catalog`
and require secure staff session, allowed Origin and CSRF for mutations.

| Method / suffix | Input | Response |
| --- | --- | --- |
| GET `/` | — | Categories, products, modifiers, product revision/archive metadata |
| POST `/categories` | `{slug,name}` | `{categoryId}` |
| POST `/products` | `{categoryId,name,priceSatang}` | `{productId}` |
| PATCH `/products/:productId` | `{expectedRevision,name,categoryId,priceSatang}` | Product fields, revision, changed |
| PATCH `/products/:productId/availability` | `{available}` | Product availability |
| POST `/products/:productId/archive` | `{expectedRevision}` | Product ID, archived, available, revision |

Only Owner/Manager may mutate. A Cashier may read but not modify,
and a Kitchen staff role is not authorized for the Catalog view.
There is no delete endpoint for product rows.

## Tests and explicit remaining scope

- SQL: tenant role/RLS, cross-store category denial, negative price/stale
  revision refusal, no-op, availability version bump, archived Guest hidden
  and unsaleable, retained archived Product FK, immutable old and new Order
  snapshots in satang, one update/one archive audit.
- Real API smoke: origin/CSRF and RBAC denial, price validation, stale edit
  HTTP 409, archive, cannot reopen, Guest menu exclusion and old
  Order-tracking continuity.
- Chromium mobile Merchant: category creation, product creation, edit and
  archive through Angular UI. Existing Customer/Order/Payment-not-requested
  Browser and HTTP tests continue unchanged.
- Existing G4 restore drill derives the expected migration count from the
  repository so a future migration does not silently invalidate backups.

**Not in this increment:** file uploads/object storage, product photo
validation, printable fixed QR + fresh visit challenge, menu search at large
scale, catalog history/archival restoration, kitchen stock reservation at
checkout, or real PromptPay Payment. These remain tracked under #38,
#5/#9 and the final Payment #7. No production deployment.

## G2 follow-up: Merchant Catalog local filters and paging (8 Nov 2026)

- The authorized Merchant Catalog snapshot can now be filtered by product name,
  category, and the existing archived visibility switch, with a 20-item page
  size and accessible previous/next navigation. Search/filter changes reset
  page number and close edits to avoid acting on an invisible item.
- Filter/paging behavior is tested with archived rows, Thai names, category
  combinations, empty results and page boundaries.
- This is **client-side display pagination**, not an API/database scalability
  guarantee: `GET /catalog` still downloads the whole scoped snapshot. A
  future server-side cursor/search API with tenant-aware limits and load tests
  is required before treating large-store performance as completed (#38).
- No changes to prices, order snapshots, inventory or Payment. No Staging or
  Production claim is made from this UI-only increment.


## G2 server-side keyset pagination (8 Nov 2026; #38)

- Merchant Catalog now requests only **20 product records per page** via authenticated
  `GET /api/tenants/:tenantId/stores/:storeId/catalog/products/page`.
  The existing full `GET /catalog` snapshot remains for legacy consumers.
- Database `rcat_private.catalog_products_page` enforces verified staff
  membership, tenant/store scoping, a hard limit of 50, bounded search and
  paired keyset cursor `(created_at,id)`, even for identical timestamps.
- Request filters: `search` (literal Thai/Unicode substring), `categoryId`,
  `includeArchived`, `limit`, `cursorCreatedAt`, `cursorId`.
  Response includes `products`, `categories`, page-specific
  `modifierGroups` and `modifierOptions`, `hasMore`, `nextCursor`.
- Frontend keeps cursor history to navigate back, resets the cursor on
  search/category/archive changes, and re-fetches authoritatively after mutation.
  Pending display edits cannot silently carry over between pages.
- SQL regression exercises a 45-product set, stable pages with shared creation
  timestamps, no duplicates, negative tenant tests, invalid cursors, category
  and Thai search, archived visibility, and hard page-size caps.
- **Scope limitation:** this is server-side keyset pagination for Merchant
  products, not for the anonymous Guest menu. Large-store page latency/soak,
  mobile scanner tests and operational staging signoff remain open. No Payment.


## Category and Modifier editing (8 Nov 2026; PR #69)

- Owner/Manager can now edit a category's Thai name and stable within-store
  slug, add/edit modifier groups (name, slug, min/max select), and add/edit
  modifier options (name, signed integer-satang delta, availability) from the
  Merchant Catalog. All mutations require staff Session, Origin and CSRF.
- Each update runs as a single SECURITY DEFINER PostgreSQL transaction with
  explicit tenant/store/product/group constraints, a row lock, previous-field
  compare-and-swap and an audit event on real change only. If another manager
  changes the item, the stale draft fails with HTTP 409 and must be reloaded.
- Product UUIDs, category IDs, option IDs and **historical Order snapshots**
  remain untouched. A new checkout uses the current available modifiers and
  is repriced by the server. The editor does not assert any Payment success.
- Modifier input supports a signed amount in baht but converts it to safe
  integer satang; SQL constraints and checkout validation remain authoritative.
  Editing modifiers of archived products is disallowed.
- New SQL and unit regressions cover stale requests, cross-tenant writes,
  no-op audit, invalid selection bounds and price parsing.

**Not yet operator-verified:** physical device/weak-network accessibility,
large-store load, cross-replica edge throttling and real Staging deployment.
No Production and no PromptPay module in this increment.

## Modifier add-form isolation and accessible labels (8 Nov 2026; #38)

The Merchant editor previously rendered a simultaneously editable **new
option form for every Modifier group**, but bound all those forms to the same
`newOption` draft and repeated identical HTML input IDs. This could make
labels point to a different group's field and allow accidental cross-group
submission.

Only the selected group's new-option form is now mounted. Switching groups
discards the unsent draft, updates `aria-expanded`, and leaves one
`new-option-name` / `new-option-price` pair in the DOM. A real mobile
Chromium regression creates two groups, enters a draft in the first, switches
to the second, verifies the draft was cleared and only one accessible input
pair exists, then verifies PostgreSQL persisted the new option against
**only the selected group** and maintained integer-satang pricing.

This test is CI evidence, not a substitute for physical accessibility or
screen-reader acceptance on operator devices.


## Original catalog schema and RBAC foundation

Original: [CATALOG-FOUNDATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/CATALOG-FOUNDATION.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

## Scope
- PostgreSQL migration 008: `menu_categories` and `menu_products` with composite foreign keys bound to **tenant and store**; category slug unique within the store; immutable IDs.
- Product prices are **integer satang** (`bigint` in PostgreSQL), not JS floating-point baht or client-authored Order totals. Product listing uses JSONB which returns safe numeric values while the catalog price ceiling stays below JavaScript's safe integer limit.
- Database-enforced **FORCE ROW LEVEL SECURITY** on both tables; the `rcat_app` role may only SELECT under its transaction-local tenant scope, and never INSERT/UPDATE/DELETE directly.
- Catalog writes happen only in narrowly granted `rcat_private` SECURITY DEFINER functions. Each operation rechecks a server-verified session digest and current tenant/store membership in the **same transaction**. Only Owner/Manager can mutate; Owner/Manager/Cashier can read, Kitchen cannot.
- Category/product creation and changes to product availability produce tenant-scoped audit events, with data mutations in the same transaction.
- No Guest-facing menu or ordering links are public yet.

## Development-only endpoints

| Endpoint | Permission |
| --- | --- |
| `GET /api/tenants/:tenantId/stores/:storeId/catalog` | Authenticated Owner/Manager/Cashier |
| `POST /api/tenants/:tenantId/stores/:storeId/catalog/categories` | Owner/Manager, Origin + Session + CSRF |
| `POST /api/tenants/:tenantId/stores/:storeId/catalog/products` | Owner/Manager, Origin + Session + CSRF |
| `PATCH /api/tenants/:tenantId/stores/:storeId/catalog/products/:productId/availability` | Owner/Manager, Origin + Session + CSRF |

Example create category: `{"slug":"thai-food","name":"อาหารไทย"}`.
Example product: `{"categoryId":"<UUID>","name":"ข้าวผัด","priceSatang":8900}`.
Availability: `{"available":false}`. Sold-out products remain in merchant views, never incorrectly advertised as available.

## Security and test evidence
- Real PostgreSQL integration tests: tenant-isolated reads, restricted direct writes, cross-tenant function denial, cross-store/category composite FK rejection, negative satang check, and sold-out mutation.
- Real HTTP tests: authenticated category/product CRUD subset, CSRF denial, duplicate slugs, fractional/negative satang rejected, unauthorized/removed staff denial and cross-tenant catalog isolation.
- Existing `/api/ready` continues HTTP 503 and public Production Login remains hard-disabled.

## Not yet implemented (Issue #4 remains open)
Category/product full CRUD and price editing, photos and storage, modifier/option groups and add-ons, merchant image management, tables, secure Ordering QR issuance/rotation, per-visit Guest sessions, Guest menu browser view, content moderation and E2E mobile tests. **No Payment QR or bank transactions**; PromptPay per Order remains strictly G5. Order price snapshots are a separate immutable concern in #6.

## Design rationale
Do not infer that price updates to a catalog should mutate existing Orders; the later Order engine must record an immutable product/option price snapshot in satang. Also, an Ordering QR identifies a table/visit and is not a payment receipt.

## Modifier and signed satang foundation

Original: [PRODUCT-MODIFIERS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/PRODUCT-MODIFIERS.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

## Scope
- PostgreSQL migration 010 adds store/product-bound `menu_modifier_groups` and `menu_modifier_options`, composite foreign keys, tenant-scoped FORCE RLS, and restrictive `rcat_auth` SECURITY DEFINER mutation APIs.
- A group has a unique slug within a product, a Thai-capable display name, `minSelect` (0–8), `maxSelect` (1–8), and `minSelect <= maxSelect`. Limits: up to 10 groups per product and 30 options per group to bound abuse.
- An option has a name, availability, and **signed integer** `priceDeltaSatang` from -100,000,000 to +100,000,000. Negative deltas represent a discount/reduction, not a negative price charged to the customer.
- Only Owner/Manager of the matching Tenant and Store can create groups, add options or toggle availability; session and membership are rechecked inside PostgreSQL. All actual changes are audited atomically.
- Existing merchant catalog snapshot now returns `modifierGroups` and `modifierOptions` arrays with foreign keys for UI mapping.
- Existing guest visit resolver returns modifiers only for available products and only available options, without requiring a customer account. It never exposes the database token digest.

## Merchant API

| Method/path (prefix `/api/tenants/:tenantId/stores/:storeId/catalog/products/:productId/modifier-groups`) | Purpose |
| --- | --- |
| POST `/` | Create group: `{"slug":"extras","name":"เพิ่มท็อปปิ้ง","minSelect":0,"maxSelect":2}` |
| POST `/:groupId/options` | Add choice: `{"name":"ไข่ดาว","priceDeltaSatang":1500}` |
| PATCH `/:groupId/options/:optionId/availability` | Enable/disable choice: `{"available":false}` |

All merchant writes require Origin, authenticated Session and CSRF. Product/group IDs from another store or Tenant do not pass foreign-key and scope checks.

## Deliberately incomplete / release blockers
The **Order Engine (#6)** must validate the selected option IDs and group constraints against a transactionally consistent catalog snapshot, ensure a final nonnegative total, impose an order total cap, and record immutable product/option names and satang deltas in each Order row. Displaying modifiers alone is **not** checkout validation.

Required-group availability can become invalid if too few options remain. Future guest ordering must block submissions for such configurations and tell the store to correct them; current guest resolver exposes the group rules but does not create Orders.

No images, permanent table QR challenge, public mobile Guest UI or Payment has been implemented. Public Production authentication remains disabled; `/api/ready` remains HTTP 503. **PromptPay per Order is G5, last.**

## Tests
PostgreSQL and HTTP integration cover signed satang, invalid min/max, duplicate groups, cross-tenant writes/read, role denial, sold-out product and unavailable option filtering, audit events, and CSRF.
