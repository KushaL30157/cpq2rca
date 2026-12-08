# Phase 22 — Contract migration design baseline

| | |
|---|---|
| Status | **Draft for review** · 2026-12-03. Documents only; nothing is built yet |
| Target | `cpq2rca` only (`00DdN000012SXAg`), Salesforce API v68.0 |
| Input | *CPQ2RCA Contract Migration Design v4* (review draft of 1 Dec 2026, repository baseline `45725fe`) |
| Decisions | D-110 … D-118 (D-118 approved 2026-12-03) in the [decision log](../DECISIONS.md) |
| Backlog | B20 (in progress), B25 … B32 in [Project-Summary.md](../Project-Summary.md) |
| Next | Phase 23: seed CPQ contract fixtures; Phase 24: native feasibility spike |

This document is the working baseline for contract migration. It keeps the v4 design's strategy:
- one CPQ Contract per job;
- historical Orders, then standard RCA assetization;
- no direct asset inserts;
- everything unsupported is blocked before any write.

It records your decisions and corrects v4 where the code or the org disagree with it (§8). It also replaces v4's C0–C7 / D0–D3 gates with repo phases 22–30 (§9).

## 1. Goal and scope

**Goal:** move each CPQ contract's entitlements into Revenue Cloud Advanced (RCA) lifecycle records in the same org:
- a new RCA Contract;
- historical Orders, created through RCA's own path;
- assets and their periods, created by RCA's assetization.

| In scope (whole track) | Out of scope |
|---|---|
| The selected contract's original order and committed amendments / cancellations (replayed, D-110) | Subsequent renewals; predecessor or successor contracts (no chain traversal) |
| Termed subscriptions, one-time products, bundles (first release, D-116) | Billing records, invoices, credits (D-113) |
| MDQ / ramps (after the first release) | Opportunity-contracted records and synthetic orders (they don't occur in this org: B27) |
| Tracking on `Migration_Batch__c` / `Migration_Job__c`, console Contracts tab | Any change to CPQ data other than the migrated marker (D-117) |

**Quote coexistence:** the Quotes tab, `/v1/migrations`, `/v1/reprices` and the quote job keys stay unchanged. The contract runner never calls the quote worker and never reprices.

## 2. Decisions (D-110 … D-118)

| Id | Decision |
|---|---|
| D-110 | **Full history replay.** The original order migrates as a backdated initial sale; every committed amendment and cancellation is replayed in order through RCA amend / renew / cancel (ARC) |
| D-111 | If RCA can't accept a backdated amendment or cancellation, contracts with amendments stay **blocked** (`ARC_REPLAY_UNSUPPORTED`). No flattening into one order, no today-dated replay |
| D-112 | A **new RCA Contract** is created per CPQ contract, keyed by `Legacy_CPQ_Contract__c`. The CPQ contract is not reused |
| D-113 | **Billing is out of scope.** Every run checks that activation and assetization created no billing records; if any appear, the job fails |
| D-114 | Test contracts are **seeded through the real CPQ flow**: quote → order → contracted order → contract → amend |
| D-115 | **No separate Preview / Approve.** Migrate Selected runs discovery and validation first, in the same job. A blocked job stops before any target write and shows its reason codes. A preview-only mode is backlog (B25) |
| D-116 | **First release:** contracts whose history is only the initial sale, containing termed subscriptions, one-time products and bundles. Amendments and cancellations come next (Phase 30, gated on Phase 24c); MDQ / ramps later. Anything else is blocked with a reason code |
| D-117 | The source CPQ contract gets **only a migrated marker** (`Migrated_To_RCA_Contract__c`). Freezing CPQ use of a migrated contract is a process rule |
| D-118 | A line with no contract link (one-time lines have no `SBQQ__Contract__c`) is **included** when its order is proven to belong to the contract and has no line of another contract. Otherwise it is `UNRESOLVED` and blocks the job |

## 3. Source discovery

### 3.1 Traversal, verified on real data
Read-only queries on contract **#00000100** (`800dN00000WjcjRQAR`, 2026-12-03) confirm the v4 §6.1 traversal:

```
Contract C1  800dN00000WjcjRQAR  #00000100  2026-12-01 .. 2027-11-30
 +-- SBQQ__Quote__c = Q-00672 (Type Quote, Ordered) --> Order #102 (Type New, Activated, 600)
 |      +-- I1 802dN00000EypIxQAJ  P-CPQ-SUB qty 1 @100  SBQQ__Contract__c = C1  -> SUB-0000000
 |      +-- I2 802dN00000EypIwQAJ  P-CPQ-ONE qty 1 @500  SBQQ__Contract__c = null -> Asset 02idN000004eflJQAQ
 +-- SBQQ__Order__c = Order #103                  <-- the LATEST order, not the original
 +-- Q-00673  MasterContract = C1, Type Amendment, Status Draft, Ordered = true --> Order #103 (Type Amendment, 400)
 |      +-- I3 802dN00000EynQpQAJ  P-CPQ-SUB qty 4 (delta)  RevisedOrderProduct = I1  "Quantity Increase"  -> SUB-0000001
 +-- SUB-0000000 qty 1 --> I1                     (completeness check passes)
 +-- SUB-0000001 qty 4, RevisedSubscription = SUB-0000000 --> I3 --> #103
 +-- I2.SBQQ__Asset__c --> P-CPQ-ONE asset (OrderProduct = I2, no contract link, no reverse units)

Expected scope: 2 orders, 3 commercial items, 2 entitlements
  P-CPQ-SUB: 1 from 2026-12-01, +4 by the amendment -> 5
  P-CPQ-ONE: 1 (one-time)
First release: blocked HAS_AMENDMENTS (D-116). Phase 30 replay fixture.
```

### 3.2 Discovery rules
| # | Rule |
|---|---|
| R1 | **Original order** = the Order whose `SBQQ__Quote__c` equals `Contract.SBQQ__Quote__c`. A contract that came from a renewal treats its own originating order as the initial sale (later phase, B29) |
| R2 | **Amendment / add-on orders** = Orders of quotes with `SBQQ__MasterContract__c` = the contract and type Amendment (or Quote, as a co-termed add-on whose lines must prove ownership). Quotes of type Renewal are **excluded**, with their Ids and the reason kept |
| R3 | `Contract.SBQQ__Order__c` is **only a candidate**: CPQ moves it to the latest order. `Order.ContractId` is null on CPQ orders; it stays a reconciling query only |
| R4 | **Commitment** = the quote's ordered flag + an Activated order + `Order.SBQQ__Contracted__c` + a resulting subscription or asset. Quote `SBQQ__Status__c` is not evidence (Q-00673 is "Draft" but ordered) |
| R5 | **All lines** of the included orders are read. Each line is classed IN_SCOPE, DEPENDENCY, OTHER_CONTRACT, UNRESOLVED or NON_COMMERCIAL. A header match alone never proves line ownership; lines with no contract link follow D-118 |
| R6 | **Completeness:** every subscription with `SBQQ__Contract__c` = the contract must map to a discovered order item (`SBQQ__OrderProduct__c`). Missing origin items and their orders are fetched and classified, repeating until nothing new is found |
| R7 | **Assets** come only from scoped items (`OrderItem.SBQQ__Asset__c`) and reverse links (`Asset.SBQQ__OrderProduct__c`, `SBQQ__RevisedAsset__c`, `SBQQ__RequiredBy*`). Same account or same SKU is never evidence |
| R8 | An order with a line of another contract is a **shared order**: `SHARED_ORDER`, blocked |
| R9 | Any query error, unreadable field, missing parent or size cap makes the result `DISCOVERY_INCOMPLETE`, and the job is blocked. Results are never silently truncated |
| R10 | Id lists are passed to SOQL in chunks (the current `soql_in` doesn't split, and `rest.query` is a GET) |
| R11 | `REVISES` links are followed only inside the selected contract. A `Renew` line's link to the previous contract is ignored, and that line is the renewal-origin contract's initial sale (D-126). Dates come from `OrderItem`, not from the quote (D-119, Phase 23) |

The query templates are v4 §5.2 and §6.1, run only with fields confirmed by Describe. Every field v4 assumes exists in `cpq2rca`. `SBQQ__SubscribedAsset__c` exists but has 0 rows, so coverage relationships are not seen in this org yet.

## 4. Entitlements, quantities and amounts
- **Lineage, not records:** an entitlement is one root order item plus its revisions (`SBQQ__RevisedOrderProduct__c`, `SBQQ__RevisedSubscription__c`). Two independent subscriptions of the same SKU are two entitlements.
- **Quantities:** amendment order items and subscriptions carry **deltas** (+4 above). The quantity in force is the running sum per entitlement, checked against the subscriptions at every boundary.
- **Event order:** effective date first; then the revision chain; then `CreatedDate` as a tie-breaker. #102 and #103 share the date 2026-12-01, so same-day events are normal here.
- **Money:** use `Decimal`, keep zero and null apart, and use half-open date intervals internally. Booked amounts come from the historical `OrderItem` (UnitPrice / TotalPrice); the target must keep them exactly, with no reprice.
- **Bundles:** keep the immediate parent (`SBQQ__RequiredBy__c`) and the root (`SBQQ__BundleRoot__c`), as v4 §10. Included zero-price components stay zero.

## 5. Target records and write sequence

| Target | Source / rule |
|---|---|
| Contract (new, D-112) | Account, start/end, term. `Legacy_CPQ_Contract__c` = CPQ Id. `SourceOrderId` = the new initial order (if the platform allows). Status ends **Activated** (all 12 RCA contracts in the org are Activated). Usage assignment as proven in Phase 24 |
| Order | One per source order: original = initial sale (backdated). `Legacy_CPQ_Order__c`, `Migration_Job__c`. Pricebook and dates from source. Never `SBQQ__Quote__c`, `SBQQ__Contracted__c` or `SBQQ__ContractingMethod__c` |
| OrderAction | Type values from Describe. The org shows **`Add`** / **`Amend`**; v4 said "New Sale" |
| OrderItem | RCA product via `Legacy_CPQ_Product__c` → default PSM → PBE (D-2 rule); historical quantity, UnitPrice, ServiceDate/EndDate; `Legacy_CPQ_Order_Item__c` |
| OrderItemRelationship | Bundle parent → child, with the relationship type from ProductRelatedComponent |
| Assets, AssetAction, AssetActionSource, AssetStatePeriod, AssetRelationship | **Created only by assetization.** Correlated through AssetActionSource → OrderItem |
| Source CPQ Contract | Only `Migrated_To_RCA_Contract__c` is set, as the last step (D-117) |

**Write sequence:**
1. Re-read the source fingerprint (`SystemModstamp`s of the scoped records). If it changed since discovery, stop.
2. Upsert the target Contract.
3. Create the Draft order graph (composite, all-or-none), recording each step in the journal first.
4. Read back the draft and compare it with the plan.
5. Activate the order.
6. Assetize, then observe completion.
7. Correlate the generated assets.
8. Phase 30 only: replay amendments through ARC.
9. Reconcile quantities and amounts per period; check for billing, DRO and CPQ side effects.
10. Activate the target contract and set the source marker.
11. Write the final status.

**Recovery:** journal every intent before its call. A timeout is an *unknown* result: set `RECOVERY_REQUIRED` and inspect the org, never resubmit blindly. Compensation deletes only drafts this job owns that were never activated. Nothing is deleted after activation.

## 6. Reason codes

| Code | Meaning | Lifted in |
|---|---|---|
| `HAS_AMENDMENTS` | The contract has committed amendments or cancellations | Phase 30 (if Phase 24c is GO) |
| `ARC_REPLAY_UNSUPPORTED` | Phase 24c proved backdated ARC isn't possible | — (D-111) |
| `SHARED_ORDER` | An included order has lines of another contract | B31 |
| `MDQ_NOT_SUPPORTED` | Segmented / MDQ subscriptions | B30 |
| `RENEWAL_ORIGIN_NOT_SUPPORTED` | The contract's original quote is a renewal | B29 |
| `EVERGREEN_NOT_SUPPORTED` | No end date / evergreen subscription | B29 |
| `UNMAPPED_PRODUCT` | No RCA product, PSM or PBE for a source product | Catalog fix |
| `UNRESOLVED_LINE` | A line's ownership can't be proven (D-118) | — |
| `LINEAGE_CONFLICT` | Revision cycle, conflicting ownership or quantities that don't add up | — |
| `DISCOVERY_INCOMPLETE` | Query error, unreadable field, missing parent or size cap | — |
| `SOURCE_CHANGED` | The source changed between discovery and the first write | Retry |
| `ASSET_CORRELATION_AMBIGUOUS` | Zero or several generated assets for one order item | — |
| `RECOVERY_REQUIRED` | Activation or assetization outcome unknown after a timeout | Manual inspection |
| `SIDE_EFFECT_DETECTED` | Billing, DRO / fulfillment or CPQ contracting records appeared | — (D-113) |

## 7. Salesforce and service surface
- **Tracking objects:**
  - `Migration_Batch__c.Type__c`: add `Contract Migration`.
  - `Migration_Job__c`: add `Source_Type__c` (blank = Quote), `CPQ_Contract__c`, `RCA_Contract__c`, `Stage__c`, `Order_Count__c`, `Asset_Count__c`.
  - **Job key = the raw 18-character Contract Id.** It fits the existing Text(18) unique `Idempotency_Key__c` and can't collide with quote Ids (`800…` vs `a0z…`). v4's `contract:<id>` would not fit.
- **New fields:** Contract `Legacy_CPQ_Contract__c` (unique external Id) and `Migrated_To_RCA_Contract__c`; Order `Legacy_CPQ_Order__c`, `Migration_Job__c`; OrderItem `Legacy_CPQ_Order_Item__c`.
- **New Apex:**
  - `ContractMigrationController`: `getContracts`, `startContractMigration` (maximum 20), `getContractBatchStatus`, `retryContractFailed`.
  - `ContractDispatchQueueable` → `callout:Migration_Service/v1/contract-migrations`.
  - The quote controller's retry, reprice and delete reject contract jobs.
- **LWC:** a `lightning-tabset` with the existing quote UI unchanged on the Quotes tab, plus a new `contractMigrationPanel`. It shows stage progress, blockers and the RCA contract link, and it never waits for a reprice.
- **Python:**
  - `POST /v1/contract-migrations` `{batchId, orgId, requestedBy, jobs:[{jobId, cpqContractId, attempt}]}` → 202 / 409.
  - Runs `run_contract_batch` in a new `app/contracts/` package, behind `contract_migration_enabled` and a contract fixture allowlist.
  - The org Id moves to config; it is hard-coded today at `main.py:91` and `tasks.py:34`.
  - Shared with the quote side: `SalesforceClient`, `BulkClient`, `rest`, `CapabilityCache`, `Catalog`, `status`, and the `WriteJournal` pattern.
- **Worker:** BackgroundTasks + SQLite stays for the dev org (D-47). The journal provides recovery. A durable queue is backlog (B28).

## 8. Changes to the v4 design

| # | v4 says | Correction | Evidence |
|---|---|---|---|
| 1 | `Contract.SBQQ__Order__c` = O1, the "direct fallback" | The original comes from `Contract.SBQQ__Quote__c` → Order. `SBQQ__Order__c` is only a candidate | #00000100 points to amendment #103 |
| 2 | Standalone (non-contracted) lines are included only under an approved policy | The policy is needed in the first release because one-time lines never carry `SBQQ__Contract__c`: D-118 | I2 on #102 |
| 3 | Quote status, order status and flags "corroborate" | Quote status is not evidence at all | Q-00673 is Draft but ordered |
| 4 | Job key `contract:<18-char Id>` | Use the raw Id; the field is Text(18) | `Idempotency_Key__c` metadata |
| 5 | OrderAction "New Sale" | Use Describe values (`Add`, `Amend` in this org) | 16 OrderAction rows |
| 6 | No mention of the CPQ package in the same org | Prove new Orders, OrderItems and Contracts don't trigger CPQ contracting or order-product logic | Phase 24a check |
| 7 | Billing and fulfillment reviews in general terms | Concrete check: no billing records (D-113) and no DRO / fulfillment start (`OrchestrationSbmsStatus`, `FulfillmentPlanId` exist on Order) | Order describe |
| 8 | Target Contract mapping in one line | Status path, `SourceOrderId`, term, usage assignment and activation order to be proven | Phase 24a |
| 9 | Preview job, preview hash approval, `previewContracts` | Dropped (D-115). The job re-reads its source fingerprint before the first write | Your decision |
| 10 | D0–D3 sign-off across 45 fixtures before any code | Vertical slices: each phase proves only the scenarios it delivers | Repo practice |
| 11 | Opportunity-contracted records and synthetic orders (F06/F07) in the main path | Backlog: this org contracts from orders | 0 contracted opportunities |
| 12 | Billing gates F38 / S6 | Replaced by the no-billing assertion | D-113 |
| 13 | A durable queue is required | Kept as backlog for the dev org; recovery comes from the journal | D-47, B5 |
| 14 | Jest in the acceptance matrix | No Node.js locally; Apex tests plus a manual console run | D-45, B4 |
| 15 | No fixture plan | Phase 23 seeds the fixtures; the org has one CPQ contract | Org profile |
| 16 | Repo hazards | Also: `soql_in` doesn't chunk; the org Id is hard-coded; `IdempotencyStore` has no request type; `run_batch` always reprices | Code review |
| 17 | Mapping_Snapshot__c truncation | A summary goes in the field; the full plan JSON goes in the service `data_dir` | — |
| 18 | Housekeeping | The v4 header says version 4, but the text says "Revision 3" and "references for revision 2". §4's queries repeat §5 | — |

## 9. Phases

| Phase | Content | Exit |
|---|---|---|
| 22 | This design baseline, decisions, backlog | You approve this doc |
| 23 | Seed CPQ contract fixtures (F01, F02, F05, mixed, F21–F23; for later: F08–F10, F12, F13, F15) + read-only profile script | Each fixture shows the expected CPQ lineage |
| 24 | Native spike with scripts: (a) historical initial sale + assetization + side-effect checks, (b) bundle → AssetRelationship, (c) backdated ARC amendment / cancel | Working payloads recorded; each scenario READY or BLOCKED; 24c decides Phase 30 |
| 25 | Metadata, Apex controller and dispatch, permission sets, quote guards | Apex tests green (new + existing) |
| 26 | Endpoint, discovery, scope, validation (read-only) | Offline tests (including #00000100 as a fixture); live discovery matches expected scope with zero target writes |
| 27 | Catalog resolver, plan, journal, Draft order loader | Draft orders match the plan; resume and partial-failure tests |
| 28 | Activation, assetization, correlation, reconciliation, marker | F01 / F02 / F05 / mixed migrate end to end; no duplicates on re-run; failure injection recovers |
| 29 | Bundles + LWC Contracts tab | All first-release fixtures migrate from the console; quote regression passes; blocked fixtures show the right code |
| 30 | Amendment / cancel replay (if 24c is GO) | F08–F12 and #00000100 reconcile; otherwise the blocker is recorded |

## 10. Open items to prove in Phase 24
1. Which fields and values a backdated **initial-sale** Order, OrderAction and OrderItem need, and whether a usage assignment is required on the Order and the Contract.
2. Whether activation assetizes by itself, or `actions/standard/createOrUpdateAssetFromOrder` is needed, and how completion is observed (request Id → which record).
3. That CPQ triggers leave the new records alone, and that no billing or DRO records appear.
4. That prices stay exactly as written (no reprice on activation).
5. A bundle order with OrderItemRelationship → AssetRelationship. Neither object has been used in this org yet.
6. Backdated **ARC** amend and cancel on a migrated asset at the CPQ amendment date (Salesforce documents backdating only for initial sales).
