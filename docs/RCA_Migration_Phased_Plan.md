# CPQ → RCA Quote Migration: Phased Execution Plan

**Spec:** [RCA_Python_Migration_Build_Prompt.md](RCA_Python_Migration_Build_Prompt.md). Section numbers below (§4.1, §6.3 …) point to that spec.
**Target org:** `cpq2rca`, `https://cpq2rca-dev-ed.develop.my.salesforce.com`, org Id `00DdN000012SXAg`, API 68.0
**Org analysed:** 2026-11-24

This file is the execution and tracking plan. The spec stays the source of truth for architecture and mapping. Where the org forced a correction, it is listed in §3 (D-1 … D-10).

---

## 1. Progress tracker

| # | Phase | Layer | Depends on | Status |
|---|---|---|---|---|
| 0 | Org readiness, gates and spikes: [doc](phases/Phase-00-Org-Readiness.md) | Org config | — | ✅ 2026-11-24 |
| 1 | Custom fields on standard objects: [doc](phases/Phase-01-Custom-Fields.md) | SF metadata | 0 | ✅ 2026-11-24 |
| 2 | Tracking objects (Batch / Job): [doc](phases/Phase-02-Tracking-Objects.md) | SF metadata | 1 | ✅ 2026-11-24 |
| 3 | Security, integration user, credentials: [doc](phases/Phase-03-Security-Integration.md) | SF metadata + setup | 2 | ✅ 2026-11-24 |
| 4 | Test data seeding (§10): [doc](phases/Phase-04-Test-Data.md) | SF data | 1 | ✅ 2026-11-24 |
| 5 | Apex: console controller, basic, no eligibility yet (D-39): [doc](phases/Phase-05-Apex-Controller.md) | Apex | 2, 4 | ✅ 2026-11-24 |
| 6 | Apex: dispatch Queueable: [doc](phases/Phase-06-Dispatch-Queueable.md) | Apex | 3, 5 | ✅ 2026-11-24 |
| 7 | LWC Migration Console, basic (D-44): [doc](phases/Phase-07-LWC-Console.md) | LWC | 5, 6 | ✅ 2026-11-24 |
| 8 | Python gateway, basic (BackgroundTasks, no Celery/Docker yet; D-47): [doc](phases/Phase-08-Python-Gateway.md) | Python | — | ✅ 2026-11-24 |
| 9 | Python Salesforce clients, basic (auth, bulk, rest): [doc](phases/Phase-09-Salesforce-Clients.md) | Python | 3, 8 | ✅ 2026-11-24 |
| 10 | Pipeline pure logic: validate + transform, basic: [doc](phases/Phase-10-Validate-Transform.md) | Python | 8 | ✅ 2026-11-24 |
| 11 | Pipeline I/O: extract, load A–D, callback, basic: [doc](phases/Phase-11-Pipeline.md) | Python | 9, 10 | ✅ 2026-11-25 |
| 12 | End-to-end acceptance + docs, basic: [doc](phases/Phase-12-E2E-Acceptance.md) · [summary + backlog](Project-Summary.md) | All | 1–11 | ✅ 2026-11-25 |
| 13 | Container & cloud hosting, basic: doc and code on branch `phase13-docker-hosting` (not merged) | Python / ops | 8–12 | ⏸ 2026-11-26 parked: CI green, hosting decision deferred |
| 14 | RCA reprice: API research, org tests, Python design proposal: [doc](phases/Phase-14-Reprice-Research.md) | Research / design | 1–12 | ✅ 2026-11-26 |
| 15 | Reprice implementation: automatic after each batch + `POST /v1/reprices` backfill, basic: [doc](phases/Phase-15-Reprice-Implementation.md) | Python + SF metadata | 14 | ✅ 2026-11-26 |
| 16 | Reprice status in the console, response-based success (sync + async), 500-quote E2E: [doc](phases/Phase-16-Reprice-Status-E2E.md) | Python + SF metadata + LWC | 15 | ✅ 2026-11-26 (MB-00023: 500/500 in 8 min 49 s) |
| 17 | "Reprice Selected" button (Reprice batch) + Migration / Reprice Status filters: [doc](phases/Phase-17-Reprice-Button.md) | Apex + LWC + SF metadata | 16 | ✅ 2026-11-26 (MB-00024) |
| 18 | Complex quote research: [doc](phases/Phase-18-Complex-Quote-Research.md) | Research | 12 | ✅ 2026-11-27 |
| 19 | Quote data migration (shapes, bundles, attributes, ramps; default-off): [design](phases/Phase-19-Quote-Migration-Design.md) · [field inventory](phases/Phase-19-Field-Inventory.md) | Python + SF data | 18 | ✅ 2026-11-30 |
| 20 | Bundles with ramped children: [doc](phases/Phase-20-Ramped-Bundle-Design.md) | Python | 19 | ◐ operator console acceptance pending |
| 21 | Partial subscription terms (A4/A5) | Python | 19 | ⛔ reverted (D-109) |
| 22 | **Contract migration** design baseline (review of v4 design, D-110…D-118): [doc](phases/Phase-22-Contract-Migration-Design.md) | Design | 19 | ◐ 2026-12-03 draft for review |
| 23 | Contract: CPQ contract fixtures + read-only profile: [doc](phases/Phase-23-Contract-Fixtures.md) | SF data | 22 | ✅ 2026-12-03 (12 fixtures, verify 16/16) |
| 24 | Contract: native spike (initial-sale order, assetization, bundle, backdated ARC): [doc](phases/Phase-24-Native-Spike.md) | Org spike | 23 | ✅ 2026-12-03 (24a/24b READY; 24c open → Phase 30) |
| 25 | Contract: tracking metadata, Apex controller + dispatch, quote guards: [doc](phases/Phase-25-Contract-Metadata-Apex.md) | SF metadata + Apex | 24 | ✅ 2026-12-03 (34/34 Apex tests) |
| 26 | Contract: endpoint, discovery, scope, validation: [doc](phases/Phase-26-28-Contract-Pipeline.md) | Python | 25 | ✅ 2026-12-03 |
| 27 | Contract: plan + Draft order loader (legacy keys instead of a journal): [doc](phases/Phase-26-28-Contract-Pipeline.md) | Python | 26 | ✅ 2026-12-03 |
| 28 | Contract: activation, assets, price check, E2E: [doc](phases/Phase-26-28-Contract-Pipeline.md) | Python | 27 | ✅ 2026-12-03 (6 migrated, 3 blocked) |
| 29 | Contract: LWC Contracts tab (bundles done in 26-28) — first release: [doc](phases/Phase-29-Contracts-Tab.md) | LWC | 28 | ✅ 2026-12-03 deployed; browser click-through pending |
| 30 | Contract: amendment / cancel / net-new / bundle-add replay: [doc](phases/Phase-30-Amendment-Replay.md) | Python + SF metadata | 29 | ✅ 2026-12-03 (7/7 amended contracts, timelines = CPQ) |
| 31 | Contract: MDQ / ramp contracts (annual MDQ, several series; ramped bundles blocked, B33): [doc](phases/Phase-31-MDQ-Ramp-Design.md) | Python + SF data | 30 | ✅ 2026-12-03 (4 MDQ contracts, amounts = CPQ) |
| 43 | **Product migration D1**: products, static bundles, basic selling models, catalog categories, price books and entries (D-190…D-205): [doc](phases/Phase-43-Product-Migration-D1.md) | Python + SF metadata + Apex + LWC | 19, 36 | ◐ 43g deployed, 43h live catalog, quote, and console checks passed, configurator and Evergreen acceptance pending |
| 44 | **Automation scope in the console**: record pages for the automation window (44a, done), choose scope objects in the console, exclusion help, confirmation before a windowed batch (D-206…D-219): [doc](phases/Phase-44-Automation-Scope-UI.md) | Python + Apex + LWC + SF metadata | 41 | ◐ 44a deployed, 44b spike passed, 44c preview endpoint built, 44d Apex controller deployed and checked live, 44e settings modal and 44f confirmation deployed (2026-12-17); D-206…D-219; 44g live check next |

Status legend: ☐ not started · ◐ in progress · ✅ done (all exit tests pass) · ⛔ blocked · ⏸ parked (built, decision deferred)

**Parallel tracks**
- **Salesforce:** 1 → 2 → 3 / 4 → 5 → 6 → 7
- **Python:** 8 → 10 can start on day 1. Phase 9 needs the integration user and JWT app from Phase 3.

A phase is ✅ only when all of its **Exit tests** pass and the result is noted in `DECISIONS.md`.

---

## 2. Org gap analysis (cpq2rca)

### 2.1 What already exists ✅

| Area | Finding |
|---|---|
| Packages | Salesforce CPQ `SBQQ` 262.0 installed. RCA objects are present: `Quote` (label "RCA Quote"), `QuoteLineItem`, `ProductSellingModel`, `ProductSellingModelOption`, `QuoteLineRelationship` |
| CPQ source fields | **All** fields read by §6/§7 exist on `SBQQ__Quote__c` and `SBQQ__QuoteLine__c`, plus `Product2.SBQQ__SubscriptionType__c`. Note: `SBQQ__PricebookId__c` is **Text**, not a lookup. `SBQQ__NetTotal__c`, `SBQQ__EffectiveQuantity__c` and `SBQQ__Effective*Date__c` are formulas (read-only, fine) |
| RCA standard target fields | All §6.2 Quote fields and §6.3 QLI fields exist and are createable, **except** `QuoteLineItem.ProductSellingModelId`, which is read-only (see D-2). `SubscriptionTermUnit` and `PricingTermCount` are also read-only but are not mapped |
| Status mapping | All 7 CPQ statuses (Draft, In Review, Approved, Denied, Presented, Accepted, Rejected) exist in RCA `Quote.Status`, so it is a 1:1 copy |
| Picklists | `QLI.BillingFrequency` includes `Annual`; `QLI.PeriodBoundary` includes `Anniversary` |
| Catalog | 317 Product2, 306 PBE, 9 selling models (OneTime / TermDefined / Evergreen), 273 PSMO. Only the Standard Price Book exists (`01sdN000006X5QTQA0`) |
| Multi-currency | **Enabled.** USD (corporate), AUD, CAD, CHF, EUR, GBP, JPY |
| Licenses (free) | Salesforce Integration 1 · Salesforce API Integration PSL 1 · Salesforce CPQ License 20 (0 used) · Revenue Cloud User 8 · Salesforce 18 |
| Existing data | 1 CPQ quote (`Q-00000`, Draft, USD) with 1 line; 4 RCA Quotes, 7 QLIs; 4 Opportunities, 7 Accounts, 5 Contacts |

### 2.2 What must be created ❌ (none of it exists today)

| Type | Item | Phase |
|---|---|---|
| Field | `Quote`: `Legacy_Quote__c`, `IsMigrated__c`, `Payment_Term__c` (Text 255, new field per D-5), `Adjustment__c` | 1 |
| Field | `Quote.Migration_Job__c` (Lookup; needs the object first) | 2 |
| Field | `QuoteLineItem`: `Legacy_Quote_Line__c`, `CPQ_Final_Price__c`, `CPQ_Discount__c` | 1 |
| Field | `Product2`: `Legacy_CPQ_Product__c` (Lookup to Product2) | 1 |
| Object | `Migration_Batch__c` and `Migration_Job__c`, with all §4.2 fields | 2 |
| Security | Permission Sets `Migration_Console_User` and `Migration_Integration`; External Credential + Named Credential `Migration_Service`; External Client App (JWT); integration user | 3 |
| Apex | `MigrationEligibilityService` (new helper), `MigrationConsoleController`, `MigrationDispatchQueueable`, and their tests | 5 / 6 |
| LWC | `migrationConsole`, plus a Lightning App Page/Tab to host it | 7 |
| Data | §10 test set (only 1 CPQ quote exists today); a QLI validation rule for Q5 (the org has **no** Quote/QLI validation rules) | 4 |
| Python | The whole `migration-service/` folder (does not exist) | 8–11 |

Existing names that are **not** reused (no conflicts):
- Org Named Credentials: `BillingSystemNC`, `LogisticsSystemNC`, `OrderFulfillmentSystemNC*`, `RLM_MockTax`
- Org permission sets: `RLM_*`

The local project is empty (`force-app/` has no metadata), so everything is new source.

### 2.3 Existing org automation that touches migrated records ⚠

| Automation | Effect on migration | Handling |
|---|---|---|
| Flow `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` (Quote, after **create**) | Overwrites Billing/Shipping and `BillToContactId` with the Opportunity Account's address | **Accepted (D-4).** Kept as is |
| Flow `Quote_Before_Save_Set_Description` (Quote, before create) | Sets `Description = 'Claude-Description Added'` | Harmless; ignored |
| Trigger `RLM_QuoteLineItemRampTrigger` → `RLM_QuoteLineItemDiscountUpliftHandler` | On insert, sets standard `Discount = 0` and `UnitPriceUplift = 0` when `QuoteLineGroupId` is null | Confirms §6.3: **never** map standard `Discount`; use `CPQ_Discount__c` and `UnitPrice = NetPrice` (D-6) |
| Trigger `RLM_QuoteLineItemRampTrigger` → `RLM_QuoteLineItemRampModeHandler` | Clears `RLM_RampMode__c` when there is no group | No impact |
| Trigger `RLM_QuoteItemTrigger` (before insert) | Acts only when `QuoteActionId` is set | No impact |
| `SBQQ` triggers `ProductBefore` / `ProductAfter` on Product2 | Fire when `Legacy_CPQ_Product__c` is set on RCA products | Watch for errors in Phase 4 |

---

## 3. Decisions and spec corrections (copy these into `DECISIONS.md`)

| Id | Decision | Why |
|---|---|---|
| D-1 | Target org is `cpq2rca`. Set `SF_API_VERSION=v68.0`, not the v66.0 in §5.2 | It matches `sfdx-project.json` (`sourceApiVersion` 68.0) and the org |
| D-2 | **Selling model:** use the PSMO with `IsDefault = true` for the RCA product. **PBE:** match on (`Product2Id`, `Pricebook2Id`, `CurrencyIsoCode`, `ProductSellingModelId` of that PSMO). Try the resolved pricebook first, then the standard one. If the product has no PSMO, use the PBE whose `ProductSellingModelId` is null. Otherwise → `PBE_NOT_FOUND`. **Never send a `ProductSellingModelId` column on QLI**: it is read-only and is derived from the PBE. `SellingModelType` (used for the BillingFrequency rule in §6.3) comes from the default PSMO | Each product has 2–4 PSMOs and one PBE per PSM. Checked: all 248 products that have PSMOs have exactly 1 default (0 have more than one), and 34 PBEs have no PSM |
| D-3 | **Currency:** map `Quote.CurrencyIsoCode = SBQQ__Quote__c.CurrencyIsoCode`. The PBE lookup must match the currency | Multi-currency is on, and a QLI whose PBE currency differs from the Quote's is rejected |
| D-4 | **Address flow:** keep the CPQ address columns in the Quote CSV, as in §6.2. On create, the org flow overwrites them with the Opportunity Account address. Acceptance tests do **not** check the address | Decision: accept the overwrite. Edge case: when a leftover non-finalized quote is re-upserted (update path), the flow does not fire, so the CPQ address stays |
| D-5 | Create a new `Quote.Payment_Term__c` Text(255). Do not reuse `RLM_Payment_Terms__c` | That picklist has only Net 30/45/60/90; CPQ also uses "Due on receipt" and "Net 15" |
| D-6 | Never write standard `QuoteLineItem.Discount` | The org trigger forces it to 0 when the line has no group |
| D-7 | Name-match fallback (§6.1 step 2): if more than 1 RCA product has the same Name → `PRODUCT_NOT_MAPPED` with the message "ambiguous name (n matches)" | Duplicate names exist, e.g. "Generic Component A" ×6, "Rear Door" ×3 |
| D-8 | `SBQQ__PricebookId__c` is Text. Use it only if it is a valid 15/18-char Id starting with `01s`; otherwise fall back to the Opportunity pricebook, then the standard one | Field type check |
| D-9 | The "current Apex `aggregateLifecycleFinancials`" is **not in this org**. The §6.3 tables are the only source of truth | Searched every non-namespaced Apex class body |
| D-10 | `Migration_Job__c.CPQ_Quote__c` is a Lookup to a managed object, which is allowed. `Product2.Legacy_CPQ_Product__c` is a self-lookup | Metadata check |
| D-11 | Integration user gets a **full Salesforce license** | Decided in Phase 0 |
| D-12 | Stage B needs **no** insert/update split: re-upserting unchanged create-only values succeeds; a changed value fails only that line (`INVALID_FIELD_FOR_INSERT_UPDATE` → `SF_LOAD_ERROR` → compensation) | Phase 0 spike S4/S4b |

D-13 onwards (sharing, permission set, licensing, reparenting, Recycle Bin behaviour …) are recorded in **[DECISIONS.md](DECISIONS.md)**. That file is the authoritative decision log from Phase 0 onward.

---

## 4. Phases

### Phase 0: Org readiness, gates and spikes
> ✅ **Done 2026-11-24.** Results are in [phases/Phase-00-Org-Readiness.md](phases/Phase-00-Org-Readiness.md):
> - CPQ is site-licensed (D-16).
> - Spikes S1–S8 passed: PSM is derived from the PBE (D-2), re-upsert is safe (D-12), and a soft delete does not block re-migration (D-20).

**Goal:** prove the risky assumptions before writing any code.

**Tasks**
1. **CPQ license gate.** Confirm that a non-admin user can read `SBQQ__*`. Assign the `Salesforce CPQ License` PSL where needed; 0 of 20 are used today.
2. **Integration user license (D-11).**
   - Option A is `Salesforce Integration` + `Salesforce API Integration` PSL.
   - If that license cannot hold the CPQ and Revenue Cloud PSLs, use option B: a full `Salesforce` license (18 free).
3. **Spike: Bulk upsert of QLI on existing rows (D-12).**
   - `QuoteId`, `Product2Id` and `PricebookEntryId` are create-only.
   - Upsert a QLI CSV twice with the same `Legacy_Quote_Line__c` and check whether the second run fails with `INVALID_FIELD_FOR_INSERT_UPDATE`.
   - If it fails: in Stage B, split the rows into new lines (all columns) and existing lines (omit create-only columns).
   - The spike needs the Phase 1 fields, so run it right after Phase 1 if needed.
4. **Spike: PSM derivation (D-2).** Insert one QLI with a PBE that has a PSM and check that `ProductSellingModelId` is populated automatically.
5. Check the max length of `Quote.Name` for the 80-char truncation rule.

**Exit tests**
- [ ] Each gate and spike has a written result in `DECISIONS.md`
- [ ] D-11 and D-12 are filled in
- [ ] No open blockers

---

### Phase 1: Custom fields on standard objects
> ✅ **Done 2026-11-24.** See [phases/Phase-01-Custom-Fields.md](phases/Phase-01-Custom-Fields.md). FLS comes from the new `Migration_Admin` permission set (D-15).

**Deliverables**
- `force-app/main/default/objects/Quote/fields/`: `Legacy_Quote__c`, `IsMigrated__c`, `Payment_Term__c`, `Adjustment__c`
- `force-app/main/default/objects/QuoteLineItem/fields/`: `Legacy_Quote_Line__c`, `CPQ_Final_Price__c`, `CPQ_Discount__c`
- `force-app/main/default/objects/Product2/fields/`: `Legacy_CPQ_Product__c`
- Admin FLS through a temporary permission set; the final FLS comes from the Phase 3 permission sets

**Exit tests**
- [ ] `sf project deploy start --dry-run` passes, then the deploy succeeds
- [ ] Describe shows `Legacy_Quote__c` and `Legacy_Quote_Line__c` with `externalId = true` and `unique = true`
- [ ] Inserting 2 Quotes with the same `Legacy_Quote__c` → `DUPLICATE_VALUE`

---

### Phase 2: Tracking objects
> ✅ **Done 2026-11-24.** See [phases/Phase-02-Tracking-Objects.md](phases/Phase-02-Tracking-Objects.md). Master-Detail is reparentable (D-18); batch sharing is Public Read/Write (D-13).

**Deliverables**
- `Migration_Batch__c`:
  - Auto Number `MB-{00000}`
  - `Status__c` picklist
  - `Requested_By__c`, `Submitted_At__c`, `Completed_At__c`, `Dispatch_Response__c`, `Service_Request_Id__c`
- `Migration_Job__c`:
  - Auto Number `MJ-{000000}`, Master-Detail to the batch
  - every §4.2 field, including `Idempotency_Key__c` (unique, externalId)
- Batch roll-ups:
  - `Total_Jobs__c` (COUNT)
  - `Succeeded_Jobs__c` (COUNT where Status = Succeeded)
  - `Failed_Jobs__c` (COUNT where Status = Failed)
- `Quote.Migration_Job__c` lookup
- Tabs and list views (optional)

**Exit tests**
- [ ] Create a batch with 3 jobs by anonymous Apex → roll-ups read 3 / 0 / 0
- [ ] Set one job to Failed → 3 / 0 / 1
- [ ] A duplicate `Idempotency_Key__c` is rejected

---

### Phase 3: Security, integration user, credentials
> ✅ **Done 2026-11-24.** See [phases/Phase-03-Security-Integration.md](phases/Phase-03-Security-Integration.md).
> - JWT login works, and the integration user's Bulk API read/write is proven.
> - The build found three extra requirements: the CPQ permission set license (D-31), the standard RCA set `RevLifecycleManagementQuotePricesTaxes` (D-32), and `EditOppLineItemUnitPrice` (D-33).

**Deliverables**
- Permission Set `Migration_Console_User`:
  - CRUD on the tracking objects
  - read on CPQ
  - Apex class access
  - External Credential principal access
- Permission Set `Migration_Integration`:
  - API Enabled
  - read on `SBQQ__Quote__c`, `SBQQ__QuoteLine__c`, Product2, PricebookEntry, ProductSellingModelOption, ProductSellingModel, Opportunity, Contact and Pricebook2
  - create, read, edit and delete (CRED) on Quote and QuoteLineItem
  - edit on the tracking objects
  - **no** Bulk API Hard Delete
- External Credential + Named Credential `Migration_Service` (placeholder URL, OAuth 2.0 Client Credentials)
- External Client App with JWT Bearer, a certificate, and a pre-authorized integration user. **Keep the private key out of the repo.**
- The integration user, with its license per D-11 and the CPQ License PSL

**Exit tests**
- [ ] A JWT login from a local script returns an access token
- [ ] As the integration user: SOQL on `SBQQ__Quote__c` works, and inserting and deleting a Quote works
- [ ] A user with `Migration_Console_User` can read and create the tracking objects

---

### Phase 4: Test data seeding (§10)
> ✅ **Done 2026-11-24.** See [phases/Phase-04-Test-Data.md](phases/Phase-04-Test-Data.md).
> - The CPQ calculator priced Q1–Q5, and Q3 was ordered without creating an Order.
> - The scoped validation rule is in `test-metadata/`.
> - Open item for Phase 10: D-37 (null EndDate on term-based subscription lines).

**Deliverables:** `scripts/apex/seed_test_data.apex` (idempotent, keyed by product code/name) and `scripts/apex/cleanup_test_data.apex`. The seed creates:
- **CPQ products:** `P-CPQ-SUB` (subscription) and `P-CPQ-ONE` (one-time)
- **RCA products:**
  - `P-RCA-SUB`: TermDefined Annual, default PSMO
  - `P-RCA-ONE`: OneTime, default PSMO
  - Both carry `Legacy_CPQ_Product__c`, with active USD PBEs per (product, PSM) in the Standard Price Book
- **Records:** one Account, Opportunity and Contact
- **CPQ quotes:**
  - Q1 valid: 2 lines (qty 5 with a 10 % discount, qty 1)
  - Q2: unmapped product
  - Q3: `SBQQ__Ordered__c = true`
  - Q4: multi-segment
  - Q5: valid, but one line has qty 13
- CPQ calculation may need `SBQQ.TriggerControl` or a recalculation so that `SBQQ__NetTotal__c` / `NetPrice` are populated
- **Q5 validation rule:** a QLI validation rule, e.g. reject when `Quantity = 13`. Keep it inactive and activate it only for the compensation test

**Exit tests**
- [ ] The seed runs twice with no duplicates
- [ ] SOQL shows Q1–Q5 with the expected Type, Ordered, SegmentIndex and products
- [ ] Q1 lines have `NetPrice` and `NetTotal` populated

---

### Phase 5: Apex eligibility service + console controller
**Deliverables**
- `MigrationEligibilityService`:
  - one bulk-safe method that returns eligible/reason per quote
  - applies the §2 rules with one aggregate query on the lines
  - its codes map to §8: `NOT_ELIGIBLE_TYPE`, `ALREADY_ORDERED`, `MULTI_YEAR`, `HAS_BUNDLE`, `NO_LINES`
- `MigrationConsoleController` (`with sharing`): the `getQuotes`, `startMigration`, `getBatchStatus`, `retryFailed` and `deleteMigratedQuote` methods per §4.4
- `startMigration` enqueues through an injectable seam, so this phase can be tested before Phase 6 exists
- Test classes and a shared `MigrationTestDataFactory`

**Exit tests**
- [ ] Apex tests pass with ≥ 85 % coverage
- [ ] Starting the same quote twice → the second call is rejected
- [ ] A Failed job resets to Queued and `Attempt__c` increments
- [ ] 2 001 Ids → error
- [ ] `deleteMigratedQuote` removes the RCA Quote and sets the job to `Failed / DELETED_BY_USER`

---

### Phase 6: Apex dispatch Queueable
**Deliverables**
- `MigrationDispatchQueueable` (`Queueable`, `Database.AllowsCallouts`):
  - POSTs the §5.1 payload to `callout:Migration_Service/v1/migrations` with a 20 s timeout
  - 202 → batch `Submitted` + `Service_Request_Id__c`
  - anything else → batch `Dispatch Failed`, jobs `Failed / DISPATCH_FAILED`, and the body stored in `Dispatch_Response__c`
- Tests use `HttpCalloutMock` for 202, 409, 500 and a thrown exception

**Exit tests**
- [ ] Tests pass with ≥ 85 % coverage
- [ ] Manual: point the Named Credential at a request-bin/mock and run `startMigration` for Q1 → batch `Submitted` with `Service_Request_Id__c`
- [ ] With an unreachable URL → `Dispatch Failed` and jobs `Failed / DISPATCH_FAILED`

---

### Phase 7: LWC Migration Console
**Deliverables**
- `force-app/main/default/lwc/migrationConsole/` per §4.5:
  - filters: CPQ status, account (`lightning-record-picker`), Pending/Migrated/All
  - `lightning-datatable` with selection disabled for ineligible rows
  - "Migrate Selected" button
  - 5 s polling, cleared in `disconnectedCallback`
  - progress bar and per-job status/error table
  - "Retry Failed" and "Delete migrated quote" with a confirm modal
  - a toast for every Apex error
- A Lightning App Page (FlexiPage) and a tab
- Jest tests in `migrationConsole/__tests__/`

**Exit tests**
- [ ] `npm run test:unit` passes
- [ ] Manual in the org: Q3 and Q4 cannot be selected and show their reason
- [ ] Migrating Q1 with the mock endpoint shows the batch reaching `Submitted`
- [ ] A forced Apex error shows a toast

---

### Phase 8: Python skeleton (gateway, Celery, Docker)
**Deliverables:** the `migration-service/` layout per §5.2:
- `app/api/main.py` and `app/api/schemas.py`:
  - `POST /v1/migrations` → 202 / 400 / 401 / 403 / 409
  - `GET /healthz`
- `app/core/config.py` and `app/core/logging.py` (structlog)
- `app/workers/celery_app.py`, plus a `run_batch` stub that splits the jobs into chunks of `CHUNK_SIZE`
- `docker-compose.yml` (api, worker, redis), `Dockerfile`, `.env.example`
- ruff and mypy config

Idempotency: a Redis `SETNX` on `batchId` stores the `requestId`, and a repeat request returns 409 with the original `requestId`. The gateway makes **no** Salesforce calls.

**Exit tests**
- [ ] `pytest`: schema → 400, bad auth → 401, first POST → 202, repeat → 409 with the same `requestId`
- [ ] `docker compose up`, then `curl /healthz` → 200
- [ ] p95 POST latency is under 200 ms locally
- [ ] `ruff` and `mypy` are clean

---

### Phase 9: Python Salesforce clients
**Deliverables**
- `app/sf/auth.py`: JWT bearer, a token cache, and a refresh on 401
- `app/sf/bulk.py`:
  - `query()`: create the job, poll with backoff, page through results following `Sforce-Locator`, parse the CSV
  - `ingest()`: create the job, upload the CSV, set `UploadComplete`, poll, download `successfulResults`, `failedResults` and `unprocessedrecords`, and split uploads larger than 100 MB (per §5.3)
- `app/sf/rest.py`: sObject Collections PATCH in groups of 200
- tenacity retries for 5xx, 429 and `REQUEST_LIMIT_EXCEEDED`
- Bulk job-id capture

**Exit tests**
- [ ] respx tests cover every Bulk endpoint, including Failed/Aborted, a multi-locator result and partial failures
- [ ] Coverage on `sf/bulk.py` is ≥ 85 %
- [ ] **Live smoke test** as the integration user: a Bulk query of `SBQQ__Quote__c` returns Q1–Q5, and a Bulk upsert of one test Quote followed by a Bulk delete succeeds

---

### Phase 10: Pipeline pure logic (validate + transform)
**Deliverables**
- `app/migration/validate.py`:
  - the §2 rules
  - product, pricebook and PBE resolution with D-2, D-3, D-7 and D-8
  - collects **all** errors per quote
  - `ALREADY_MIGRATED`
- `app/migration/transform.py` (pure functions):
  - §6.2 header: the `Q-` name rule (truncate to 80), `Adjustment__c` only when ≠ 0, `CurrencyIsoCode`
  - §6.3 lines: blended `CPQ_Final_Price__c`, the quantity-0 fallback, and the BillingFrequency / EndDate / SubscriptionTerm / PeriodBoundary rule
  - **no** `ProductSellingModelId` column and **no** standard `Discount`
  - builds the mapping snapshot JSON
  - CSV rules: `#N/A` for nulls; omit a column that is empty for every row

**Exit tests**
- [ ] A table-driven pytest has one case per row of §6.1–§6.3, plus every fallback branch and every validation error code
- [ ] Coverage on `migration/` is ≥ 85 %
- [ ] No network access; the functions are pure

---

### Phase 11: Pipeline I/O (extract, load A–D, callback)
**Deliverables**
- `app/migration/extract.py`: the concurrent Bulk queries (a)–(g) from §7, with PSMO and PBE including `CurrencyIsoCode`, `ProductSellingModelId` and `IsDefault`
- `app/migration/load.py`:
  - **Stage A:** upsert Quote on `Legacy_Quote__c`
  - **Stage B:** upsert QLI on `Legacy_Quote_Line__c`, using the D-12 split if needed
  - **Stage C:** compensating soft delete
  - **Stage D:** set `IsMigrated__c = true`
  - reconcile the results by external id
- `app/migration/status.py`: job and batch callbacks, and the batch status recompute
- `app/workers/tasks.py`: `migrate_chunk` (`acks_late=True`, `max_retries=3`, transient errors only)
- Log `Sforce-Limit-Info`; no PII in logs

**Exit tests**
- [ ] respx integration tests cover four cases:
  - every quote succeeds
  - one quote fails in Stage A
  - one quote's line fails in Stage B, and Stage C deletes the quote
  - Stage C itself fails → `COMPENSATION_FAILED`
- [ ] Re-running the same chunk creates no duplicates
- [ ] **Live:** the worker runs Q1 against the org → RCA Quote has `IsMigrated__c = true` and 2 QLIs, and the job has `Bulk_Job_Ids__c` and `Mapping_Snapshot__c`

---

### Phase 12: End-to-end acceptance + docs
**Tasks**
1. Point the Named Credential at the deployed or tunnelled service.
2. Run the §11 checklist with the Phase 4 data:
   - [ ] Q1: `Submitted` → `Completed`; 1 RCA Quote with `IsMigrated__c = true`; 2 QLIs whose values follow §6.3; the job shows the Bulk job ids
   - [ ] Q1 again → rejected. Delete the RCA quote, migrate again → exactly 1 quote
   - [ ] Q2 → `Failed / PRODUCT_NOT_MAPPED` with the product name; no RCA Quote is created
   - [ ] Q3 and Q4 cannot be selected and show their reason
   - [ ] Q5 → `Failed / SF_LOAD_ERROR` with the line error; its RCA Quote was deleted by compensation
   - [ ] Service down → `Dispatch Failed`; "Retry Failed" works once the service is back
   - [ ] The LWC shows live progress and a toast on every server error
3. Load test:
   - [ ] Generate 500 eligible quotes with a seed variant and run them in chunks; no `Legacy_Quote__c` is duplicated
   - [ ] Kill a worker mid-chunk and restart it; every job reaches a terminal status
4. Write `README.md` (setup, env, run, deploy) and finalize `DECISIONS.md`.

**Exit tests:** every box above is ticked, with evidence (record Ids or screenshots) linked here.

---

## 5. Out of scope (unchanged from spec §2 / §13)
Orders, Contracts, Assets, renewals, amendments, MDQ/multi-year, bundles (`QuoteLineRelationship`), attributes, product creation, and Platform Event push to the LWC.

**Contracts, Orders and Assets** were moved in scope on 2026-12-03 as the contract migration track (Phases 22–30, [design](phases/Phase-22-Contract-Migration-Design.md), D-110…D-118). Subsequent renewals, billing and opportunity-contracted records stay out.

**RLM repricing** was moved in scope on 2026-11-26: research and tests in [Phase 14](phases/Phase-14-Reprice-Research.md), with the implementation design to be agreed (D-74…D-82).
