# Inventory operations, recipes, stock allocation and dual control
Scope [#9](https://github.com/yiwssx/rcat-pos-system/issues/9) and accepted pilot [#81](https://github.com/yiwssx/rcat-pos-system/issues/81). Manual ledger foundation is extended by opt-in tracked recipes consumed on Merchant acceptance, no advance reservation, no automatic sold-out. Accepted/cancelled returns use frozen allocation; preparing/served can only return physically recoverable unconsumed stock via independent authorization. Stocktake uses a separate two-person version-checked count. No financial settlement or monetary refund follows from a stock movement. Original early statements about unimplemented allocation/returns were superseded by later sections; all evidence and future release scope remain in Issues.

Original inventory ledger: [INVENTORY-LEDGER](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/INVENTORY-LEDGER.md)

## Inventory Ledger and Recipes — G3 / #9

RCAT POS now has an **operational, manually maintained ingredient stock ledger**
that is scoped to each tenant and store. It is deliberately **not** an
automatic stock-allocation system, accounting ledger or Payment subsystem.

## Model and exact quantities

Migration `022_inventory_ledger_recipes.sql` introduces:

- `inventory_items`: unique ingredient names for a store, `g`, `ml` or
  `unit` units, a current exact `NUMERIC(18,3)` quantity and reorder level.
  New ingredients always start with **zero** balance.
- `inventory_movements`: immutable receipt or signed adjustment records,
  before/after balances, reason, actor, timestamp and a unique
  `(tenant_id,store_id,idempotency_key)`. Every change locks the ingredient
  row and rejects a negative balance. A replay with exactly the same key and
  payload returns the original movement without changing stock or duplicating
  audit; a conflicting replay fails.
- `inventory_recipe_components`: store-scoped association of an existing
  menu product and ingredient with an exact quantity required for one product.
  Setting quantity to `0` removes that ingredient from the recipe.

Decimal quantities travel over JSON as **strings**, validated at the NestJS
edge and once again in PostgreSQL. Angular uses BigInt scaled to thousandths
for display and low-stock warnings. There is no JavaScript floating-point
authority over inventory balances.

## Auth, tenancy and privacy

- `GET /api/tenants/:tenantId/stores/:storeId/inventory`
  reads a bounded recent 50-movement history, ingredients and recipes for
  an authorized owner, manager or kitchen staff member.
- `POST .../inventory/items` creates an ingredient (owner/manager only).
- `POST .../inventory/movements` records a receipt or manual adjustment,
  with exact quantity, reason and a cryptographically random UUID idempotency
  key (owner/manager only).
- `PUT .../inventory/recipes/:productId/items/:itemId` creates, changes
  or deletes one per-product ingredient quantity (owner/manager only).

Every mutation requires existing **Session, Origin and CSRF** defenses and
executes in a transactional PostgreSQL SECURITY DEFINER function that checks
the exact tenant/store/role. The runtime authentication roles have **no**
direct table grants; composite foreign keys prevent linking products or
ingredients belonging to another store. Changes append an audit event, but
no client controls actor IDs. The frontend role check is only UX; not a
security boundary.

## Critical limitations

**NO automatic Order consumption** is performed by this foundation. A QR
Order, fulfilment transition, cancellation or Bill currently leaves stock
untouched. Recipes describe planning intent only. Before adding automatic
decrement or low-stock sellout rules, a separate reviewed transaction must
cover multi-ingredient locking order, idempotent Order reservations,
cancellations/returns, shared stock across concurrent checkout devices,
modifier-specific recipes, inventory shortage policy and eventual consistency.

There is no stock valuation/cost of goods, purchase-order integration,
adjustment approval workflow, multi-store stock transfer, supplier
management, expiry/lots, recipe versioning, stocktake reconciliation or
payment/settlement accounting. The current ledger is **manual and
operational**, not suitable for posting audited financial statements.

## Tests

- `tests/db/inventory-ledger.sql`: creates a scoped ingredient, receipts
  2000.125 g, verifies replay does not duplicate an audit or mutate balance,
  adjusts -100.125 g, rejects negative balance, checks recipe 125.500 g
  preserves balance and zero removes recipe, verifies cross-tenant foreign
  item rejection, cashier denial, forged session rejection and no raw writes.
  Test fixture is rolled back.
- `apps/api/src/inventory/inventory.core.spec.ts`: rejects JSON
  floating-point, exponential/overprecision, negative receipts, malformed
  UUID keys, missing reasons and invalid recipe values.
- `scripts/smoke-inventory.mjs`: isolated CI-only NestJS HTTP test of
  Session/CSRF, replay, conflict, precise balance, recipe creation/deletion
  and other-tenant denial. Runs **after** legacy audit-count smoke tests.
- Merchant Angular tests cover BigInt precision, low-stock thresholds,
  strictly typed quantity input and lazy route loading.

Before production: add a finite item quota/pagination, high-volume
concurrent stock-change and recipe stress tests, low-bandwidth Browser E2E,
item/stocktake permissions review, audit retention and staged rollback/
backup exercises. Real OAuth/production auth and API readiness gates
remain blocked. **Payment/PromptPay per Order stays LAST G5 (#7).**


## Opt-in order acceptance allocation and frozen cancellation return

Original: [ORDER-STOCK-RESERVATION](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/ORDER-STOCK-RESERVATION.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This feature adds **optional product-level automatic ingredient consumption**
to the existing manual inventory ledger. Default: **OFF for every product**.
Previously submitted and historical Orders are not backfilled or deducted.

## Operational contract

- Each owner/manager explicitly configures a base ingredient recipe and
  reviews optional Modifier recipes before choosing **enable tracking** for a
  product. Enabling with no base recipe fails closed (409).
- Menu products not enabled remain 100% manual stock as before. A selected
  modifier with no configured ingredient components represents **zero extra
  usage**; configuring modifiers is a deliberate operator responsibility.
- An Order is always created in `submitted` state without any stock deduction.
  On the authorized `submitted → accepted` transition, a single PostgreSQL
  transaction acquires the Order row lock, locks all tracked product rows in
  UUID order (serializes recipe/config edits), then locks every required
  ingredient row in UUID order.
- Required quantity = (product base recipe + all selected Modifier option
  ingredient recipes) × **immutable Order line quantity**. Duplicate
  ingredients across multiple lines/options aggregate to one movement.
  The `option_snapshots` stored on the Order are authoritative: later changes
  to available options do not alter the historical Order.
- If **any** ingredient is short, missing, invalid, exceeds the ledger
  quantity cap or has no configured base recipe, the transition raises a
  conflict and **rolls back every stock mutation and the Order status**.
  There is no partially accepted Order or optimistic "accepted" frontend.
- A successful acceptance atomically writes each ingredient's new balance,
  a typed `order_consumption` movement, an immutable per-Order allocation
  quantity and an audit event. The existing status Audit and Outbox triggers
  still participate in the same transaction.
- `accepted → cancelled` returns exactly the quantities persisted in the
  original Order allocation, writes typed `order_return` movements and
  marks those allocations returned. Formula edits, opt-out, or altered Modifier
  metadata after acceptance **never** change what is returned.
- `submitted → cancelled` never moves stock; `preparing → served` does not
  move stock and, under existing workflow, Orders past `accepted` cannot be
  cancelled without a separate approved reversal policy.
- Existing Order status CAS + per-row locking makes repeated accept/cancel
  requests conflict rather than double-consume/double-return. The outbox
  remains the notification source; it never confirms Payment.

## Authorization

Read inventory: existing approved **owner, manager, kitchen** membership.
Configure tracked products and Modifier recipe components: **owner/manager
only** and exact tenant/store via restricted SQL SECURITY DEFINER routines.
Same-origin Session, Origin and CSRF are mandatory for PUT endpoints.
Runtime DB roles have **no raw ledger/table grants**. Composite foreign keys
prevent a product, Modifier, Order or ingredient referring across stores.

Endpoints added to existing Inventory API:

- `PUT /api/tenants/:tenantId/stores/:storeId/inventory/products/:productId/tracking`
  body `{"tracked":true|false}`
- `PUT /api/tenants/:tenantId/stores/:storeId/inventory/modifier-recipes/:productId/groups/:groupId/options/:optionId/items/:itemId`
  body `{"quantityPerProduct":"0.250"}` — `"0"` removes a component.

`GET .../inventory` adds `trackedProducts` and `modifierRecipes` and
returns mode `order_acceptance_opt_in` whenever ≥1 product is tracked.
Recent manual receipts/adjustments remain preserved, while automated
movements carry explicit `order_consumption`/`order_return` kinds.

## Remaining safety gates

- This is **commit-on-accept**, not a stock reservation at guest checkout.
  Multiple guests can submit Orders when ingredients are scarce; only orders
  that win acceptance are fulfilled. The Merchant Board must clearly show
  the shortage conflict and allow replenishment/retry.
- No automatic sold-out flag, recipe-version change approval, inventory
  reconciliation, waste/spoilage approval, negative-lot stock or tax valuation.
- Any return after `preparing`/`served` needs an explicit manager-approved
  exception and audit/refund policy; it is not enabled silently.
- Modifier ingredient mappings are optional. For allergen/food safety, recipes
  must be reviewed separately. Production signoff must include multi-device
  concurrent acceptance load tests and backup/restore on a separate staging DB.
- Payment/PromptPay is **not implemented** here and remains LAST in G5.

## CI

PostgreSQL test fixtures verify base+modifier exact consumption, frozen
returns after recipe mutation, default opt-out, CAS duplicate rejection,
insufficient shared ingredient rollback, replenishment and cross-tenant
permission denial. The test SQL is rolled back, leaving no production data.

## Post-preparation recoverable stock exceptions

Original: [EXCEPTION-STOCK-RETURNS](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/EXCEPTION-STOCK-RETURNS.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

**Status:** Operational inventory exception; **not** a refund, cancellation,
Payment, or PromptPay feature. This is for only unused and physically
recoverable ingredients when an Order is `preparing` or `served`.

## Strict physical policy

- Only `unused_unopened` (unopened stock) or
  `kitchen_error_unconsumed` (unused excess stock held safely) is eligible.
  The request must state evidence and quantities. **Never** return ingredients
  already cooked, mixed, contaminated, discarded, or consumed. Waste/spoilage
  is not a positive stock return.
- The original Order stays `preparing` or `served`; its immutable items,
  amount in satang, `payment_state=not_requested`, Bill and Outbox are unchanged.
  No cancellation or automatic refund is implied.
- Owner/manager starts a request; a **different** active owner/manager must
  approve or reject. Kitchen and cashier cannot authorize these corrections.
- A request is bound to one immutable `inventory_order_allocations` row.
  Approved cumulative returns cannot exceed that allocation's original
  `quantity`. The system does **not** recalculate from current recipes.
- Only one pending exception per Order/ingredient. The retry UUID and full
  payload are bound to the same actor; unchanged retries return their original
  result, even if already approved. Reuse with a different payload is a 409.
- Approval serializes on the Order row, then the request, then the ingredient.
  This is the same global Order-first lock order as status transition.
  PostgreSQL transactions atomically: verify a second identity and remaining
  allocation; lock the current stock balance; write exact positive
  `exception_return` movement, Stock Version trigger, final request state
  and immutable Audit event. Rejections only write state and Audit.
- A network timeout must be retried with the **same** UUID. Never submit a
  second request simply because the first confirmation was lost.
- Requests and reviews are tenant/store scoped by authenticated Session and
  restricted PostgreSQL SECURITY DEFINER routines. All write APIs require
  allowed Origin and CSRF. Underlying inventory/exception/movement tables
  remain inaccessible to runtime DB roles.

## API and Merchant UI

All endpoints are under
`/api/tenants/:tenantId/stores/:storeId/inventory`:

- `GET /exception-returns/:orderId`: authorized view of frozen ingredient
  allocations, exact previously approved/remaining quantities and recent
  pending/reviewed requests; `Cache-Control: no-store`.
- `POST /exception-returns/:orderId`: Owner/Manager request with
  `{itemId, idempotencyKey, quantity, category, reason}`; quantity is an
  exact decimal **string**, up to three fractional digits and 1e9 units.
  Reason is 10–200 trimmed characters.
- `POST /exception-returns/requests/:requestId/review`: another
  Owner/Manager submits `{approve:true|false}`. Same reviewer/same decision
  replay is idempotent; conflicting or self-review is 409.

In the Merchant Order Board, Owner/Manager users see
**คืนสต็อกกรณีพิเศษ** for orders marked preparing/served. The responsive
screen exposes original allocation, cumulative return, remaining quantity,
request form and separate review actions. UI eligibility is only UX:
PostgreSQL enforces actual permissions and quantities.

## Deliberately out of scope / release gate

- No returns for `submitted`, `accepted` or cancelled Orders. Existing
  `accepted → cancelled` automatic allocation return remains unchanged.
- No authorization based on client-supplied identifiers alone, no negative
  inventory, duplicate return movement, automatically restocked waste, or
  claim that a refund/payment was processed.
- No verified recipe-lot/expiry tracking or real kitchen proof-of-condition:
  users must inspect the physical goods. The category/reason/audit are
  controls, not proof of safe reuse.
- Before production: test multi-device simultaneous approvals, ingredient
  contention with Order acceptance and Stocktake, load, browser E2E, operator
  identity, audit retention and PostgreSQL backup/restore. Payment stays **G5
  LAST** and Production deployment is not authorized by this PR.

## Verification

- `tests/db/order-exception-stock-return.sql`: prepare an Order with tracked
  ingredients, deny pre-preparation and waste returns, verify client isolation,
  idempotent create/review, independent reviewer, exact partial and full
  return ceiling, audit/movement accounting and unchanged Order/Payment.
- `apps/api/src/inventory/inventory.core.spec.ts`: strict UUID, category,
  exact decimal and reason validation.
- `apps/merchant/src/app/app.spec.ts`: bounded milliquantity UI and scoped
  lazy route.
- `scripts/smoke-inventory.mjs`: HTTP Origin, CSRF and tenant/role checks.

Use ephemeral CI fixtures and do **not** deploy to Production with real
merchant funds.

## Physical stocktake and independent review

Original: [STOCKTAKE-DUAL-CONTROL](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/STOCKTAKE-DUAL-CONTROL.md). Earlier status and release statements are historical; they do not override the current scope or subsequent contracts.

This increment adds independently reviewed inventory stocktaking before public
launch. It does **not** change guest checkout, Payment, PromptPay or the
`submitted → accepted` automatic Order stock allocation introduced in #58.

## Operational workflow

1. **Owner/manager opens** a count for exactly one ingredient:
   `POST /api/tenants/:tenantId/stores/:storeId/inventory/stocktakes`
   with `itemId` and an opaque UUID `idempotencyKey`. PostgreSQL locks
   the ingredient, records exact baseline `on_hand` and monotonically
   increasing `stock_version`, then writes an audit entry.
   One nonterminal stocktake is allowed per ingredient.
2. **Owner/manager/kitchen staff submits** a physical count, exact
   nonnegative NUMERIC(18,3) string and explanation (3–200 characters):
   `POST .../stocktakes/:stocktakeId/count`. Submission is immutable
   and idempotently replayable by its original counter with the same value.
3. **A different owner or manager** reviews:
   `POST .../stocktakes/:stocktakeId/review` with `{"approve":true|false}`.
   The original counter may never approve or reject their own submission.
   Rejecting closes the count without updating stock, including for stale
   counts. Approving locks the ingredient and requires the current
   `stock_version` to match the captured baseline.
4. An approved nonzero difference updates the live ingredient balance,
   creates exactly one immutable `stocktake_adjustment` movement linked to
   the stocktake and appends a separate approval audit event. Approving an
   unchanged physical count records an approval audit without inventing
   a zero-value inventory movement. Network retries return the existing
   review result and never change the stock twice.

Every live stock movement, including receipts, adjustments, automatic Order
consumption and cancellation returns, changes `stock_version` through a
database trigger. Even if the balance changes away and later returns to
the same number, a pending count becomes **stale**. Stale approval fails
409 with no stock changes; reject and start a fresh count. This is
optimistic version locking, not an "eventually reconcile" overwrite.

## Security and data model

- Migration `024_stocktake_dual_control.sql`:
  `inventory_items.stock_version`, `inventory_stocktakes` (immutable
  count and auditable review), per-item partial unique constraint, exact
  quantity checks, and a single stocktake-backed ledger movement.
- The staff Session determines tenant/store/role inside restricted
  SECURITY DEFINER routines. Runtime `rcat_auth`/`rcat_app` do not have
  direct SELECT or write grants on stocktakes. All POST routes require
  validated Origin, CSRF and live Session; all responses are `no-store`.
- No Client identity, role, staff ID, baseline balance, expected version or
  movement delta supplied to a mutation endpoint is trusted; PostgreSQL
  derives those values. A counted amount cannot be negative, a correction
  cannot exceed 1 billion units in a single movement, and stock cannot
  exceed the existing 1 trillion-unit cap.
- A separate `GET .../stocktakes` returns only the 40 most recent
  store-scoped counts. The Angular screen uses role-scoped navigation,
  explicit status, quantities, reviewer IDs and confirmation dialogs.
- The system requires **two distinct approved staff identities** for
  final approval. A single-staff shop cannot self-approve a stocktake.
  Staff invitation and offboarding must be configured before rollout.

## Coverage and outstanding gates

`tests/db/inventory-stocktake.sql` tests a 1000.125→975.500 exact
adjustment, duplicate opening/submission/review, unauthorized self-review,
rejection, zero-delta approval, false-stability stale version detection
(change +10 and −10), denied cross-tenant access and immutable audit.
`scripts/smoke-inventory.mjs` additionally exercises real HTTP CSRF,
Session, scoped list and denied self-review. Vitest verifies exact
decimal/UUID inputs and Angular BigInt preview.

Before Production: mobile Browser E2E with two real Workspace accounts,
lock contention under many concurrent Order acceptances/receipts,
stocktake retention and export, operational stocktake/cycle-count policy,
staff review escalation, backup/recovery, real proxy/HTTPS and accessibility
signoff. This is **single-item stocktaking**; no multi-location stocktake,
blind count, barcode scan, offline count queue or financial valuation is
claimed. Payment/PromptPay remains LAST, G5 (#7).
