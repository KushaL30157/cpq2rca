# Phase 25 — Contract migration: metadata and Apex

| | |
|---|---|
| Status | ✅ Done (2026-12-03). Deployed to `cpq2rca`; 34/34 Apex tests pass (existing quote tests unchanged) |
| Decisions | D-132 in the [decision log](../DECISIONS.md) |
| Next | Phase 26: `POST /v1/contract-migrations`, discovery and validation in Python |

## What was added

| Area | Change |
|---|---|
| `Migration_Batch__c.Type__c` | New value `Contract Migration` |
| `Migration_Job__c` | `Source_Type__c` (Quote / Contract; blank = Quote), `CPQ_Contract__c` and `RCA_Contract__c` (Lookup Contract), `Stage__c` (Text 40), `Order_Count__c`, `Asset_Count__c` |
| Contract | `Legacy_CPQ_Contract__c` (Text 18, external Id, unique; set on the **new RCA** contract), `Migrated_To_RCA_Contract__c` (Lookup Contract; the D-117 marker on the **source** contract) |
| Order | `Legacy_CPQ_Order__c` (Text 18, external Id, unique), `Migration_Job__c` (Lookup) |
| OrderItem | `Legacy_CPQ_Order_Item__c` (Text 18, external Id, unique) |
| `ContractMigrationController` | `getContracts(accountId, migrationFilter)` lists CPQ contracts (`SBQQ__Quote__c` set, not a migration target). `startContractMigration(contractIds)` takes at most 20. `getContractBatchStatus(batchId)` and `retryContractFailed(batchId)` |
| `ContractDispatchQueueable` | `POST callout:Migration_Service/v1/contract-migrations` `{batchId, orgId, requestedBy, jobs:[{jobId, cpqContractId, attempt}]}`. Only 202 is success, as for quotes |
| `MigrationConsoleController.retryFailed` | Rejects contract batches. The quote dispatch class is unchanged |
| Permission sets | `Migration_Console_User`: the new classes, Contract read, the new job fields. `Migration_Integration` and `Migration_Admin`: the new job fields. `Contract_Migration_Integration` and `Migration_Admin`: the new Contract, Order and OrderItem fields |

## Rules (D-132)
- **Job key:** the raw 18-char CPQ Contract Id, in the existing Text(18) unique `Idempotency_Key__c`. Contract Ids (`800…`) cannot collide with quote Ids.
- **Statuses:** contract jobs reuse `Status__c` (Queued, Extracting, Validating, Transforming, Loading, Succeeded, Failed), so the batch roll-ups and console colours keep working. The finer step goes in `Stage__c`.
- **A succeeded contract can't be started again.** Its RCA orders are activated and can't be deleted. Running and non-CPQ contracts are rejected all-or-nothing, with the reasons listed.

## Tests
`ContractMigrationControllerTest` covers six cases:
1. listing and filters, excluding RCA targets;
2. start, batch and job fields, 202 dispatch;
3. the rejections (succeeded, running, non-CPQ, empty);
4. retry and requeue;
5. quote-batch rejection;
6. payload shape and dispatch failure.

**Deployment note:** deploying the permission sets and running the new tests in the same deploy failed ("fields being inaccessible on Contract"), because new field permissions aren't in effect during that deploy's test run. Deploy with `NoTestRun`, then run the tests:
```powershell
sf project deploy start --source-dir force-app/main/default/classes ... --test-level NoTestRun --target-org cpq2rca
sf apex run test --class-names ContractMigrationControllerTest --class-names MigrationConsoleControllerTest --class-names MigrationDispatchQueueableTest --class-names MigrationRepriceTest --target-org cpq2rca
```
