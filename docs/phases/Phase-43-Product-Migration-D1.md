# Phase 43 (D1): migrate CPQ products, bundles and price books to RCA (design)

**43a–43g complete.** The 43h catalog, recovery, downstream quote, and Salesforce console checks passed in `cpq2rca`. Configurator tests and the live Evergreen fixture remain pending. See [43h results](#21-phase-43g-deployment-and-43h-acceptance).

## 1. Why

The quote migration and the contract migration both need an RCA product for every CPQ product. They find it through
`Product2.Legacy_CPQ_Product__c` on the RCA product (Phase 1, §6.1 rule 1). When there is no target, the quote fails
with `PRODUCT_NOT_MAPPED`.

Until now, every RCA product, together with its selling model, price book entries, bundle components and category, was
built by hand in an Apex seed script:
- `scripts/apex/phase23_catalog.apex`
- `scripts/apex/phase20_seed_ramped_bundle.apex`
- `scripts/apex/rca_migration_catalog.apex`

D1 replaces that with a product migration in the Migration Console:
1. Configure the run.
2. Preview it.
3. Migrate.
4. Verify.

The result is RCA products, static bundles, basic selling models, catalog categories, price books and, optionally,
price book entries. It also leaves a persistent source-to-target map. The later modules (product rules, price rules)
and the existing quote and contract migrations can reuse it.

## 2. The catalog in cpq2rca today (read-only, 15 December 2026)

| What | Count / value |
|---|---|
| Product2 | 355 |
| Products with a `ProductSellingModelOption` (RCA-ready) | 269 |
| RCA targets (`Legacy_CPQ_Product__c` set) | 13 (the MIG*-RCA-* products) |
| CPQ-managed products without a target | P-CPQ-*, MIG19*, MIG20-CPQ-*, MIG23-* (`SBQQ__SubscriptionType__c` set) |
| Products with no CPQ subscription type | the QB-* RCA demo catalog and a few others: not CPQ products |
| `SBQQ__ProductFeature__c` | 0 |
| `SBQQ__ProductOption__c` | 8, all type Component (MIG19, MIG19C, MIG20, MIG23 bundles) |
| `SBQQ__ProductRule__c` / `SBQQ__PriceRule__c` | 0 / 0 |
| Price books | Standard Price Book only |
| Currencies | USD, AUD, CAD, CHF, EUR, GBP, JPY |
| Selling models | One-Time; Term and Evergreen, each Monthly, Quarterly, Semi-Annual and Annual (9) |
| Catalogs | QuantumBit Software / Hardware / Services, Migrated Products, Software, Renewal Demo Catalog |
| Product relationship types | Bundle to Bundle Component Relationship (Bundle → BundleComponent), and 3 others |

So the org has no features, no nested CPQ bundle wider than one option per level, and one price book. Most D1 scenarios
need new test data (43h, section 12).

## 3. Your decisions (15 December 2026)

| Id | Decision |
|---|---|
| D-190 | **D1 builds only "create new Product2"**: each CPQ product gets a new RCA product, linked back by `Legacy_CPQ_Product__c`. This is the model the quote and contract migrations already read. "Enable the existing CPQ Product2 for RCA" is shown on the configuration page, disabled and marked "later phase" (backlog B34). |
| D-191 | **"Migrate all products"** means the active CPQ-managed products: `SBQQ__SubscriptionType__c` is set and `Legacy_CPQ_Product__c` is null. A CPQ product that already has an RCA target is **reused untouched**. |
| D-192 | **The selling model term comes from `SBQQ__SubscriptionTerm__c`, and the list price is copied unchanged.** Billing frequency is ignored, because billing is out of scope. |
| D-193 | **Product batches run with org automation on**, like a standalone reprice (D-178). `Automation_Scope_Object__mdt` does not change, so quote and contract batches are not affected. |

The remaining decisions, D-194 to D-199, are the design choices in sections 4 to 8, approved with the plan.

## 4. How a run works (D-194)

Same pattern as the contract migration. Salesforce holds the state; Python does the work.

```mermaid
flowchart LR
  LWC["Products tab (LWC)"] --> CTRL["ProductMigrationController"]
  CTRL -->|"Batch + one Job per product"| TRK[("Migration_Batch__c / Migration_Job__c")]
  CTRL --> Q["ProductDispatchQueueable"]
  Q -->|"Named Credential"| API["POST /v1/product-migrations (202 / 409)"]
  API --> W["run_product_batch"]
  W -->|"PREVIEW: discover, classify, validate, plan"| FILE[("Preview File on the batch")]
  W -->|"EXECUTE: load, reindex, verify, report"| ORG[("RCA catalog + Migration_Record_Map__c")]
```

**Two steps:**

1. **Preview.**
   - Discovery, classification, validation and the plan run, but no catalog record is written.
   - The preview goes in a File on the batch, with its counts in batch fields.
   - The console shows it before anything is migrated (section 9).
2. **Migrate.** It points at the preview batch.
   - The service re-runs the preview and compares the plan hash before the first catalog write.
   - If anything changed since the preview, the batch stops with `PREVIEW_STALE`, and you run the preview again.
   - Otherwise it runs the load, reindex, verification and report stages.

This is a product-only rule. Contracts keep "no separate preview" (D-115).

**Jobs:**
- There is one `Migration_Job__c` per product in the closure: the selected products plus their auto-included bundle
  children.
- A child shared by several bundles gets one job and one RCA product.
- Stages run across the whole batch (Bulk API where it works), not product by product.
- Each record's result is written to the job of the product it belongs to.
- A bundle whose child failed fails with `DEPENDENCY_FAILED`.

**Retry and resume:**
- Retry uses the same batch and its approved plan File. It reconciles submitted Bulk jobs first, compares the current
  source evidence with the frozen plan, and continues from the successful ledger rows. A new batch requires a fresh preview.
- The service switch is `PRODUCT_MIGRATION_ENABLED`, default false.

## 5. The configuration page (spec §1)

| Option | Values | Notes |
|---|---|---|
| Product migration strategy | **Create new Product2** · *Enable existing Product2 (later phase)* | The second option is disabled (D-190) |
| Product structure | Standalone → Standalone · Bundle → Bundle · both | A product whose structure is not selected is **Skipped** (`STRUCTURE_NOT_SELECTED`). A bundle's components always migrate with it. |
| Product selection | All products (D-191) · Selected products | Children of selected bundles are always added, at every level |
| Price books | For each source price book: reuse it · map it to an existing price book · create a new one (name) | Several mappings in one run. The Standard Price Book can only be reused. |
| Price book entries | Price book only · Price book with entries | Price book only: no entries are created, and the products are reported as not runtime-ready (no price) |
| Catalog | Reuse a catalog (default "Migrated Products") · create a new one (name) | |
| Product code prefix | optional, empty by default | For when you want CPQ and RCA products told apart by code |

The configuration is stored on the batch (`Configuration__c`), so a run can always be traced back to its settings.

## 6. Mapping (D-195 to D-198)

### 6.1 Product2 (D-195)

| RCA Product2 | From CPQ Product2 |
|---|---|
| Name, ProductCode (+ prefix), Description, Family, IsActive, StockKeepingUnit, QuantityUnitOfMeasure, CurrencyIsoCode (if present) | copied |
| `Legacy_CPQ_Product__c` | the CPQ product Id |
| `Type` | `Bundle` for a bundle; empty otherwise |
| `ConfigureDuringSale` | set after the components exist (6.3): `Allowed` when CPQ `SBQQ__ConfigurationType__c` is Allowed or Required, else `NotAllowed` |
| Other fields that RCA requires | read from describe in 43b, then fixed in the code |
| Custom fields | the existing custom mapping framework (Phase 36), new pair "Product2 to Product2" |

- SBQQ fields are never written on the RCA product.
- A CPQ product that already has exactly one RCA target is **Reused**: nothing on that product, its structure, its
  selling models or its price book entries is changed. This protects the hand-tuned MIG*-RCA-* products of Phase 42.
- If more than one RCA product points at the same CPQ product, the product is blocked (`AMBIGUOUS_TARGET`), as in the
  quote migration.

### 6.2 Bundle structure (D-196)

| CPQ | RCA |
|---|---|
| `SBQQ__ProductFeature__c` | `ProductComponentGroup`: Name, ParentProductId, Sequence ← `SBQQ__Number__c`, `MinBundleComponents` / `MaxBundleComponents` ← `SBQQ__MinOptionCount__c` / `SBQQ__MaxOptionCount__c`, Code = a stable key built from the feature Id |
| `SBQQ__ProductOption__c` | `ProductRelatedComponent`: ParentProductId, ChildProductId, ProductComponentGroupId, Sequence ← `SBQQ__Number__c`, Quantity ← `SBQQ__Quantity__c` (default 1), MinQuantity / MaxQuantity, IsComponentRequired ← `SBQQ__Required__c`, IsDefaultComponent ← `SBQQ__Selected__c`, DoesBundlePriceIncludeChild ← `SBQQ__Bundled__c` |
| Option type | QuantityScaleMethod: Component → **Proportional**, Accessory and Related Product → **Constant** (the D-186 rule the quote migration already uses) |
| `SBQQ__QuantityEditable__c` | IsQuantityEditable, only on a Proportional component. RCA refuses an editable Constant component (Phase 42), so that gives a warning and the component stays fixed. |
| Relationship type | `ProductRelationshipType` found by its roles (Bundle → BundleComponent), never by Id |

- **Default group.** A bundle without features gets one group, "Components". So does a bundle with options outside any
  feature: those options go into that group. RCA needs every component in a group before a bundle can be
  configurable (Phase 42).
- **Selection method.** The CPQ feature's option selection method (Click, Add) has no RCA field. It is kept in the
  snapshot and gives a warning.
- **Dynamic features** (`SBQQ__OptionSelectionMethod__c = Dynamic`): the static part of the bundle migrates. The
  dynamic feature is registered as a pending dependency (6.6).
- **Shared children:** one RCA product, one component per parent.
- **Nested bundles:** any depth. A child bundle is itself a bundle, with its own groups and components.

### 6.3 Order of the bundle steps (Phases 42 and 43b)

1. Create bundle products with `Type = Bundle`. Leave `Type` blank on regular products. RCA rejects `Base` and `Set` as bundle children.
2. Create the groups.
3. Create the components, in their groups.
4. Set `ConfigureDuringSale` on the parent. A nested bundle is converted after its parent.
5. Set `IsQuantityEditable` and any `MinQuantity` / `MaxQuantity` together on eligible components. RCA accepts the bounds when quantity editing is enabled. Report quantity bounds that cannot be represented on a fixed component.

### 6.4 Selling models (D-192)

| CPQ product | RCA selling model |
|---|---|
| `SBQQ__SubscriptionType__c = One-time`, or no `SBQQ__SubscriptionPricing__c` | One Time |
| `SBQQ__SubscriptionType__c = Evergreen` | Evergreen, with the term unit below |
| any other subscription | Term Defined, with the term unit below |

| `SBQQ__SubscriptionTerm__c` | Term unit | Existing model in cpq2rca |
|---|---|---|
| 1 | Months | Term Monthly / Evergreen Monthly |
| 3 | Quarterly | Term Based - Quarterly / Evergreen - Quarterly |
| 6 | Semi-Annual | Term Based - Semi-Annual / Evergreen - Semi-Annual |
| 12 | Annual | Term Annual / Evergreen Annual |
| any other N | Months, pricing term N | none: a new model "Term N Months" is created |

- A selling model is found by type, pricing term and unit, never by name or Id. It is created only when none matches.
- One `ProductSellingModelOption` per product, `IsDefault = true`.
- Term and Evergreen models get the proration policy named in the setting `PRODUCT_PRORATION_POLICY_NAME` (default
  "Default Proration Policy"), as the seed scripts do.
- The list price is copied unchanged.
- Ramps, renewals, amendments and proration rules are not migrated.
- Percent-of-total pricing is a pending dependency (6.6).

### 6.5 Catalog, price books and entries (D-197)

**Catalog:**
- The chosen catalog gets one category per Product Family. A product with no family goes into "Other".
- Categories are created only when missing.
- `ProductCategoryProduct` links are only added, never removed.
- A component-only product (`SBQQ__Component__c = true`: not sold on its own) gets no category link. It stays
  reachable through its bundle.

**Price books:**
- Each source price book follows its mapping (section 5).
- A new price book copies Name (or the name you give), Description and IsActive.

**Price book entries** (only with "price book with entries"):

| RCA PricebookEntry | From |
|---|---|
| Product2Id | the RCA product of the CPQ product |
| Pricebook2Id | the target price book of the CPQ entry's price book |
| UnitPrice, IsActive, UseStandardPrice | copied unchanged |
| CurrencyIsoCode | copied: one RCA entry per CPQ entry currency |
| ProductSellingModelId | the product's selling model (6.4) |

- The natural key is product + price book + currency + selling model.
- An entry with that key that already exists is **reused**. If its price differs, it is not updated, and a warning is
  shown.
- An existing entry's selling model is never changed.
- When a custom price book needs a Standard Price Book entry first, that entry is created with the same price,
  currency and selling model. Prefer the CPQ standard entry when available. If custom entries imply different
  prerequisite prices and CPQ supplies no standard price, the preview blocks that product.
- A new custom entry that inherits its standard price is planned as an insert with `UnitPrice`, then an update
  containing `UseStandardPrice` alone. The preview compares the inherited amount with the planned standard price.
  [Salesforce PricebookEntry fields](https://developer.salesforce.com/docs/revenue/revenue-management/guide/sforce-api-objects-pricebookentry.html)

### 6.6 Out of scope: discovered, reported, not migrated (D-198)

For each product, discovery records the CPQ features below that D1 does not migrate:
- configuration attributes (and attribute classifications)
- product rules (`SBQQ__ConfigurationRule__c`)
- option constraints
- dynamic features and filter rules
- product qualification rules
- price rules
- discount schedules and tiers
- block prices
- contracted prices
- percent-of-total pricing
- MDQ price dimensions
- custom scripts and calculator plugins

A product with any of these is still migrated. Its job shows them in `Pending_Dependencies__c` and is **never marked
runtime-ready**.

## 7. Data model (D-199)

**New object `Migration_Record_Map__c`.** It is both the persistent map and the rollback ledger. One row per target
record the run touched:

| Field | Meaning |
|---|---|
| `Source_Object__c`, `Source_Id__c` | CPQ record: Product2, SBQQ__ProductFeature__c, SBQQ__ProductOption__c, Pricebook2, PricebookEntry |
| `Target_Object__c`, `Target_Id__c` | RCA record |
| `Action__c` | Created · Reused · Updated · Skipped · Rolled Back |
| `Before_Values__c` | field values before an update (long text, JSON) |
| `Migration_Batch__c`, `Migration_Job__c` | the run and the product job |
| `Mapping_Key__c` | Stable mapping identity: source object + source Id + target object and a target qualifier where needed |
| `Unique_Key__c` | Unique external ID for retrying a ledger operation in its own batch: batch ID + mapping key |

- Records with no CPQ source of their own, such as a default group, a category or a prerequisite standard entry, use
  their CPQ parent as source, with a qualifier.
- Later modules read the map: product rules need feature → group and option → component.
- Keep a ledger row per batch operation. A later reuse has its own row, so the creating batch retains ownership and any before-image for rollback. Mapping resolution uses the stable key and reconciles live target IDs.
- `Legacy_CPQ_Product__c` stays the link that the quote and contract migrations read, so they need no change.

**Changes to the tracking objects:**

| Object | Change |
|---|---|
| `Migration_Job__c` | `Source_Type__c` + `Product`. New fields: `CPQ_Product__c`, `RCA_Product__c` (Lookup Product2), `Outcome__c` (Migrated, Reused, Skipped, Partial, Failed), `Runtime_Ready__c`, `Pending_Dependencies__c` |
| `Migration_Batch__c` | `Type__c` + `Product Preview`, `Product Migration`. New fields: `Configuration__c`, `Preview_Batch__c` (Lookup to the preview batch), summary counts |
| `Product2` | `Migration_Test_Case__c`, the label for the console's "Test cases only" toggle |
| `Migration_Field_Mapping__c` | `Pair__c` + "Product2 to Product2", `Migration__c` + "Product" |

Product job keys are scoped by batch and source product. The existing `Idempotency_Key__c` field is widened to 80 characters to fit these keys. Quote and contract jobs retain their existing source-ID keys.

Permission sets: `Migration_Integration`, `Migration_Admin` and `Migration_Console_User` get the matching access.

## 8. Validation (spec §9)

Validation runs in the preview. A **blocker** fails that product's job, and any bundle that contains it. A **warning**
does not.

| Code | Blocker when |
|---|---|
| `PARENT_PRODUCT_MISSING`, `CHILD_PRODUCT_MISSING` | an option's bundle or child is missing or inactive |
| `INVALID_FEATURE` | an option's feature belongs to another bundle, or the feature is missing |
| `BUNDLE_CYCLE` | a bundle contains itself at any depth |
| `AMBIGUOUS_TARGET` | more than one RCA product links to the CPQ product |
| `INVALID_QUANTITY` | minimum > maximum, or the default quantity is outside them |
| `INVALID_CARDINALITY` | a feature's minimum > maximum, or the minimum is larger than its number of options |
| `REQUIRED_CONFLICT` | a required option is not selected by default, or a feature has more required options than its maximum |
| `NO_SELLING_MODEL` | the selling model can't be resolved or created |
| `PRICEBOOK_MISSING` | a mapped target price book does not exist or is inactive |
| `PBE_CONFLICT` | two CPQ entries map to the same RCA key with different prices |
| `FIELD_NOT_WRITABLE` | a target field is missing, read-only or has an invalid picklist value for the integration user (describe, through the existing `CapabilityCache`) |
| `STRUCTURE_NOT_SELECTED` | the product's structure is not in the run: outcome Skipped |

Warnings:
- the selection method is not mapped
- an editable Constant component
- the price differs on a reused entry
- an unlinked active product with the same ProductCode
- every pending dependency (6.6)

## 9. Preview and report (spec §10)

**The preview shows:**
- the total number of products, split into standalone, bundle and auto-included children
- features, options, selling models, price books and entries
- for each record type: create, reuse, update and skip counts
- a row per record, with its reason
- warnings, blockers and pending dependencies

Migrate is disabled while a blocker remains.

**After the run,** each product job shows:
- its outcome: Migrated, Reused, Skipped, **Partial** (the product exists but a later stage failed for it), or
  Failed;
- whether it is runtime-ready, with any pending dependencies;
- the detail in `Mapping_Snapshot__c`.

A Partial job counts as Failed, so Retry Failed picks it up.

## 10. Verification after the run (spec §11)

The service re-reads every target and compares it with the plan:
- the product map
- the product fields
- the hierarchy at every level
- groups and their cardinality
- required and default flags
- quantities, scaling and editability
- selling model options
- entries: price, currency, selling model
- category links

A product is **runtime-ready** only when all of these hold:
- its verification passes;
- it has no pending dependency;
- it has a price (an entry);
- the catalog refresh ran;
- for a bundle, one RCA runtime check passes. The 43b spike picks that API.

The report lists what later phases must still migrate.

**Catalog refresh (stage 15).** RCA needs its decision tables and product index refreshed before new products show in
product discovery (How-To, "RCA catalog"). The 43b spike looks for an API for this. If there is none, the report says
"Pending: refresh", and How-To keeps the manual step.

## 11. Rollback

- **Rollback** (`POST /v1/product-migrations/{batchId}/rollback`, also a console button with a confirmation) reads
  the map for that batch:
  - It deletes the **Created** records in dependency order: category links, custom price book entries before standard
    entries, components before their groups, selling model options before products, and categories before their catalog.
    The spike verified direct deletion of configurable products after their dependents were removed.
  - It restores `Before_Values__c` on **Updated** records.
  - It never touches **Reused** records.
- A product that a quote line, order product or asset already uses is not deleted. It is listed in the rollback
  result.
- Rows are marked Rolled Back, so a later run creates them again.

## 12. Steps (stop for your review after each)

| Step | What |
|---|---|
| **43a** | This design, D-190 to D-199, backlog B34 |
| **43b** | Org spike, `scripts/phase43/spike_*.py`. It writes only products coded `MIGP-SPIKE-*` and deletes them afterwards. It confirms: (1) field names and createability on ProductComponentGroup (min/max), ProductRelatedComponent, ProductSellingModelOption and ProductCategoryProduct; (2) whether Bulk API 2.0 ingest accepts the RCA catalog objects, else sObject Collections; (3) the Standard Price Book prerequisite for a custom price book entry with a selling model; (4) a 3-level nested bundle and a child shared by two bundles; (5) the delete order for rollback; (6) an API for the decision table and index refresh; (7) a runtime check for a bundle. If anything fails, I stop and ask. |
| **43c** | Salesforce metadata (section 7), Apex stubs, deploy, Apex tests. Check that the Quotes and Contracts tab queries ignore product jobs. |
| **43d** | Service, pure parts: discover, classify, selling models, validate, plan, preview. Offline tests. |
| **43e** | Service: load, map/ledger, idempotent re-run, retry and resume |
| **43f** | Verification, report, rollback, catalog refresh |
| **43g** | Apex controller and queueable, and the console's Products tab: configuration page, preview, results, rollback |
| **43h** | Test products TP-01… (section 13) and end to end |

New code lives in `migration-service/app/products/` (config, discover, classify, selling, validate, codes, plan, load,
ledger, reindex, verify, report, rollback) and `app/workers/product_tasks.py`. It reuses `SalesforceClient`,
`bulk.query` / `ingest`, the REST helpers, `query_in`, `status.update_jobs` / `finish_batch`, `IdempotencyStore`,
`CapabilityCache` and the custom mapping framework.

## 13. Test products (43h)

Seeded by `scripts/phase43/seed_products.apex`, product codes `MIGP-*`, labels `TP-nn` in
`Product2.Migration_Test_Case__c`:

| Case | Scenario | Expected |
|---|---|---|
| TP-01..04 | Standalone: one-time, term 12, term 1, evergreen | Migrated, runtime-ready |
| TP-05 | Bundle with 2 features (min / max) | Migrated, 2 groups with cardinality |
| TP-06 | Bundle without features | Migrated, default group |
| TP-07 | Bundle with grouped and ungrouped options | Migrated, feature group + default group |
| TP-08 | Nested bundle, 3 levels | Migrated, full hierarchy |
| TP-09 | One child shared by two bundles | One RCA child, two components |
| TP-10 | Required, optional and default-selected components | Flags as in CPQ |
| TP-11 | Fixed and editable quantities, Component vs Accessory | Proportional / Constant, editability as in CPQ |
| TP-12 | Bundle with a dynamic feature | Static part migrated, Pending, not runtime-ready |
| TP-13 | Product with a discount schedule | Migrated, Pending, not runtime-ready |
| TP-14 | Bundle cycle, excluded from **Test products only** and available to the dedicated cycle test | Blocked, `BUNDLE_CYCLE` |
| TP-15 | Product with USD and EUR entries | Two entries |
| TP-16 | Product in a second price book "MIGTEST Partner Price Book" | Mapped book + standard prerequisite |

See the [43h acceptance results](#21-phase-43g-deployment-and-43h-acceptance).

## 16. Phase 43b spike

The probe uses the existing service JWT identity and generates a unique `MIGP-SPIKE-*` marker for each run. It reports Bulk API job IDs and verifies cleanup by querying the exact marker. [Spike script](../../scripts/phase43/spike_catalog.py)

```powershell
.\migration-service\.venv\Scripts\python.exe scripts/phase43/spike_catalog.py
.\migration-service\.venv\Scripts\python.exe scripts/phase43/spike_catalog.py --write
```

For an interrupted run, wait for its ingest jobs to finish, then pass the printed run marker to `--cleanup`.

- The integration identity can write the required group, component, selling-model option and category-association fields. Group and selling-model-option parent references are insert-only.
- The first write run verified Bulk API inserts for products, selling-model options and component groups. Salesforce rejected assigning quantity bounds before enabling quantity editing, and rejected the shared child with `Type = Base`. Cleanup removed all five products and their supporting rows.
- The second run inserted all four relationships with Bulk API and verified three nested bundle levels, two parents sharing one child and editable quantities with bounds. Bulk API also accepted catalog, category, category-association, price book and price book entry inserts.
- The custom entry test returned `STANDARD_PRICE_NOT_DEFINED` until the product had a standard price in the same currency and selling model. The resulting custom entry retained the selected model and unit price.
- Catalog Product Details and runtime Product Discovery both returned HTTP 200 and included the expected descendants. The discovery request disabled pricing and qualification. Pricing, qualification and configurator interaction remain 43f/43h verification.
- Read probes returned HTTP 200 for `actions/standard/refreshDecisionTable` and `connect/pcm/index/snapshots`. The spike verified endpoint availability. Running and monitoring a decision-table refresh or documented snapshot deployment remains 43f work. [Salesforce snapshot deployment](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-snapshot-deploy.html)
- Cleanup removed all 28 temporary records from the second run and verified each scope was empty. Converting a configurable bundle back to static was rejected. Removing the component links before the groups allowed direct cleanup.

## 17. Phase 43c deployment

- Deployed 39 metadata components to `cpq2rca` in `0AfdN00000KtjxASAR`. All 26 Apex tests in `ProductMigrationControllerTest`, `MigrationConsoleControllerTest` and `ContractMigrationControllerTest` passed.
- The default Python suite passed 256 tests. Pytest deselected the three tests marked `live`.
- Product-related fields, the record-map ledger and all three permission-set updates are deployed. The integration user's describe confirms write access to the ledger, configuration, preview hash and product job fields.
- The Apex controller scaffold defines product batch types and product job keys. Quote and contract polling and retry are tested against product batches. Product dispatch and the console's Products tab are scheduled for 43g.

## 18. Phase 43d Python preview

- `app/products/` discovers source products, walks the bundle closure once per product and resolves target records. It
  validates the graph and planned fields against the integration identity's describes, including restricted picklists.
- `build_preview(sf, config)` reads the catalog and returns a JSON-ready preview. The output includes product outcomes,
  pending dependencies, price book mappings, operation counts, individual records and blockers. Planned IDs use
  symbolic references to earlier operations. The SHA-256 `planHash` excludes Bulk API query IDs and is stable across
  independent SOQL row order. 43e will rebuild this preview and check its hash before applying the plan.
- `POST /v1/product-migrations` accepts `batchId` and `orgId` for a Salesforce batch of type `Product Preview`.
  With `PRODUCT_MIGRATION_ENABLED=true`, the bearer-authenticated endpoint returns 202 or 409 using the existing
  idempotency store. The worker reads `Configuration__c`, records one preview job per product and publishes
  `product-preview-<hash>.json` on the batch. The switch defaults to false. Apex dispatch and the Products tab are
  scheduled for 43g.
- The configuration uses `selection` (`all` or `selected`), `product_ids` for a selected run, `structures`
  (`standalone` and/or `bundle`), `catalog`, `price_books`, `include_price_entries` and `product_code_prefix`.
  Each price book row has `source_id` and `mode` (`reuse`, `existing` with `target_id`, or `create` with an optional
  `name`). Use a distinct name when creating a custom price book in the same org.
- Product2 custom mappings reuse Phase 36 Field Copy and Constant rules for custom fields. The product partition
  lists the built-in Product2 mappings and reserves those fields.
- Configured scripts and unscoped rules appear as possible dependencies across the selection. If an optional
  dependency check is unavailable to the integration identity, the preview records that check as unverified.
- The read-only `cpq2rca` all-products preview discovered 29 qualifying products and 8 options with zero blockers.
  A fresh-target simulation of `MIG19C-KIT` planned two bundles and one leaf product across three levels
  with zero blockers against the live schema. Batch persistence and preview File publication were verified with
  offline Salesforce fakes.
- The default Python suite passed 277 tests with three live tests deselected.

## 19. Phase 43e execution and recovery

- Submit a `Product Migration` batch linked to its completed preview using `mode: EXECUTE`. The worker checks
  org identity and recalculates the hash before writing. A changed or blocked preview returns `PREVIEW_STALE`
  on the batch. The execution plan is attached as a Salesforce File and its hash is stored on the execution batch.
  Schema version 2 includes source price books and prerequisite price evidence. Create a fresh preview for any
  older artifact.
- Stages use Bulk API for eligible insert groups and REST Composite for small groups, ordered updates and
  authoritative Bulk job-creation rejections. REST target writes and ledger inserts commit together. A Bulk job
  manifest is written before uploading rows. The service records confirmed successful IDs and publishes a
  completion marker for the manifest after reconciling its results. [Salesforce Composite resource](https://developer.salesforce.com/docs/platform/api-rest/guide/resources-composite-composite-post.html)
- The approved plan records source and target IDs in `Migration_Record_Map__c`. One ledger key per batch operation
  preserves the original creating batch when a later batch reuses the record. Reused static bundle features and options
  receive crosswalks where their existing groups and components can be resolved unambiguously.
- Submit `mode: RETRY` with the same batch ID. Successful REST operations are read from the ledger. The worker checks
  every outstanding Bulk manifest and claims only authoritative successes before starting new work. A newly discovered
  natural-key collision fails that record for review. If the source changed after a partial load, review or roll back
  that batch before preparing a new preview.
- The service serializes product catalog mutations under its single-worker deployment model. An interrupted execution
  stays In Progress with recovery details in `Dispatch_Response__c`. Resume or roll back that batch before another one
  starts. A rejected individual record fails its dependent bundles and allows independent products to continue.

## 20. Phase 43f verification, refresh and rollback

- The worker rereads the mapped catalog records and compares fields and complete bundle membership. It attaches
  `D1 Migration Report` with outcomes, diffs, ledger IDs, Bulk job IDs, pending dependencies, and readiness. Active
  entries are compared by product, price book, selling model, currency and list price.
- `PRODUCT_REFRESH_ENABLED` defaults to false. Opt in with an explicit list of active pricing or qualification
  decision tables and an active product snapshot ID. The optional pricing sync origin and recipe ID enable the
  separate Salesforce Pricing sync. The worker confirms decision-table and snapshot completion with newer
  refresh timestamps. A queued, already running or unconfirmed refresh leaves runtime readiness pending.
  [Decision table refresh](https://developer.salesforce.com/docs/industries/industries-common-dev/guide/dt-actions-refresh-decision-table.html) · [Pricing sync](https://developer.salesforce.com/docs/revenue/revenue-management/guide/pricing-business-apis.html) · [Snapshot deployment](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-snapshot-deploy.html)
- Runtime discovery checks an active price in a mapped book, qualification, and the expected bundle descendants.
  Component-only products remain part of their bundle and are excluded from standalone discovery readiness.
  Interactive configurator acceptance is part of 43h.
- Send `POST /v1/product-migrations/{batch_id}/rollback` with `orgId` and `confirm: true`. Rollback reconciles Bulk
  jobs before removing owned records in dependency order. It protects reused targets, targets referenced by other
  batches or sales records, and externally changed fields. It rereads deleted or restored records and attaches a
  `D1 Rollback Report`. Call the same endpoint again after resolving a retained record or interrupted rollback.

### Live evidence in cpq2rca

- Standalone batch `a1MdN0000088tU9UAI` migrated and verified one product and its price. Retry retained eight ledger
  rows. Rollback removed six owned catalog records and preserved the reused selling model and Standard Price Book.
- Nested bundle batch `a1MdN0000088tdpUAA` migrated three products with one shared child. Five Bulk jobs completed,
  with zero reconciliation differences. Rollback removed 17 owned records.
- Custom price book batch `a1MdN0000088uEvUAI` verified a standard entry and an inherited custom entry at 75.00 in
  the same currency and selling model. Rollback removed eight owned records. The final query found zero smoke products.
- Product Discovery returned the existing nested fixture with an eligible product, presented descendants, and its
  USD 500 list price. Automated refresh and indexing were tested offline to avoid rebuilding the shared dev-org index.
- The default Python suite passed 287 tests with three live tests deselected.

## 14. Impact on what exists

| Area | Impact |
|---|---|
| Quote and contract migration | None in code: they keep reading `Legacy_CPQ_Product__c`, which D1 sets. The quote migration's name match can't become ambiguous, because the legacy link is checked first. |
| MIG*-RCA-* products (Phase 42) | Reused untouched |
| Tracking objects | New picklist values. 43c checks that the Quotes and Contracts tabs still list only their own jobs. |
| Org automation (Phase 41) | None: product batches don't open the automation window (D-193) |
| CPQ Quote Line Editor | New RCA products with Standard Price Book entries can appear in the CPQ product search, as the MIG*-RCA-* products already do. To avoid it, map to a separate price book. |
| `SBQQ__SubscriptionType__c` default | New RCA products get CPQ's default "Renewable" (D-30). They are still excluded from "Migrate all", because they have `Legacy_CPQ_Product__c`. |

## 15. Verification of D1

1. pytest: the existing 256 tests still pass, plus the new `tests/test_products_*.py`.
2. Apex tests: all pass, including the new controller and queueable tests.
3. TP cases in the console: the preview counts match the seed; after the run, every outcome is as expected, and
   verification finds 0 differences.
4. Re-run with the same configuration: 0 creates, everything Reused. Counts per CPQ source are unchanged.
5. Stop the service during a run, then Retry Failed: it completes with no duplicates.
6. Rollback: created records are gone. Reused records (MIG*-RCA-*, the Standard Price Book, "Migrated Products") are
   unchanged, checked with a before/after query.
7. Downstream: a new CPQ quote on a TP product migrates through the Quotes tab and reprices.
   `run_cases.py contracts` then `quotes` is unchanged, and `scripts/phase33/regression.py` shows 0 differences.

## 21. Phase 43g deployment and 43h acceptance

The console and product migration Apex were deployed to `cpq2rca` in deployment `0AfdN00000Ku1qjSAB`. The deployment passed 31 Apex tests. The Python suite passed 288 tests.

| Case | Result | Salesforce evidence |
|---|---|---|
| Core catalog | 19 products and 20 price entries reconciled with zero differences. The TP-14 cycle preview returned `BUNDLE_CYCLE` and blocked execution. | Core batch `a1MdN0000088wevUAA` and cycle preview `a1MdN0000088ve1UAA` |
| Core rerun | The preview planned zero creates and zero updates. Execution reused all 19 mapped products and reconciliation found zero differences. | Preview `a1MdN0000089fwzUAA` and batch `a1MdN0000089g0DUAQ` |
| TP-16 interruption and resume | Stopped an isolated worker after Bulk job submission. Retry recovered the same job and produced exactly one target product and zero price entries for the books-only configuration. The rollback report confirmed cleanup before the partner run. | Batch `a1MdN0000089fQjUAI` and Bulk job `750dN00000IKuQIQA1` |
| TP-16 partner price book | Verified one mapped product, a Standard Price Book entry, and one inherited entry in `MIGTEST RCA Partner Price Book`. Both entries had USD 75 list prices and the same selling model. The migration report recorded zero reconciliation differences. | Batch `a1MdN0000089fVZUAY` |
| TP-01 downstream | The CPQ quote migrated and repriced successfully. The RCA line references the mapped TP-01 product, has quantity 2, and totals USD 250. The Phase 33 comparison found zero differences across 23 existing quotes and 45 lines. | Batch `a1MdN0000089fNVUAY` and RCA quote `0Q0dN000003TXWjSAO` |
| Product index | On 16 December 2026 the snapshot endpoint returned HTTP 200. The snapshot was `ACTIVE` and the `PRODUCT` index was `IN_PROGRESS`. Interactive configurator acceptance remains pending. | Snapshot `1AvdN0000001Za1SAE` |
| TP-04 Evergreen | The offline selling-model mapping passed. The live fixture remains blocked because Evergreen Subscriptions is disabled in the dev org. | `seed_products.apex` fixture |

The Salesforce Named Credential callout initially returned a DNS error for the expired callback tunnel. The partner, interruption, and downstream cases dispatched through the authenticated local migration API against live Salesforce records. The downstream fixture uses `MIGTEST Showcase` and its Standard Price Book opportunity.

### Restored callback and runtime discovery

- Deployment `0AfdN00000Kv13tSAB` updated the Named Credential and OAuth token endpoint after the replacement tunnel passed its public health check. Salesforce dispatched a preview (`a1MdN0000089gt3UAA`) and execution (`a1MdN0000089gufUAA`) through the Products console's Apex methods. The execution reused 19 products with zero reconciliation differences.
- The deployed console controller returned catalog and price book choices, the TP-01 search result, batch history, the paginated preview, and the 19 product outcomes. A user-run browser preview completed in `MB-00114` (`a1MdN0000089itFUAQ`). It selected 15 fixtures and included five dependent products. The user started execution from the console, and `MB-00115` (`a1MdN0000089jAzUAI`) completed with all 20 jobs successful. The report confirmed reuse of 20 products and 21 Standard Price Book entries, with zero reconciliation differences. Salesforce read-back confirmed the new `Migrated Product` Sales catalog, its Bundle and Software categories, and 15 category associations.
- Live Product Discovery confirmed qualification, USD list prices, and the expected descendants for TP-01, TP-05, TP-06, TP-07, TP-08, TP-10, and TP-11. A catalog search also returned TP-08. The active index `0axdN0000008WQvQAM` completed on 15 December at 13:53 UTC and has zero reported index errors. The latest build still reported `IN_PROGRESS` at 05:53 UTC on 16 December. Configurator tests are on hold until Salesforce confirms completion of that build. [Salesforce index rebuild behavior](https://help.salesforce.com/s/articleView?id=ind.product_catalog_index_the_product_catalog.htm&language=en_US&type=5)
