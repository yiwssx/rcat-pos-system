# Interaction design, visual evolution and acceptance
Current owner direction remains the [Modern Expressive refinement](UI-MODERN-PASTEL-SAAS.md) and pinned [Spartan-first contract](SPARTAN-IOS-MIGRATION.md); all earlier palettes are superseded. [#102](https://github.com/yiwssx/rcat-pos-system/issues/102), [#13](https://github.com/yiwssx/rcat-pos-system/issues/13) and [#81](https://github.com/yiwssx/rcat-pos-system/issues/81) hold the accepted scoped work, not a fresh visual queue. No new features, roles, dependencies, CSS layers, payment or runtime changes follow from this documentation.

## Durable interaction and acceptance rules
- Single origin, role-scoped Customer/Merchant/Admin, existing server authority. Guest menu → modifiers → cart → checkout/tracking; staff workspaces prioritize actionable Orders, tables/catalog/inventory and meaningful alerts, with scoped admin access. Preserve every loading/error/retry/offline/expired QR/foreign tenant/stock shortage/destructive confirmation path.
- Use official Helm + semantic Tailwind, shared theme and self-hosted Thai font, compact adaptive workspace, readable real totals, tabular numerals, explicit status not color alone. No handmade lookalikes, new page style files, extra framework, or hiding overflow to make tests pass.
- Required text contrast ≥7:1, control and meaningful icons ≥3:1, 44 CSS px target, keyboard/focus/dialog restoration, 200% text resize and six widths 320/390/768/1024/1366/1920. Actual 320px reflow and real Thai wrapping; no clipping, cart price hiding or accidental horizontal page overflow. Intentional local table scroll only.
- Actual browser capture with commit and viewport, existing affected CI, synthetic test identity only, no financial/customer secrets. Screenshot/CI evidence is not owner UAT; do not rerun when exact evidence already proves unchanged scope.
- Asset provenance: owner-uploaded original RCAT_POS_System_512x512.png, 14 Nov 2026; committed 96×96 WebP derivative in each app public directory. Do not advertise it as 512px maskable PWA icon or recreate official crest. Original V6 source record gives asset and component details.

## Superseded designs and why
| Direction | Historical decision | Durable evidence |
| --- | --- | --- |
| UX-01–06 initial plan & reference baseline | early orange theme, navigation and density reviewed | responsive hierarchy and adverse-state requirements preserve scope |
| V5 | rejected by owner despite tests | proof of why visual UAT matters |
| V6 Workbench / Spartan rollout | brand and Brain bridge foundation; visual styles retired | official logo provenance; bridge not full Helm |
| V7 Warm Modern | rejected by owner | prior palette not active |
| V8 RCAT Signature / Clarity First | superseded by A+B Hybrid | six-width contrast/reflow acceptance preserved |
| Modern Pastel A+B / Expressive refinement | current owner direction | canonical current tokens remain in the dedicated specification |

## Guest mobile ordering journey

Original contract: [UX04-MOBILE-ORDERING](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UX04-MOBILE-ORDERING.md). Historical implementation/CI statements describe that increment, not live status. Where later policy above conflicts, later policy takes precedence.

Issue: #5. Existing plan: [UX-REDESIGN-PLAN.md](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UX-REDESIGN-PLAN.md).
Scope: Customer QR menu only. Store intake toggle, Order pricing and Payment logic are untouched.

## Design reference, not a copy

- [Apple HIG Layout](https://developer.apple.com/design/human-interface-guidelines/layout): content safe areas, responsive adaptive layouts, readable controls and margins.
- [Apple HIG Tab Bars](https://developer.apple.com/design/human-interface-guidelines/tab-bars): reserve tabs for actual destinations, not add-to-cart actions. This guest flow needs one main menu and focused sheets, **not** a decorative tab bar.
- [Toast Online Ordering FAQ](https://support.toasttab.com/en/article/Online-Ordering-FAQ): fast search and compact mobile menu navigation. Use native dialog product/cart sheets, not an external POS component.
- Historical orange/white palette is superseded; preserve original branding and use the current approved palette. No third-party artwork, trademarks or proprietary templates.

## Journey

Entry: existing static per-table QR (when merchant intake is open), or existing short-lived staff visit link. No login.

1. Header shows store name and table, with independent **ติดตามออเดอร์** route.
2. Search + swipeable category chips -> compact photo/menu cards -> one primary Add button.
3. Items with modifier groups open a **native product detail dialog** so required/optional options do not expand every card. Quantity selector is capped before adding; existing `addToCart` domain validation runs for each requested quantity.
4. Sticky, thumb-accessible cart button shows item count and **estimated** amount. A native cart dialog displays lines, quantities and the only Checkout action.
5. Checkout still calls scoped cart review and server-authoritative Order submission with the existing idempotency key. No Payment confirmation is implied.

## Explicit adverse paths / states

- **Store closed:** existing friendly notice and retry; server-side checkout rejects new Orders.
- **No/expired QR:** existing guest error with retry or rescan copy; do not expose tokens in URL.
- **Offline:** disable Checkout; keep cart in memory; never auto-submit after reconnect.
- **Stale products/options:** dialog validates selections; existing pre-submit review rejects stale prices or names.
- **Repeat click/retry:** existing deterministic idempotency and request busy state.
- **Empty catalog/search:** empty state with an editable search and category choices.
- **Input accessibility:** 44px controls, visible focus, keyboard-operable chips and native dialog focus/ESC restoration.
- **Unverified Payment:** bottom copy says estimates only; no PromptPay calls or paid success message.

## Evidence / acceptance boundary

- Existing Nx frontend unit/typecheck and affected-project Prettier via Workspace Quality.
- Existing Browser/HTTP E2E updated for category keyboard navigation and product/cart dialog, 320px menu scroll bounds, offline Order blocking, checkout and tracking.
- Existing Local Compose browser E2E updated for real QR open/closed and Guest cart dialog before submitting, without duplicating an external synthetic database load.
- Screenshots under CI are **synthetic**. Physical iOS Safari/Android devices, 200% text/zoom and weak network need targeted owner acceptance before claiming full UX signoff.
- No domain, staging host, PostgreSQL, payment, DNS, auth or production change.

## Original source records

- [UX-REDESIGN-PLAN](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UX-REDESIGN-PLAN.md)
- [UX-REFERENCE-BASELINE-2026-11-13](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UX-REFERENCE-BASELINE-2026-11-13.md)
- [UX04-MOBILE-ORDERING](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UX04-MOBILE-ORDERING.md)
- [VISUAL-REDESIGN-V5](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/VISUAL-REDESIGN-V5.md)
- [UI-V6-POS-WORKBENCH](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UI-V6-POS-WORKBENCH.md)
- [UI-V6-SPARTAN-ROLLOUT](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UI-V6-SPARTAN-ROLLOUT.md)
- [UI-V7-WARM-MODERN](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UI-V7-WARM-MODERN.md)
- [UI-V8-RCAT-SIGNATURE](https://github.com/yiwssx/rcat-pos-system/blob/eeffa047287914ec3440c0b380b97be2ce159ad0/docs/UI-V8-RCAT-SIGNATURE.md)
