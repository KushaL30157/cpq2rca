# Phase 39: reuse the CPQ contract in RCA, and link the RCA records to the CPQ history (design)

Status: **done: design (39a), spike (39b), build (39c), deploy and showcase run (39d), 11 December 2026.** The service
in cpq2rca runs with `CONTRACT_REUSE_SOURCE=true`. Spike results: section 8. What 39c built: section 12. The 39d run:
section 13. Everything about today's behaviour points to the
code, or to read-only queries in cpq2rca.

## 1. Why

Today the contract migration creates a **new RCA contract** for every CPQ contract (D-112), and leaves the CPQ contract
with only a migrated marker (D-117). One customer agreement then has two contracts:
- the **CPQ contract**, with the quotes, orders, subscriptions and the CPQ Amend button;
- the **RCA contract**, with the migrated orders, the assets and any migrated amendment quotes.

Users must know which one to open. The contract number they know is the CPQ one. Anything else that points at the
contract stays on the CPQ one: related lists, documents, cases, reports, external systems.

**Phase 39 asks three things:**
1. Use the same contract: the RCA orders, assets and amendment quotes attach to the original CPQ contract.
2. What can be done with the existing CPQ orders and quotes.
3. How the RCA orders and quotes attach to the contract.

**Your choices so far:**
- **A switch, for new runs only.** Contracts already migrated keep their separate RCA contract.
- **A reused contract moves to the RCA page.** CPQ data stays as history.
- **Links back to the CPQ history:** the sales deal on each RCA order; lookups from each RCA order to its CPQ order and
  CPQ quote; the contract on the old CPQ orders. The last one is refused by the platform (section 8, Q5).

## 2. Today: what links where

**The new RCA contract:**
- **Built** in [plan.py:136-138](../../migration-service/app/contracts/plan.py): Draft, `Legacy_CPQ_Contract__c` = the
  CPQ contract Id, with the account, start date and term of the CPQ contract.
- **Loaded** in [load.py:50-56](../../migration-service/app/contracts/load.py): found again by
  `Legacy_CPQ_Contract__c`, or created, then given an `AppUsageAssignment` (RevenueLifecycleManagement, :250-252) and
  activated before any order (D-129).
- **Orders:** each RCA order is created with `ContractId` = the new contract: the original order (load.py:60) and each
  amendment order (:109).
- **Marker:** the CPQ contract gets `Migrated_To_RCA_Contract__c` last, only after reconcile passes
  ([contract_tasks.py:96](../../migration-service/app/workers/contract_tasks.py), load.py:84-86).
- **Record type:** [ContractRecordType](../../force-app/main/default/classes/ContractRecordType.cls) (trigger, before
  insert and update) gives `CPQ_Contract` to a contract with `SBQQ__Quote__c` and no `Legacy_CPQ_Contract__c`, and
  `RCA_Contract` to every other.

**How records point at a contract in cpq2rca** (from the org's object descriptions):

| Object | Field | Who sets it today |
|---|---|---|
| Order | `ContractId` (also `PricingContractId`) | The migration, on RCA orders. **Empty on every CPQ order** (discovery rule R3) |
| Quote (RCA) | `ContractId` (also `PricingContractId`) | Phase 34, on RCA amendment quotes |
| Asset, OrderItem, QuoteLineItem, AssetStatePeriod | `BindingInstanceTargetId` | Not set by the migration |
| AssetContractRelationship | `ContractId` | RCA, at assetization of an activated order |
| OrderItem (CPQ) | `SBQQ__Contract__c` | CPQ, on contracted order lines |
| SBQQ__Subscription__c | `SBQQ__Contract__c` | CPQ |
| SBQQ__Quote__c | `SBQQ__MasterContract__c` | CPQ, on amendment quotes |
| Opportunity | `SBQQ__AmendedContract__c`, `SBQQ__RenewedContract__c` | CPQ |

**Phase 34 amendment quotes:**
- They find the RCA contract by `Legacy_CPQ_Contract__c = SBQQ__MasterContract__c`
  ([amendment_quote.py:107-113](../../migration-service/app/migration/amendment_quote.py)).
- They set `Quote.ContractId` to it (:283).
- They find the assets through `OrderItem WHERE Order.ContractId = … AND Legacy_CPQ_Order_Item__c = …` (:142).

**The links between the RCA side and CPQ:**
- The RCA order has only the CPQ order Id, as text in `Legacy_CPQ_Order__c`. No lookup, no opportunity.
- RCA orders never carry `SBQQ__Quote__c`, `SBQQ__Contracted__c` or `SBQQ__ContractingMethod__c` (Phase 22), so CPQ
  never treats them as CPQ orders.

## 3. What can and cannot be done with the existing CPQ records

| CPQ record | Can it become an RCA record? | What we can do |
|---|---|---|
| **CPQ orders** (activated) | **No.** RCA needs its own order structure: OrderAction, a priced sales transaction, and assetization when the order is activated. CPQ orders are already activated, have none of these, and activating them again (if it were possible) would create the assets a second time. | Keep them as history. **Link** them from each RCA order with a lookup (section 6). Setting `ContractId` on the CPQ orders is refused by the platform (spike Q5, section 6). |
| **Ordered CPQ quotes** | **No** (D-156: they migrate only with their contract) | Keep as history. Each RCA order gets a lookup to the CPQ quote it came from, and its opportunity. |
| **Draft CPQ amendment quotes** | **Yes**, as today (Phase 34): a native RCA amendment quote | The RCA quote's `ContractId` becomes the reused contract itself (section 5) |
| **Other CPQ quotes** (new sales, not ordered) | **Yes**, as today: the Quotes tab makes an RCA quote | Unchanged. They have no contract until they are ordered in RCA |
| **CPQ subscriptions** | No. RCA assets replace them | Keep as history, still on the contract (`SBQQ__Contract__c`). The contract then shows both the CPQ subscriptions and the RCA assets; the RCA page shows only the assets |
| **CPQ assets** (one-time products) | No | Keep as history. RCA creates its own assets, as today, so one-time products appear twice on the account in both modes |
| **Renewals** | Out of scope (R2, D-126) | Unchanged |

## 4. How the RCA orders and quotes attach to the contract

These links are the same in both modes. Only the contract they point to differs.

| RCA record | Link | New contract (today) | Reused contract (Phase 39) |
|---|---|---|---|
| Original order and each amendment order | `Order.ContractId` | The new RCA contract | **The CPQ contract** |
| Assets | `AssetContractRelationship`, created by RCA at activation | The new RCA contract | **The CPQ contract** (proven in the spike) |
| Amendment quote (Phase 34) | `Quote.ContractId` | The RCA contract found by `Legacy_CPQ_Contract__c` | **The master contract itself** |
| Later RCA changes (amend, renew, cancel in RCA after migration) | RCA's own processes from the assets and the contract | The new RCA contract | **The CPQ contract**: change orders proven in the spike; native RCA Amend, Renew and Cancel not tested |

## 5. Reuse design, behind a switch

**Switch:** `CONTRACT_REUSE_SOURCE` in [config.py](../../migration-service/app/core/config.py), default **off**.
- With the switch off, nothing changes.
- A retry continues in the mode it started in, even if the switch has changed since. The mode is read back from the
  org (`load.contract_target`): a separate contract with `Legacy_CPQ_Contract__c` = the CPQ contract means new mode;
  `RCA_Managed__c`, or RCA orders already on the CPQ contract, means in place; otherwise the switch decides. The job's
  mapping snapshot records `contractMode` (`new` or `reuse`).

**Marker on a reused contract:** a new field, for example `RCA_Managed__c` (checkbox), set on the CPQ contract when it
is migrated in place.
- `Legacy_CPQ_Contract__c` stays empty on it. That field still means "a separate RCA contract made from this Id", so
  its unique key, the validate check
  ([validate.py:15-16](../../migration-service/app/contracts/validate.py)) and the Contracts tab list keep working.
- `Migrated_To_RCA_Contract__c` is not used in reuse mode, because it would point at itself.
- `Migration_Job__c.RCA_Contract__c` = the same contract Id, so the console shows a link as today.

**Changes, step by step** (built in 39c, not now):

| Step | Change in reuse mode |
|---|---|
| validate | A contract marked `RCA_Managed__c` is already migrated: refuse it, as a Succeeded contract is refused today. A CPQ contract that isn't **Activated** is activated in place at load, as the new contract is today. The spike activated a Draft CPQ contract this way with no CPQ side effects (section 8, Q6). |
| plan | No Contract record in the plan. The orders and lines are planned as today. |
| load | No Contract insert: `contract_id` is the CPQ contract. `_ensure_usage` adds the RevenueLifecycleManagement `AppUsageAssignment` to it. Orders are created with `ContractId` = the CPQ contract, plus the new links (section 6). |
| reconcile | Unchanged: it compares each asset's `AssetStatePeriod` timeline with CPQ. |
| mark (last, after reconcile) | Set `RCA_Managed__c`; the record type trigger then moves the contract to `RCA_Contract`. (`ContractId` on the CPQ orders is dropped, section 6.) |
| Amendment quotes (Phase 34) | If the master contract is `RCA_Managed__c`, it is the RCA contract; otherwise the lookup by `Legacy_CPQ_Contract__c` runs, as today. |
| Contracts tab | The list still shows the contract, with the RCA contract link = itself. Migrate Selected refuses `RCA_Managed__c` contracts. The family pop-up (Phase 38) already finds RCA orders by `Legacy_CPQ_Order__c` and CPQ orders by `SBQQ__Quote__c`, so both sides appear on one contract. |
| Record type trigger | `RCA_Managed__c` gives `RCA_Contract`, before the current `SBQQ__Quote__c` rule. |

**Queries that use `Order.ContractId`:**
- In reuse mode, CPQ orders and RCA orders share the contract.
- Today only the amendment-quote asset lookup filters on `Order.ContractId` (amendment_quote.py:142). It also filters
  on `Legacy_CPQ_Order_Item__c`, which only RCA lines have, so it stays correct.
- Rule for new code: always filter `Legacy_CPQ_Order__c != null` to mean an RCA order. The showcase scripts already do.

**Retry and rollback:**
- A Failed job is retried as today: the same idempotency keys, `Legacy_CPQ_Order__c` and `Legacy_CPQ_Order_Item__c`.
- **What gets harder:** activated RCA orders cannot be deleted. Today a failed run leaves them on a separate contract,
  which can be ignored. In reuse mode, they stay **on the customer's original contract**.
- This is the main cost of reuse. It's why the switch exists, and why the spike comes first.

## 6. Links back to the CPQ history

| Link | Field | Value | Mode |
|---|---|---|---|
| **RCA order → sales deal** | `Order.OpportunityId` (standard) | The `SBQQ__Opportunity2__c` of the CPQ quote of that order: the original quote for the original order, the amendment quote for an amendment order | Both |
| **RCA order → CPQ order** | New lookup, e.g. `Migrated_From_CPQ_Order__c` (Order) | The CPQ order. `Legacy_CPQ_Order__c` stays as the unique key | Both |
| **RCA order → CPQ quote** | New lookup, e.g. `Migrated_From_CPQ_Quote__c` (SBQQ__Quote__c) | The CPQ quote of that order | Both |
| ~~**CPQ order → contract**~~ | `Order.ContractId` on the CPQ orders | **Refused by the platform** (spike Q5): activated orders are locked | **Dropped** (your decision) |

For the two new lookups:
- add entries to the mapping catalog ([catalog.py](../../migration-service/app/mappings/catalog.py)), so Review
  Mapping shows them (built: the two lookups as DIRECT from the CPQ order, `OpportunityId` as LOOKUP);
- add read access in the console permission set, and edit access in the integration permission set.

**`ContractId` on the CPQ orders: refused (spike Q5).**
- Salesforce rejects the change on an activated order: `ENTITY_IS_LOCKED: You can't edit this order because it's been
  activated or superseded.` All CPQ orders being migrated are activated.
- **Without it:**
  - the contract's standard Orders related list shows only the RCA orders;
  - the CPQ orders stay reachable from each RCA order (the new lookup) and from the Phase 38 family pop-up, which
    finds them by `SBQQ__Quote__c`.
- **Decision: dropped** (your decision, "Drop it"). The lookup and the pop-up already connect both sides. A second
  spike with the "Edit Activated Orders" user permission was the other option; it isn't planned.
- Discovery keeps finding CPQ orders by `SBQQ__Quote__c` (R1, R2) and never by `ContractId`, so this doesn't change
  what is migrated.

## 7. Protecting a reused contract from CPQ changes

Moving the contract to the `RCA_Contract` record type gives it the RCA page, with the Managed Assets viewer and the
RCA layout. **That is not enough on its own:**
- **CPQ's Amend button is also on the RCA layout.** Both `Contract-CPQ Contract View` and `Contract-RCA Contract View`
  have the `SBQQ__Amend` custom button. **Built in 39c:** it comes off the RCA layout, for every RCA contract.
- **The CPQ renewal checkboxes** (`SBQQ__RenewalForecast__c`, `SBQQ__RenewalQuoted__c`) are on the CPQ layout only.
  Checking them makes CPQ create a renewal opportunity or quote.
  - On the RCA layout they can't be set by hand.
  - If either was already checked before migration, CPQ has already created the renewal records. This becomes a
    validate check: a warning, or a block. **Your decision: no check** ("dont do anything, i dont see any problem now").
- **Anything outside the page** (APIs, other automation, CPQ scheduled jobs) can still act on the contract. Not using
  CPQ on a migrated contract stays a process rule, as in D-117.

## 8. Spike results (39b, 11 December 2026)

**What ran:** [spike_reuse_contract.py](../../scripts/phase39/spike_reuse_contract.py) on TC-02, CPQ contract
00000237 (an original sale of 10, then a mid-term increase to 15).
- It used the service's own discovery, validation, plan, order load, amendment replay and reconcile, unchanged. Only
  the Contract step differed: no insert, and the CPQ contract was the target.
- There was no console job and no marker.
- The contract's fields and related records were compared before and after (`snapshot` and `diff`).

**Result:** the plan was 1 order with 1 line plus 1 amendment.
- The CPQ contract was activated in place.
- RCA order **00000331** (2026-01-01, 1,000.00) and the change order **00000332** (2026-07-01, 250.00) were priced,
  checked against CPQ and activated, both with `ContractId` = 00000237.
- 1 asset was created: quantity 10 from 2026-01-01, then 15 from 2026-07-01.
- Reconcile: OK.
- The Phase 38 family pop-up shows both CPQ orders as "Succeeded" with their RCA orders (00000331, 00000332).

| # | Question | Answer |
|---|---|---|
| 1 | Do CPQ triggers react to RCA orders on a CPQ contract? | **No.** Unchanged: opportunities (44), CPQ quotes (44), subscriptions (2 on the contract, 78 on the account), contracts (15), the CPQ orders, and `SBQQ__Order__c`. The RCA orders have `SBQQ__Contracted__c` = false and no `SBQQ__Quote__c` |
| 2 | Does RCA link the assets to a CPQ contract? | **Yes.** One `AssetContractRelationship` row (2026-01-01 → 2026-12-31) on 00000237. The Managed Assets viewer is on the RCA page only, so it shows once the contract has the RCA record type (39c) |
| 3 | RevenueLifecycleManagement `AppUsageAssignment` on a CPQ contract? | **Yes**, created by the service's own `_ensure_usage` |
| 4 | Update and record type change on an activated contract | **Update: accepted.** A field update on the activated contract changed nothing else; CPQ didn't react. **Record type: not testable yet.** The current trigger always gives `CPQ_Contract` to a contract with `SBQQ__Quote__c`; the rule change is part of 39c and is checked in 39d |
| 5 | `ContractId` on an activated CPQ order | **Refused:** `ENTITY_IS_LOCKED` (section 6) |
| 6 | Activating a Draft CPQ contract in place | **Works.** Changed fields: `Status` Draft → Activated, `ActivatedDate`, `ActivatedById`, and the CPQ formula `SBQQ__ActiveContract__c` 0 → 1. Nothing else changed. An **Expired** contract wasn't tested; the showcase has none |
| 7 | Later changes on a reused contract | **Change orders: yes.** The amendment replay is an RCA change order (Amend action on the asset), and it worked on the CPQ contract. **Native RCA Amend, Renew or Cancel** from the UI or API: not tested. The project doesn't use them (Phase 24) |
| 8 | Reports, list views and integrations | Not a spike question: listed for your review. With reuse, the number of contracts stays the same, and the record type changes from CPQ to RCA |

**What the spike leaves in cpq2rca:**
- TC-02 (00000237) is now migrated in place: activated, with 2 RCA orders and 1 asset on it. Activated orders can't be
  deleted.
- It has **no console job and no marker**. Until the showcase is reseeded, **don't migrate TC-02 from the Contracts
  tab**: today's code would create a separate RCA contract and find the existing RCA orders by their legacy keys,
  mixing both modes.
- A reseed (`scripts/showcase/seed.py`) gives a fresh TC-02.

**What changes in the design:**
- Section 6: `ContractId` on CPQ orders is dropped (your decision).
- Section 5: activating a non-activated CPQ contract in place is confirmed.
- Everything else is confirmed as designed.

## 9. Coexistence
- Contracts already migrated keep their separate RCA contract. Nothing converts them.
- New runs reuse the CPQ contract when the switch is on, and create a new contract when it is off.
- The console works with both: the Contracts tab, the family pop-up and the Quotes tab amendment lookup.

## 10. Decisions (recorded in DECISIONS.md)

| Id | Decision |
|---|---|
| D-158 | Reuse the CPQ contract behind `CONTRACT_REUSE_SOURCE` (default off, new runs only); the `RCA_Managed__c` marker; `Legacy_CPQ_Contract__c` stays for separate contracts. Extends D-112 |
| D-159 | Links to the CPQ history: `Order.OpportunityId`, and lookups to the CPQ order and quote. `ContractId` on CPQ orders is dropped (refused on activated orders, spike Q5; your decision "Drop it") |
| D-160 | A reused contract moves to the RCA record type; CPQ Amend comes off that layout; no check on the CPQ renewal flags (your decision). Extends D-117 |

## 11. Next steps (stop for review after each)
1. **39b, spike:** done (section 8).
2. **39c, build:** done (section 12).
   - the switch, marker and links in the service;
   - the record type rule and the layout change;
   - the console;
   - the new fields and permissions;
   - tests.
3. **39d, live:** done (section 13).
   - deploy;
   - run the showcase catalog in reuse mode, with the contracts before the quotes;
   - check the family pop-up;
   - update DECISIONS, Data-Flow-and-APIs and TEST-CASES.

## 12. What 39c built (check-only validated, not deployed)

**Service** (`migration-service`, 183 tests pass, 14 of them new in `tests/test_contract_reuse.py`):
- `CONTRACT_REUSE_SOURCE` in [config.py](../../migration-service/app/core/config.py) and `.env.example`, default false.
- [load.py](../../migration-service/app/contracts/load.py): `contract_target` picks the contract and the mode;
  in place, no Contract insert, usage and activation on the CPQ contract, orders on it; `mark` sets `RCA_Managed__c`
  in place and `Migrated_To_RCA_Contract__c` otherwise.
- [validate.py](../../migration-service/app/contracts/validate.py): `ALREADY_MIGRATED` for a contract marked
  `RCA_Managed__c`. [discover.py](../../migration-service/app/contracts/discover.py) reads `RCA_Managed__c` and the
  quote's `SBQQ__Opportunity2__c`.
- [plan.py](../../migration-service/app/contracts/plan.py) `cpq_links`: `Migrated_From_CPQ_Order__c`,
  `Migrated_From_CPQ_Quote__c` and `OpportunityId` on the initial and every amendment order, in both modes.
- [amendment_quote.py](../../migration-service/app/migration/amendment_quote.py): the master contract itself when it
  is `RCA_Managed__c`.
- [contract_tasks.py](../../migration-service/app/workers/contract_tasks.py): passes the switch, records `contractMode`.
- The mapping catalog lists the four new targets; the drift guard covers them.

**Salesforce** (validated check-only in cpq2rca with ContractMigrationControllerTest and ContractRecordTypeTest,
11 tests, 0 errors, id `0AfdN00000KkwCrSAJ`):
- New fields: `Contract.RCA_Managed__c` (checkbox), `Order.Migrated_From_CPQ_Order__c` (lookup Order),
  `Order.Migrated_From_CPQ_Quote__c` (lookup SBQQ__Quote__c).
- `ContractRecordType.isCpq`: false when `RCA_Managed__c`; test added.
- `ContractMigrationController.startContractMigration`: refuses "already migrated (in place)"; test added.
- `Contract-RCA Contract View`: no `SBQQ__Amend`; RCA Managed shown in "Migrated from CPQ". The Phase 29 generator
  ([build_contract_views.py](../../scripts/phase29/build_contract_views.py)) does the same, so a rerun keeps it.
- Field access: edit in Contract_Migration_Integration and Migration_Admin, read in Migration_Console_User.

**Order of 39d:** deploy the metadata first. The service reads and writes the new fields in **both** modes, so it
must not run the contract path on the new code before they exist.

**Still to check live in 39d:** whether setting `Order.OpportunityId` to the CPQ opportunity makes CPQ or org
automation change the opportunity or the order (before/after snapshot on the first run).

## 13. 39d: deploy and showcase run (11 December 2026)

- Deployed to cpq2rca (deploy `0AfdN00000KlBPXSA3`, from validation `0AfdN00000KkwCrSAJ`). Service restarted with
  `CONTRACT_REUSE_SOURCE=true` (new tunnel; Named Credential re-pointed).
- **Single test, TC-04 (00000239):** Succeeded; 2 RCA orders (00000333, 00000334) and 3 assets on the CPQ contract,
  3 `AssetContractRelationship` rows, RCA Managed, RCA record type, job `contractMode` = `reuse`, family pop-up shows
  both sides. Before/after snapshot (`spike_reuse_contract.py snapshot`/`diff`, now with every field of the CPQ
  quotes and opportunities): the contract changed only by activation, the marker and the record type; the CPQ orders,
  CPQ quotes and both opportunities were **unchanged**. So `Order.OpportunityId` causes no CPQ side effect.
- **Reseed and full catalog** (contracts batch a1MdN00000850R1UAI, quotes batch a1MdN000008555hUAA): every case as
  expected, same totals as the new-contract runs, variance 0. 0 separate RCA contracts. Every RCA order has all three
  links. TQ-05/06/07 are RCA amendment quotes of the CPQ contracts themselves. See
  [TEST-CASES](../TEST-CASES.md#phase-39-run-contracts-migrated-in-place-11-december-2026).
- **Cleanup finding:** deleting a contract migrated in place also deletes its activated RCA orders (Recycle Bin), so
  `cleanup.py --showcase` still resets the catalog. The assets stay, as with the separate contracts.
