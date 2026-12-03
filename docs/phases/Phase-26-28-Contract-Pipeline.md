# Phases 26–28 — Contract migration pipeline (endpoint, discovery, plan, load, assets)

| | |
|---|---|
| Status | ✅ Done (2026-12-03). Built as one pipeline. 74 offline tests pass. Live batch `MB a1MdN000007woWfUAI`: 6 migrated, 3 correctly blocked |
| Decisions | D-133 in the [decision log](../DECISIONS.md) |
| Recipe | [Phase 24](Phase-24-Native-Spike.md) (D-127 … D-131) |
| Next | Phase 29: Contracts tab in the Migration Console |

## 1. How it works
Salesforce calls `POST /v1/contract-migrations` (dispatch from Phase 25). It returns 202, and a background run takes each contract in turn:

| Job `Status__c` / `Stage__c` | Module | What happens |
|---|---|---|
| Extracting / Discovery | `app/contracts/discover.py` | Rules R1–R11 (Phase 22). Original order via `Contract.SBQQ__Quote__c`; amendment orders via master-contract quotes; renewal quotes excluded; all lines of those orders plus every line linked to the contract; subscriptions by contract. Id lists are chunked (`soql.query_in`) |
| Validating / Validation | `validate.py` | First-release blocks (D-116): `HAS_AMENDMENTS`, `SHARED_ORDER`, `RENEWAL_ORIGIN_NOT_SUPPORTED`, `MDQ_NOT_SUPPORTED`, `EVERGREEN_NOT_SUPPORTED`, `LINEAGE_CONFLICT`, `DISCOVERY_INCOMPLETE`, `NOT_A_CPQ_CONTRACT`. **A blocked contract fails here: no target write** (D-115) |
| Transforming / Plan | `plan.py` | Catalog: `Legacy_CPQ_Product__c`, then the default selling model, then the price book entry, then ProductRelatedComponent. Pure plan; see the price rule below. `UNMAPPED_PRODUCT`, `UNMAPPED_BUNDLE_COMPONENT`, `PARTIAL_TERM_NOT_SUPPORTED` |
| Loading / Contract … Marker | `load.py` | The Phase 24 recipe: Contract (Draft) + RLM usage → **activate contract** → Draft Order + usage + `OrderAction` Add → lines → bundle `OrderItemRelationship` → **Force pricing once** → every line must equal CPQ (`PRICE_MISMATCH` keeps it Draft) → **activate order** → the org flow assetizes → one asset per line (`ASSET_CORRELATION_AMBIGUOUS`) → `Migrated_To_RCA_Contract__c` on the source |
| Succeeded / Done | `workers/contract_tasks.py` | `RCA_Contract__c`, `Order_Count__c`, `Asset_Count__c`, `Mapping_Snapshot__c` (discovery + plan JSON). The batch roll-up is shared with quotes. **It never reprices** |

**Price rule:** RCA `UnitPrice` = the CPQ booked price per RCA pricing term, so that `UnitPrice × Quantity × PricingTermCount` equals the CPQ total exactly.
- Annual, 12 months: 90 × 10 × 1 = 900.
- Monthly: CPQ 120 for 12 months → 10 × 5 × 12 = 600.
- One-time: the CPQ unit price.
- A term that isn't a whole number of pricing terms is blocked (D-109), never repriced.

**Restart safety:** every created record carries a unique legacy key: `Legacy_CPQ_Contract__c`, `Legacy_CPQ_Order__c`, `Legacy_CPQ_Order_Item__c`. On retry the loader finds what exists and continues (Draft → priced → activated → assets). An asset-generation timeout leaves the order activated, and the retry resumes at the asset check. Nothing is ever deleted.

## 2. Configuration
In `migration-service/.env`:
- `CONTRACT_MIGRATION_ENABLED=true`. The endpoint returns 403 while this is off.
- Optional `CONTRACT_FIXTURE_IDS=[...]` allowlist.
- `EXPECTED_ORG_ID` defaults to cpq2rca.

The integration user's `Contract_Migration_Integration` permission set gives:
- **write access** to Contract, Order, OrderItem and Asset;
- **read-only access** to CPQ subscriptions, quotes, quote lines and opportunities.

Regenerate the field permissions with `python scripts/phase26/gen_permissions.py`.

## 3. Evidence (2026-12-03)
`scripts/phase26/dry_run.py` gave the expected READY / BLOCKED verdict for all 13 fixture contracts (read-only). Then the live batch started from Apex (`ContractMigrationController.startContractMigration`), through the Named Credential and tunnel:

| CPQ contract | Fixture | Result | RCA |
|---|---|---|---|
| #00000128 | K01 annual, 10 % discount | ✅ | #00000141: order 900.00 = CPQ, 1 asset |
| #00000129 | K02 monthly | ✅ | #00000142: 5 × 10 × 12 = 600.00 = CPQ |
| #00000130 | K04 subscription + one-time (D-118 line) | ✅ | #00000143: 500 + 500, 2 assets |
| #00000126 | K05 mixed bundle | ✅ | #00000144: 3 assets, 2 asset relationships |
| #00000127 | K06 nested bundle, zero-price component | ✅ | #00000145: 4 assets (controller 0.00), 2 relationships |
| #00000134 | K11 expired contract with a later renewal | ✅ | #00000146: 2025-12-01 … 2026-11-30, renewal excluded |
| #00000131 | K07 amended | ⛔ `HAS_AMENDMENTS` | — |
| #00000135 | K12 shared order | ⛔ `SHARED_ORDER` | — |
| #00000137 | Renewal-origin contract | ⛔ `RENEWAL_ORIGIN_NOT_SUPPORTED` | — |

`scripts/phase26/verify_run.py` confirmed that:
- every RCA line total equals the CPQ total;
- every asset has an asset–contract link;
- the bundle hierarchies exist and all markers are set;
- re-running `load()` for K01 created nothing (6 migrated orders before and after).

## 4. Open / next
- Phase 29: the Contracts tab in the console (the Apex is ready).
- Phase 30: amendment replay (D-110 / D-125 proration).
- Backlog: B25 preview mode, B26 volume, B28 durable queue, B29 renewal-origin and evergreen, B30 MDQ, B31 shared orders.
