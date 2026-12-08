# Phase 19 — Quote data migration design

> **Status, 2026-12-07 (D-150):** this is now the only quote migration path. The development switches described below (`PHASE19_ENABLED`, `PHASE19_VERIFIED_SHAPES`, `PHASE19_FIXTURE_QUOTE_IDS`, `PHASE19_UNCONFIGURED_PRODUCT_IDS`) and `scripts/phase19/verify_fixtures.py` were removed; the attribute crosswalk is `QUOTE_ATTRIBUTE_MAPPINGS`. Live proof of each shape: [TEST-CASES.md](../TEST-CASES.md).

| | |
|---|---|
| Status | Implemented behind a default-off Python setting. Fixture verification is recorded below. |
| Target | `cpq2rca` only, Salesforce API v68.0 |
| Decisions | D-100–D-103 in the [decision log](../DECISIONS.md) |
| Background | [Phase 18 research](Phase-18-Complex-Quote-Research.md) and [Phase 19 field inventory](Phase-19-Field-Inventory.md) |
| Coverage | [Quote structure coverage](../Quote-Structure-Coverage.md): supported, held, and uncovered structures |

## 1. Decisions and tasks

Every CPQ quote type and ordered state is eligible for evaluation as quote data. Source type and ordered state are stored in migration tracking. Orders, Contracts, Assets, and native lifecycle operations are outside the migration. When existing access, catalog, or configuration prevents faithful migration, the job reports a hold before writing RCA records. The field inventory documents unmapped values, which stay in CPQ.

| Task | Implementation and acceptance |
|---|---|
| Field inventory | Document admin-visible fields and integration access, custom-field origin, and mapped, derived, inaccessible, and unmapped values. |
| Source fixtures | Seed and calculate a new tagged CPQ dataset. Verify source topology and totals as the admin. Add test-only lifecycle type and ordered flags without generating downstream transactions. |
| Python extraction and planning | Extract only readable fields. Build a quote-specific plan with a verified shape, compatible catalog, and reconciliable source quantities and prices. |
| Loading and recovery | Persist native RCA structure and verify readback before setting the migrated flag. Retain enough job state to settle ambiguous writes before replay. |
| Reprice and reconciliation | Reuse the separate reprice. Compare fresh pre-tax line and quote totals to the saved baseline. Report drift on the reprice fields. |
| Rollout | Start with the current path. Approve exact quote-type, ordered-state, status, and topology combinations only after fixture evidence through the console, including cleanup. |

## 2. Pipeline and implementation

```mermaid
flowchart LR
    A["Existing API and batch worker"] --> B["Describe and extract"]
    B --> C["Validate source shape and catalog"]
    C -->|Required gap| D["Existing job failure status and hold reason"]
    C --> E["Build plan and save baseline"]
    E --> F["Load native quote structure"]
    F --> G["Verify saved rows and mark migrated"]
    G --> H["Separate reprice"]
    H --> I["Compare line totals and quote subtotal"]
```

| Stage | Python modules | Behavior |
|---|---|---|
| Gate and track | `core/config.py`, `workers/tasks.py` | `PHASE19_ENABLED` defaults to false. The worker validates the org, reuses a capability cache across chunks, and preserves the existing API contracts and status picklists. |
| Extract | `migration/extract.py`, `sf/rest.py` | `ExtractedChunk` indexes source rows by quote ID and contains catalog results, existing target quote identities, capability checks, and Bulk query IDs. Read source headers and lines through Bulk API 2.0. Small related reads use paginated SOQL and are scoped to selected quote or catalog IDs. A missing optional object is distinct from a queryable object that returns no rows. |
| Classify | `migration/validate.py`, `migration/catalog.py` | Evaluate quote type and order state independently from line topology. Confirm source calculation, amounts, quote/group memberships, bundle edges, attribute definitions, and segment dates. Resolve one quote price book that can supply every line in its currency and selling model. Related catalog records are used as lookups. |
| Transform | `migration/transform.py`, `migration/quote_plan.py` | Produce a pure `QuotePlan` with target header and line payloads, group and relationship dependencies, selected attributes, ramp series, and a `PriceBaseline`. A version 2 job snapshot contains source identity and classification, planned topology, currency, subtotal, and expected amount per legacy line. It uses decimal strings and excludes raw unmapped source fields. |
| Save and verify | `migration/load_plan.py`, `sf/bulk.py`, `sf/rca.py` | Use Bulk upserts for header and lines with the existing external IDs. Create groups before their lines, and relationships and attributes after resolving target line IDs. Verify actual child identities, membership, amounts used as input, and mapped header values before setting `IsMigrated__c`. Build the quote in Draft and apply its supported source status before finalizing. |
| Reprice | `migration/reprice.py`, `migration/reconcile.py`, `workers/tasks.py` | The existing API response or tracker confirms the operation. Version 2 jobs then poll for a fresh `LastPricedDate` and pre-tax amounts every five seconds for up to 60 seconds. Compare line totals by legacy line ID and `Quote.Subtotal` at the configured Salesforce currency scale. Tax processing remains outside the comparison. |

Phase 19 processing runs quote by quote within the existing chunk worker so the operation journal belongs to a single quote. The ordinary default path retains its cross-quote Bulk jobs. Phase 19 throughput is a separate acceptance measurement.

### Pricing and native structure

The verified simple mapping uses standard `QuoteLineItem.UnitPrice` as the sales-price input. The two existing custom price fields retain the CPQ blended unit price and discount percentage. The worker keeps both RCA list-price fields catalog-driven. A whole-year term with a verified annual pricing model can use a normalized input. For example, a CPQ line totaling 240 over two annual pricing periods uses 120 per period. The stored expectation remains 240. Source amounts that need unsupported quantity, discount, or term semantics are held.

Native line ramps stage the ramp on an anchor line and save through Place Sales Transaction. The loader resolves the saved segments by product and dates and patches the mapped quantities and prices on the native `QuoteLineItem` records. A group ramp starts from a native group and clones successive segments. Multi-schedule group ramps require a separately verified construction path. Repricing remains a distinct operation using the existing Force and Skip preferences. [Create Ramp Deal](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-create-ramp-deal.html), [Group ramp actions](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-requests-group-ramp-action-input.html)

### Status and retry rules

| Outcome | Existing tracking fields |
|---|---|
| Access, shape, or data hold | Migration `Failed` with codes such as `SOURCE_ACCESS_MISSING`, `TARGET_ACCESS_MISSING`, `STRUCTURE_NOT_SUPPORTED`, or `QUOTE_DATA_NOT_RECONCILABLE`. |
| Settled write failure | Migration `Failed`. Delete the migration-owned partial quote and verify its absence. |
| Pending write or uncertain cleanup | Keep the incomplete quote and its target ID. Record `LOAD_STATE_UNKNOWN` or `COMPENSATION_FAILED`. Wait for authoritative evidence before rebuilding. |
| Verified migration with price drift | Migration `Succeeded`. Reprice `Failed` with `PRICE_DRIFT` and the affected line or subtotal. |
| Successful call with no usable financial readback | Migration `Succeeded`. Reprice `Failed` with `PRICE_NOT_VERIFIED`. |

The Phase 19 journal uses existing `Bulk_Job_Ids__c` to store query IDs, write IDs, and the pending operation. Record the Bulk ingest job ID before uploading rows. Record an unknown write before a child create or native save and replace it with a tracker ID when Salesforce returns one. Existing legacy snapshot and job-ID formats stay supported. When a completed quote belongs to the same job, verify it against the original plan before recovering the callback.

## 3. Field and capability decisions

| Example | Observed integration access and disposition |
|---|---|
| CPQ groups | `SBQQ__QuoteLineGroup__c` and `SBQQ__QuoteLine__c.SBQQ__Group__c` are unavailable. The quote-level grouped flag detects the hold. |
| CPQ bundle options | `SBQQ__RequiredBy__c` is readable and detects child lines. `SBQQ__ProductOption__c` on the source line is unavailable, so the existing identity cannot verify the catalog option. |
| CPQ configured attributes | The admin sees `SBQQ__ConfigurationAttribute__c`. The service cannot describe it, so products requiring configuration carry an explicit hold. |
| CPQ MDQ | The source segment key, index, label, and date fields are readable. The dimension object and lookup are unavailable. An annual series can be evaluated from its complete dates and identity. |
| RCA header start | Integration can read `Quote.StartDate`. The admin can write it, while the integration describe reports it read-only. Effective line dates are the mapped destination for supported fixtures. |
| RCA native structure | Group, relationship, and line-attribute objects report create access. Each write path still needs fixture verification. |

See the [field inventory](Phase-19-Field-Inventory.md) for field-by-field standard, managed custom, and org custom markings. A potential counterpart is distinct from a supported copy rule.

Refresh the inventory with the read-only script [Get-FieldDescribes.ps1](../../scripts/phase19/Get-FieldDescribes.ps1), then render its metadata-only JSON with [build_field_inventory.py](../../scripts/phase19/build_field_inventory.py). The JSON in the service data directory is a local intermediate.

## 4. Fixtures and operating commands

Run the isolated fixture scripts in this order. The Phase 4 test catalog supplies the standalone products. The bundle script creates only its dedicated test catalog records. Tagged quotes can be inspected or retained for the console pilot.

```powershell
sf apex run --target-org cpq2rca --file scripts/apex/phase19_seed_quotes.apex
sf apex run --target-org cpq2rca --file scripts/apex/phase19_seed_bundle.apex
# Wait for CPQ calculation before assigning the quote-only fixture flags.
sf apex run --target-org cpq2rca --file scripts/apex/phase19_verify_quotes.apex
.\migration-service\.venv\Scripts\python.exe scripts/phase19/verify_fixtures.py
```

For an isolated integration-worker pilot, run `scripts/apex/phase19_prepare_batch.apex` and pass its batch ID to `verify_fixtures.py --batch-id <id>`. The command refuses an org outside `cpq2rca` and a batch containing an untagged or non-queued quote. A direct worker pilot does not exercise the Salesforce console dispatch or its Named Credential. Keep the release setting off until the console and cleanup checks pass. Use `phase19_cleanup_quotes.apex` only for selected Phase 19 fixture cleanup after active jobs have settled.

`PHASE19_VERIFIED_SHAPES` is a JSON array of exact keys such as `Quote|false|Draft|standalone`. Combinations use sorted feature names separated by `+`. Examples include `group+ramp` and `long-term`. The read-only preview tentatively checks each candidate shape locally and has no effect on service configuration.

## 5. Verification and release status

The admin created and verified **13** separately tagged CPQ quotes in `cpq2rca`. The integration-worker pilot migrated and repriced **9 of 13** with exact pre-tax parity at Salesforce currency precision. It used the existing Salesforce integration identity and a tagged batch prepared by the admin.

| Fixtures | Live outcome |
|---|---|
| Discounted one-year baseline | Migrated and repriced. Verified subtotal **950.00 USD**. |
| Plain 24-month term | Migrated and repriced. Verified subtotal **200.00 USD** with **100.00 USD** per annual pricing period. |
| Quote, Amendment, Renewal, and Re-Quote type and ordered-state coverage | The seven other standalone fixtures migrated and repriced. Each verified **500.00 USD** and retained source type and ordered flag in tracking. The baseline covers the unordered Quote case. |
| Ordinary group and independent group schedules | Held before target writes. The integration identity cannot read the CPQ group object or line group lookup. |
| Nested bundle with a CPQ Discount (%) configuration attribute | Held before target writes. The integration identity cannot read the line product-option reference or CPQ configuration definition. |
| Two annual MDQ segments and a one-time fee | Source data was readable. The native ramp call returned no successful context. The worker deleted the partial quote and confirmed its absence. The existing fixture product has `CanRamp = false`. A new preflight check now holds this series before loading. |

The follow-up integration preflight held MDQ with `STRUCTURE_NOT_SUPPORTED` and confirmed that the nine migrated fixtures have existing RCA quotes. The tagged source and successful RCA fixtures are available for review. The console dispatch and its Named Credential were outside this direct worker pilot. The released configuration remains default-off, with no shapes enabled by default.

### Fresh console cohort, 30 November 2026

The local branch `codex/phase19-quote-migration` contains the initial implementation in `3ec599c`. There are 13 fresh calculated CPQ quotes tagged `MIGTEST Phase 19 C1130`. Both CPQ cohorts and the earlier successful RCA records were retained. The new cohort has no submitted migration batch. The operator will submit the selected fixtures through the console.

| CPQ quote | Saved pre-tax subtotal | Structure to verify after migration |
|---|---:|---|
| Q-00566 (`a0zdN000000dL4dQAE`) | 1,000.00 USD | Two annual MDQ segments and a standalone one-time fee |
| Q-00576 (`a0zdN000000dL6DQAU`) | 1,200.00 USD | Three bundle lines with two nested parent-child links and a saved 10% controller attribute |
| Q-00567 (`a0zdN000000dL4eQAE`) | 1,000.00 USD | Four segment lines across two independent group schedules |
| Q-00568 (`a0zdN000000dL4fQAE`) | 90.00 USD | Group membership with date and discount overrides |
| Q-00564 and Q-00565 | 950.00 USD and 200.00 USD | Discounted baseline and unsegmented 24-month term, respectively |
| Q-00569 through Q-00575 | 500.00 USD each | Ordered Quote and both order states for Amendment, Renewal, and Re-Quote |

The existing integration user received the scoped `Phase19_Console_CPQ_Read` permission set. The C1130 test catalog uses a dedicated RCA product with `CanRamp = true`, two bundle component links, and a Percent attribute definition for the controller discount. Org settings already enable line ramps, group ramps, and multiple group schedules. The Python loader now writes a separate parent per group schedule and verifies segment membership. Native saves, RCA structure, and post-reprice totals for these new quotes still require console evidence.

All 13 quotes passed the integration user's extraction, validation, and target-access preview. The bundle preview used the controller's `SBQQ__Discount__c` to RCA Percent attribute crosswalk. The follow-up offline run passed 38 tests with three live tests excluded. The console endpoint was backed up. Automatic approval review rejected the public tunnel, so the console endpoint was left as found. Manual dispatch awaits an approved route to the isolated service.

The operator submitted Q-00566 and Q-00576 in console batch `a1MdN000007tUHZUA2`. Both jobs (`MJ-001559` and `MJ-001558`, respectively) reported `DISPATCH_FAILED` with Salesforce HTTP 503 `ERR_DNS_FAIL` for the prior tunnel hostname. A target query by `Legacy_Quote__c` found zero RCA quotes for the two source IDs, and neither job had a reprice result. Retry the failed batch after verifying the console route to the isolated service.

The operator restored the route and used Retry Failed. Batch `a1MdN000007tW01UAE` reached the Python worker. Attempt 2 returned `MULTI_YEAR` for Q-00566 and `HAS_BUNDLE` for Q-00576, both from legacy validation. Target readback still found zero RCA quotes. After confirming there were zero active migration or reprice batches, the local Python worker was restarted on the existing route with process-scoped Phase 19 settings. The profile enables `Quote|false|Draft|ramp` and `Quote|false|Draft|attribute+bundle`, restricts both dispatch routes to the two exact CPQ IDs, loads the test attribute crosswalk, and uses an isolated request database. The default configuration and Salesforce endpoint settings were left as found.

The next manual retry reached Phase 19 in batch `a1MdN000007tW85UAE`. Q-00576 migrated to RCA quote `0Q0dN000003NlnhSAC` and passed automatic repricing. Readback verified kit, controller, and module quantities of 2, 2, and 4, with respective line totals of 1,000.00, 0.00, and 200.00 USD. The two relationships share the kit root. The controller has the expected 10% attribute and the quote subtotal is 1,200.00 USD.

Q-00566 failed in native Create Ramp Deal because the persisted RCA anchor carried `UnitPriceUplift = 0.0` despite the load omitting that field. The worker compensated the partial write. The integration user verified the deleted anchor and its stored zero. The Python loader now clears a stored zero on line-ramp anchors, verifies the value is null, and holds a nonzero uplift for an explicit mapping decision. Salesforce exposes the field as nullable and writable for the integration user. The fix passed 42 offline tests with three live tests excluded. The next console run still needs to verify the native save and price parity for Q-00566.

Attempt 4 for Q-00566 in batch `a1MdN000007tWxhUAE` cleared the uplift and saved both annual segments with matching dates. The native context update returned HTTP 500 while applying the segment quantities, and the worker compensated the incomplete quote. A temporary RCA-only probe confirmed that patching mapped values directly onto the saved `QuoteLineItem` segments preserves the native ramp and segment identifiers.

RCA persisted `SubscriptionTerm = 24` on both annual segment records. The plan now expects the whole schedule term on each native line ramp record and verifies each annual period through its individual dates. A second live probe exercised the updated Python loader and full structure readback with two annual segments and a one-time fee. Repricing confirmed quantities 2, 3, and 1, line totals of 200.00, 300.00, and 500.00 USD, and the 1,000.00 USD quote subtotal. Both temporary RCA probes were removed and verified absent.

Attempt 5 in console batch `a1MdN000007tXfFUAU` migrated Q-00566 to RCA quote `0Q0dN000003NmrpSAC` and passed automatic repricing. Readback confirmed three persisted line items. Year 1 covers 1 January to 31 December 2027 and Year 2 covers 1 January to 31 December 2028. They share a native ramp identifier and have distinct segment identifiers. The one-time fee is standalone. The observed quantities, line totals, and subtotal match the probe figures above and the saved CPQ baseline.

[Phase 20](Phase-20-Ramped-Bundle-Design.md) covers one CPQ bundle parent with annual ramped children and the corresponding RCA parent allocation across group ramp segments.
