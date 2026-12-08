# Phase 20 — Bundles with ramped children

> **Status, 2026-12-07 (D-150):** bundle ramps migrate with the normal quote migration; the `PHASE19_*` environment profile in section below is obsolete (the switches were removed). Live proof: TQ-20 in [TEST-CASES.md](../TEST-CASES.md).

| Item | Detail |
|---|---|
| Scope | Quote data. One flat term-defined bundle on a shared annual schedule. |
| Target org | `cpq2rca` (`00DdN000012SXAgUAO`) |
| Release | Implementation and rehearsals complete. Operator console acceptance pending. |
| Decisions | [D-104 and D-105](../DECISIONS.md) |
| Coverage | [Quote structure coverage](../Quote-Structure-Coverage.md): supported, held, and uncovered structures |

## Native structure and field mapping

An RCA group ramp represents the bundle with one parent and its direct child options in each annual segment. RCA line ramps exclude bundles. The Python loader uses the existing group ramp and clone operations. Orders, Contracts, Assets, and lifecycle actions remain outside this quote migration. [Salesforce ramp considerations](https://help.salesforce.com/s/articleView?id=sf.qocal_considerations_ramp_deals.htm&language=en_US&type=5)

| CPQ source | RCA destination and rule |
|---|---|
| `SBQQ__QuoteLine__c.SBQQ__Bundle__c`, `SBQQ__RequiredBy__c`, `SBQQ__ProductOption__c` | Identify the root and its static options by source line ID. Resolve each child to a unique `ProductRelatedComponent`. Each `QuoteLineRelationship` points to the parent and root in its own segment. |
| `SBQQ__SegmentKey__c`, `SBQQ__SegmentIndex__c`, effective start and end dates | Match the numbered MDQ rows to ordered annual dates. Create a `QuoteLineGroup` schedule and one child group per interval. RCA generates `RampIdentifier` and `SegmentIdentifier`. |
| Parent and non-MDQ recurring child `SBQQ__NetTotal__c` | Split each source row's own whole-term net total in minor units. Carry any remainder to the last segment. Amounts already present on valid MDQ child rows remain assigned to their original years. The flat parent has a single source row. A separate source schema for explicit parent period prices has yet to be identified. |
| `SBQQ__Quantity__c`, `SBQQ__EffectiveQuantity__c`, `SBQQ__OptionType__c`, `SBQQ__Bundled__c` | Validate the actual quantity against the component scale and bundle price inclusion. Preserve source quantities on the saved `QuoteLineItem` rows. Included child prices must reconcile to zero. |
| Allocated line totals | Compute the annual `UnitPrice` and `CPQ_Final_Price__c` per unit using the verified one-period pricing basis. Hold values whose sales price precision cannot reproduce the amount. The existing RCA pricing procedure owns calculated line totals and the quote subtotal. |
| CPQ source line ID | Set `QuoteLineItem.Legacy_Quote_Line__c` on the earliest corresponding RCA line. Additional copies have no value in that unique 18-character field. Track every copied record and its allocation in the existing job snapshot. |

All `SBQQ__` fields above are CPQ managed-package custom fields. `UnitPrice`, the catalog component and relationship fields, and the ramp identifiers are RCA standard fields. `CPQ_Final_Price__c`, `Legacy_Quote_Line__c`, and the job's `Mapping_Snapshot__c` are existing project custom fields. `QuoteLineGroup.RLM_RampMode__c` and `RLM_UpliftPercent__c` are org custom fields read by the group triggers. The migration payload omits both trigger fields. The saved CPQ segment key serves as source identity for grouping, while RCA generates its own schedule and segment identity. [Phase 19 field inventory](Phase-19-Field-Inventory.md)

## Python load and recovery

1. Capability-driven extraction resolves one compatible price book, annual selling models, and component mappings. Validation recognizes `Quote|false|Draft|bundle-ramp` separately from a standalone ramp and a separate bundle on one quote.
2. Transformation creates a deterministic entry for every target line. Snapshot version 3 reserves space for source IDs, segment dates, allocated prices, topology, and the eventual target IDs. Older snapshots remain readable.
3. The write journal covers the quote, schedule, first segment, and its bundle relationships. The documented `EditGroup` graph uses record IDs as references, includes sort order, and uses `System` pricing during group conversion. Cloning the last segment creates a new parent and local child relationships. The loader verifies each result before assigning legacy keys or prices. [Group ramp actions](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-requests-group-ramp-action-input.html) · [Clone Sales Transaction](https://developer.salesforce.com/docs/revenue/revenue-management/guide/connect-resources-clone-sales-transaction.html)
4. Persist verified target IDs before marking the quote migrated. A completed retry rechecks structure and lineage. A terminal write failure follows existing quote-scoped compensation. An unconfirmed write stops the retry. Automatic and manual repricing compare each target line, each source line's combined allocations, and the quote subtotal against the saved baseline.

## Live evidence and rollout

| Test | Result |
|---|---|
| Retained CPQ fixture Q-00657 (`a0zdN000000dLpNQAU`) | Integration-user readback found one parent totaling 100.14 USD, two MDQ child rows totaling 200.00 and 300.00 USD, and one sibling totaling 120.16 USD. The two child rows share the same static option and parent. The saved CPQ subtotal is **720.30 USD**. |
| Retained native RCA proof (`0Q0dN000003NnxZSAS`) | Verified six lines, four segment-local relationships, annual periods in 2027 and 2028, and one pricing period per line. Repricing preserved the worked example of 50.00 and 50.01 USD for the parent, 200.00 and 300.00 USD for the ramped child, and 60.00 USD per year for the sibling. Subtotal **720.01 USD**. |
| Retained Python loader rehearsal (`0Q0dN000003NoFJSA0`) | The integration identity ran the new loader against the actual CPQ plan in a separate RCA test quote with test-only line keys. Verified all six lines and the version 3 baseline. Force/Skip repricing reconciled to **720.30 USD**. |
| Integration access | Initial grouped line creation failed because the org triggers queried two inaccessible custom fields. The dedicated permission set grants read-only access to `QuoteLineGroup.RLM_RampMode__c` and `QuoteLineGroup.RLM_UpliftPercent__c` for the existing integration identity. Those fields are prerequisites for this org's grouped write path. |
| Console target for Q-00657 | Expect parent allocations of 50.07 USD per year, recurring sibling allocations of 60.08 USD per year, MDQ totals of 200.00 and 300.00 USD, and exactly six lines and four relationships. Migration and automatic reprice must both succeed and the RCA subtotal must match **720.30 USD**. |

The existing shape allowlist controls rollout. The 30 November setup check verified the existing tunnel and the worker's fixture restriction to Q-00657. The default setting leaves the combination disabled. Nested bundles, mixed selling models, differing calendars, attributes, source groups, and separate ramps beside a bundle remain held for their own mapping and live fixtures. The offline suite passed 59 tests, with three live test cases excluded from that run.

### Operator console acceptance

1. In the `cpq2rca` Migration Console, select **Q-00657** and click **Migrate Selected**. Use the console-created job as evidence. The two rehearsal quotes listed above are separate RCA records.
2. Wait for both migration and automatic reprice to show **Succeeded**. Record the batch ID, job ID, and target quote ID. The migration job should report **4 source lines** and **6 migrated lines**.
3. Open the target quote through the job. In the related records, check one schedule with two annual groups, six quote lines, and four bundle links. Both children in each year should point to that year's parent. The original parent and sibling source IDs appear on their earliest target lines. Their later copies are linked in the job's version 3 snapshot.
4. Verify the saved values below and the **720.30 USD** quote subtotal. Record the observed results before broadening the allowlist.

| Saved line | Year 1 · 1 Jan–31 Dec 2027 | Year 2 · 1 Jan–31 Dec 2028 |
|---|---:|---:|
| Bundle parent | Qty 1 · 50.07 USD | Qty 1 · 50.07 USD |
| Ramped child | Qty 2 · 200.00 USD | Qty 3 · 300.00 USD |
| Recurring sibling | Qty 1 · 60.08 USD | Qty 1 · 60.08 USD |
| **Group subtotal** | **310.15 USD** | **410.15 USD** |

If the console reports a hold, use the job's error code and message to identify the missing prerequisite. If the load result is unconfirmed, check the recorded target and operation before retrying. A successful migration with `PRICE_DRIFT` retains the RCA quote and reports the price mismatch in reprice tracking.

### Recreate the scoped worker profile

When a restart is needed, set the following process environment values in the PowerShell session that starts the existing Python API. Use the existing [local service runbook](../../migration-service/README.md) for the API restart and route checks. Keep a separate data directory for the pilot.

```powershell
$env:PHASE19_ENABLED = 'true'
$env:PHASE19_VERIFIED_SHAPES = '["Quote|false|Draft|bundle-ramp"]'
$env:PHASE19_FIXTURE_QUOTE_IDS = '["a0zdN000000dLpNQAU"]'
$env:REPRICE_ENABLED = 'true'
$env:DATA_DIR = Join-Path (Get-Location) 'migration-service/data/phase20-console-20261130'
```

The Apex seeder is [phase20_seed_ramped_bundle.apex](../../scripts/apex/phase20_seed_ramped_bundle.apex). The [proof script](../../scripts/phase20/prove_native.py) reads the source fixture by default and builds or verifies the separate native RCA probe with `--probe`. The [read-only permission set](../../scripts/phase20/metadata/permissionsets/Phase20_RCA_Group_Read.permissionset-meta.xml) documents the integration user's two existing group-field permissions.
