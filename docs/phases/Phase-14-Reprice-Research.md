# Phase 14: RCA Reprice: research, API catalogue, tests and design, basic

| | |
|---|---|
| **Status** | ✅ Research + tests done (2026-11-26). **No project code changed.** The Python design (§6) is a proposal to be finalized with you before implementation |
| **Target org** | `cpq2rca` only (`00DdN000012SXAg`) |
| **Depends on** | Phases 1–12 (migrated quotes exist) |
| **Decisions** | D-74…D-82 in [DECISIONS.md](../DECISIONS.md) |

## 1. Problem and root cause
Every migrated quote shows, on its record page:

> *The prices aren't up to date or the validation isn't complete. Refresh.*

A user must click **Refresh** on each one.

**Evidence (2026-11-26, before any test):** `SELECT IsMigrated__c, CalculationStatus, COUNT(Id) FROM Quote GROUP BY IsMigrated__c, CalculationStatus`

| | Migrated (`IsMigrated__c = true`) | Native RCA quotes |
|---|---|---|
| `CalculationStatus` | `NotStarted` × 499; `ConfigurationFailed` × 2 (Q-00046, Q-00549) | `CompletedWithTax` × 3 |
| `ValidationResult` | `TransactionIncomplete` | null |
| `LastPricedDate` | null | — |
| QLI `NetUnitPrice`, `PricingTermCount` | null | set |

**Root cause:**
- Bulk API 2.0 (Stages A–D) only **saves rows**.
- It never runs the RCA **transaction processor**: configuration, then the pricing procedure, then tax.
- So the quote is stored as "not priced / not validated", and the UI asks for a Refresh.
- The 2 `ConfigurationFailed` quotes are ones where a Refresh was clicked and the configuration validation failed (§5, T14-6).

**Relevant org settings** (retrieved read-only):

| Setting | Value | Meaning for reprice |
|---|---|---|
| `RevenueManagement.enableTransactionProcessor` | true | Quotes are priced and validated by the transaction processor |
| `RevenueManagement.enableDeltaPricing` | true | The UI Refresh can reprice only the changed lines |
| `RevenueManagement.hidePriceRefreshNtfcn` | false | The banner is shown (see R9) |
| `IndustriesPricing.enableSalesforcePricing` / `enablePricingWaterfallPersistence` | true / true | Salesforce Pricing runs the procedures; the waterfall is stored |
| `IncludeEstTaxInQuoteCPQ.enableQuoteEstimatedTaxCPQ` | true | Tax runs after pricing, hence `CompletedWithTax` |
| `LargeQuotesandOrdersForRlm.enableLargeQuotesandOrdersForRlm` | true | Large quotes are priced asynchronously |
| Context definition | `RLM_SalesTransactionContext` (custom) | The context the pricing procedure reads |
| Active `DefaultPricing` procedure | **`RLM_DefaultPricingProcedure`** v1 (the `_Claude` copy and `RLM_Revenue_Management_Recalc_Procedure` are **inactive**) | The procedure a reprice runs |

## 2. What "Refresh" / reprice does (standard Salesforce)
```mermaid
flowchart LR
  A["Place Sales Transaction<br/>(or UI Refresh)"] --> B["1 Hydrate context<br/>RLM_SalesTransactionContext<br/>from Quote + QLI"]
  B --> C{"2 Configuration?<br/>configurationMethod"}
  C -->|"System / Force"| C1["Configurator: catalog validation,<br/>config rules, constraint models"]
  C -->|Skip| D
  C1 -->|fails| X["CalculationStatus =<br/>ConfigurationFailed"]
  C1 --> D{"3 Pricing?<br/>pricingPref"}
  D -->|Force / System| D1["Default pricing procedure<br/>RLM_DefaultPricingProcedure"]
  D -->|Skip| E
  D1 --> E["4 Tax (estimated tax on)"]
  E --> F["5 Save back to QLI + Quote<br/>NetUnitPrice, TotalPrice, Subtotal, Tax,<br/>LastPricedDate, CalculationStatus"]
```
**Answer to "does it call the pricing procedure?" Yes.** A reprice does five things, in order:
1. **Hydrate** the sales-transaction context from the Quote and QLIs, through the context mappings.
2. **Configuration**, if enabled: the product configurator checks the products against the catalog / product discovery and runs config rules and constraints. A failure gives `ConfigurationFailed`.
3. **Pricing:** it runs the org's **default pricing procedure**, an Expression Set with `UsageType = DefaultPricing`: list price from the PBE, adjustments and tiers, manual or sales price, rollups, and the waterfall.
4. **Tax** (estimated tax is enabled here).
5. **Save** the results to the QLIs (`NetUnitPrice`, `TotalPrice`, `PricingTermCount`, …) and the Quote (`Subtotal`, `TotalTaxAmount`, `LastPricedDate`, `CalculationStatus`), and clear `ValidationResult`. The banner disappears.

**`CalculationStatus` values:**
- seen: `NotStarted`, `Saving`, `ConfigurationFailed`, `CompletedWithTax`
- full list: `NotStarted, TaxCalculationWaiting, TaxCalculationInProcess, TaxCalculationFailed, TaxCalculationSuccess, PriceCalculationQueued, PriceCalculationInProgress, PriceCalculationFailed, CompletedWithoutPricing, Saving, SaveFailedOrIncomplete, CompletedWithPricing` (+ `ConfigurationFailed`, `CompletedWithTax`)

**Sync vs async** (your input; confirmed for small quotes):
- Small transactions run **synchronously** and return `salesTransactionId` directly. All our 2-line quotes did.
- Large ones (hundreds of lines, up to 1000) or complex bundles are offloaded to a background job, and are then followed with `CalculationStatus`.

## 3. Catalogue of every reprice option
| # | Option | Endpoint / mechanism | Persists? | Verdict |
|---|---|---|---|---|
| **R1** | **Place Sales Transaction** | `POST /services/data/v68.0/connect/rev/sales-transaction/actions/place` | ✅ config + pricing + tax + save | **Use this.** ✅ Confirmed in the org (T14-2…T14-9) |
| R2 | Apex `RevSalesTrxn.PlaceSalesTransactionExecutor` (+ `PricingPreferenceEnum`) | Same engine from Apex (Batch / Queueable) | ✅ | Alternative if the reprice runs in Salesforce. From the docs only |
| R3 | Invocable actions | `GET /actions/standard` in this org has **no** place-sales-transaction action. Related ones exist: `runSalesforcePricing` (inputs `contextInstanceId`, `pricingProcedureName`, …; output `executionId`), `runSalesforceHeadlessPricing`, `runConfigRules` (`transactionId`) | `runSalesforcePricing` prices a context instance; it is not a full quote save | Building blocks for Flow only; not a reprice by themselves. ✅ Listed from the org |
| R4 | **Place Quote** (legacy) | `POST /commerce/quotes/actions/place` (`pricingPref`, `configurationInput` = `RunAndAllowErrors`/`RunAndBlockErrors`/`Skip`, `graph`); Apex `PlaceQuote.PlaceQuoteExecutor` | ✅ | **Deprecated since v63**; do not use. From the docs |
| R5 | Salesforce Pricing API (headless) | `POST /connect/core-pricing/pricing` (pricing procedure Id or name + `jsonDataString` keyed by context mapping) | ❌ returns prices only | Preview / compare only. From the docs |
| R6 | Price context | `POST /connect/core-pricing/price-contexts/{contextId}` | ❌ | Low-level; not a quote reprice. From the docs |
| R7 | Price waterfall API | read the waterfall (persistence is on) | read only | Audit after a reprice |
| R8 | UI **Refresh** / Reprice All | internal calls of the line editor | ✅ | Manual only; not a public API |
| R9 | `hidePriceRefreshNtfcn = true` | Revenue Settings | ❌ nothing is priced | **Rejected:** it only hides the banner org-wide, and the quotes stay unpriced (`NetUnitPrice` null) |

### 3.1 R1 request and response (as tested)
```json
POST /services/data/v68.0/connect/rev/sales-transaction/actions/place
{
  "pricingPref": "Force",
  "catalogRatesPref": "Skip",
  "configurationPref": {
    "configurationMethod": "Skip",
    "configurationOptions": { "validateProductCatalog": false, "validateAmendRenewCancel": false,
                              "executeConfigurationRules": false, "addDefaultConfiguration": false }
  },
  "graph": { "graphId": "reprice", "records": [
    { "referenceId": "refQuote", "record": { "attributes": { "type": "Quote", "method": "PATCH", "id": "<QuoteId>" } } }
  ] }
}
```
```json
200 OK
{ "contextDetails": { "contextId": "", "isBuiltInTransaction": false },
  "errorResponse": [], "isSuccess": true, "salesTransactionId": "<QuoteId>" }
```
- A **header-only graph** (the Quote with `method: PATCH`, no lines) reprices the whole quote.
- **`pricingPref`:** `Force` reprices every line. `Skip` runs no pricing (T14-5). `System` lets the engine decide (delta pricing).
- **`configurationMethod`:**
  - `Skip`, `System` and `Force` are accepted
  - `RunAndBlockErrors` (the old Place Quote value) → `POST_BODY_PARSE_ERROR: Invalid value for Configuration Preference`
- **A failure is still HTTP 200**, with `isSuccess: false` and `errorResponse[]` (T14-6). Always check `isSuccess`, not just the HTTP status.
- **Limits:** ≤ 1000 QLIs per quote; one quote per call; no bulk variant.
- **Permissions:** the integration user's current set is enough (`RevLifecycleManagementQuotePricesTaxes`, D-32); T14-7.

## 4. Prices after a reprice: your approach, and the test result
**Your approach:**
- keep the RCA list price
- give the pricing procedure the CPQ final price (`CPQ_Final_Price__c`, which already exists and is loaded as `NetTotal ÷ Qty`)
- let the procedure compute the net unit price from it

**My assessment:** it is a sound, explicit design. The list price stays catalog-true, the CPQ deal price is kept, the difference is visible in the waterfall, and native quotes are untouched (the field is null on them).

It needs:
- `CPQ_Final_Price__c` added as an attribute in `RLM_SalesTransactionContext` and mapped from QLI
- a conditional step in a **new version** of `RLM_DefaultPricingProcedure`: when the value is set, `NetUnitPrice = CPQ_Final_Price__c`, ideally as an adjustment of `ListPrice − CPQ_Final_Price__c`, so it shows in the waterfall

**What the test showed (T14-3) changes its priority:**
- On Q-00046 (CPQ discount 10 %), a **Force** reprice **kept** the migrated price:
  - list 100, `UnitPrice` 90 → `NetUnitPrice` 90
  - totals 950 = CPQ (450 + 500)
- The default procedure treats the loaded `UnitPrice` (CPQ `NetPrice`, D-6/D-33) as the **sales price**.
- So **today's load already keeps the CPQ prices through a reprice**, and your procedure change is **optional hardening**, not a must.

It becomes necessary only if:
- (a) `UnitPrice` is loaded as the list price instead
- (b) a later procedure or version resets the sales price
- (c) we want the waterfall to show an explicit "CPQ legacy price" step

T14-10 (the prototype) was therefore **not run**. It also changes org configuration and needs your separate OK.

**Other risks:**
- **Term proration (T14-4):** a 12-month Annual line got `PricingTermCount = 1` (one-time: 0), so `TotalPrice = NetUnitPrice × Qty`, which matches CPQ. Any other term needs a re-check (for example 24 months → `PricingTermCount = 2`, which would double the CPQ whole-term price). Today's eligibility rules (no MDQ/multi-year) keep us on 12-month terms.
- **Rounding:** `NetTotal ÷ Qty` can be non-terminating, which matters only for your approach. Optionally add `CPQ_Net_Total__c` for an exact check.
- **Tax:** it is now computed (mock tax 10 % in this org), so `TotalTaxAmount` changes from 0. This is expected.

## 5. Tests (2026-11-26, cpq2rca, MIGTEST data only)
**Tools:** `sf api request rest` (admin `cpq2rca`, integration user `cpq2rca-migint`); a throwaway parallel script in the scratchpad that reused the service's JWT client. Request bodies were written as UTF-8 without a BOM. The baseline/after snapshots are SOQL on the Quote header and QLI price fields.

| # | Test | Quote / user | Result |
|---|---|---|---|
| T14-1 | Discovery | — | Context `RLM_SalesTransactionContext`; active default procedure `RLM_DefaultPricingProcedure`; invocables listed in R3 (no place-sales-transaction action) ✅ |
| T14-2 | Force, config Skip, header-only graph | Q-00051 (`0Q0dN000003LtTbSAK`) / admin | `isSuccess: true`, **synchronous**, ~9 s including ~4–5 s of sf CLI overhead. `NotStarted` → **`CompletedWithTax`**; `ValidationResult` cleared; `LastPricedDate` set; `NetUnitPrice` 500/100; tax 60 ✅ |
| T14-3 | Price drift | Q-00046 (`0Q0dN000003LngjSAC`, 10 % CPQ discount) | **No drift:** list 100 / unit 90 / net 90 / total 450 + 500 = **950 = CPQ** ✅ |
| T14-4 | Term check | Q-00051 / Q-00046 sub lines | 12-month Annual → `PricingTermCount = 1`; one-time → 0; totals = net × qty ✅ |
| T14-5 | `pricingPref = Skip` | Q-00052 (`0Q0dN000003LtTcSAK`) | `CompletedWithTax`, `ValidationResult` cleared, tax 70, but **`LastPricedDate` and `NetUnitPrice` stay null**. Not a real fix; use `Force` ⚠ |
| T14-6 | Config on (`configurationMethod = System`, all options true) | Q-00046 | **Reproduced `ConfigurationFailed`:** `UNKNOWN_EXCEPTION` "Something went wrong while validating the configured bundle. : We couldn't retrieve the product and price information. Ensure that the Product Discovery is set up correctly, or refresh the Decision Tables and try again." With config **Skip** + Force, the same quote → `CompletedWithTax` ✅ |
| T14-7 | Integration user | Q-00053 (`0Q0dN000003LtTdSAK`) / `cpq2rca-migint` | `isSuccess: true`, `CompletedWithTax`, LastModifiedBy = Migration Integration. **No new permission needed** ✅ |
| T14-8 | Idempotency (run twice) | Q-00051 | Still 2 lines, same prices, a new `LastPricedDate` ✅ |
| T14-9 | 7 in parallel | Q-00054…Q-00060 / integration user (JWT, httpx) | **6/7 `CompletedWithTax` within ~3 s. Q-00059 stuck in `CalculationStatus = Saving`**, no prices, and its HTTP call hung until the 120 s client timeout. All 7 quotes share **one Opportunity/Account**, so save-time lock contention is likely. **Recovery:** one sequential re-run → `CompletedWithTax` in 6.7 s ⚠ |
| T14-10 | Prototype of your procedure approach | — | **Not run:** optional after T14-3, and it changes org configuration |

**Left in the org:** 11 MIGTEST quotes are now priced (Q-00046, Q-00051…Q-00060: `CompletedWithTax`; Q-00052 without line prices from T14-5). They are not reset. Ask if you want them deleted and re-migrated to get unpriced test data back.

**Not yet confirmed visually:** that the banner is gone in the UI on a repriced quote. Please open Q-00051 to check.

## 6. Python design proposal (for discussion, not built)
> **Note:** what was built differs. Phase 15 built this proposal. Phase 16 then removed the Opportunity grouping and the status check / re-run (D-89, D-90): success comes from the API response, and only async responses are polled (via `AsyncOperationTracker`). See [Phase 16](Phase-16-Reprice-Status-E2E.md).
**Shape:** a **Stage E "Reprice"** after Stage D, in [load.py](../../migration-service/app/migration/load.py) or [workers/tasks.py](../../migration-service/app/workers/tasks.py). The same code is also callable on its own for already-migrated quotes (~490 still unpriced).

```text
app/sf/rca.py            place_sales_transaction(sf, quote_id, pricing_pref, config_method) -> PlaceResult(ok, errors, ms)
app/migration/reprice.py reprice(sf, quote_ids) -> {quote_id: RepriceOutcome}
                           1. group quotes by OpportunityId; reprice serially within a group, groups in parallel (T14-9 contention)
                           2. ThreadPoolExecutor(REPRICE_CONCURRENCY, default 3); per-call timeout REPRICE_TIMEOUT_S (60 s)
                           3. ok = HTTP 2xx AND isSuccess (failures come back as 200 + errorResponse)
                           4. verify: one REST/Bulk SOQL on CalculationStatus/LastPricedDate for all ids
                           5. anything not Completed* (e.g. Saving after a timeout) -> one sequential re-run, then give up
```
- **Defaults** from the tests: `pricingPref = Force`, `configurationMethod = Skip` (until T14-6's Product Discovery / Decision Table issue is fixed), `catalogRatesPref = Skip`.
- **A reprice failure does not fail the migration.** The quote is complete and correct; a user can still click Refresh. The job stays `Succeeded`, with a reprice warning.
- **Tracking (new fields):** `Migration_Job__c.Reprice_Status__c` (Not Run / Succeeded / Failed / Skipped), `Reprice_Error__c`, `Repriced_At__c`.
  - Optional drift check: compare the CPQ net total with the RCA `Subtotal` after the reprice.
- **Config** ([config.py](../../migration-service/app/core/config.py)): `REPRICE_ENABLED`, `REPRICE_PRICING_PREF`, `REPRICE_CONFIG_METHOD`, `REPRICE_CONCURRENCY`, `REPRICE_TIMEOUT_S`.
- **Backfill entry point** for existing quotes: `POST /v1/reprices` (same auth and idempotency as `/v1/migrations`), or a script. Later, a "Reprice" button in the console.
- **Reuse:**
  - `SalesforceClient.request` (bearer + 401 refresh) in [auth.py](../../migration-service/app/sf/auth.py)
  - `rest.query` / `rest.patch_records` in [rest.py](../../migration-service/app/sf/rest.py)
  - `status.update_jobs` for the callbacks
- **Throughput estimate:** ~3–7 s per quote. At 3 in parallel, 500 quotes ≈ 8–20 min. That is longer than the migration itself (200 s), so a **separate run** after the batch (or async after Stage D) is better than blocking the chunk.
- **Alternative:** Batch Apex calling R2 (`RevSalesTrxn`) from a `Migration_Batch__c` trigger or a button. It needs no callouts, but splits the logic across two runtimes. Not recommended unless the API limits bite.

## 7. Open decisions (to finalize before implementation)
1. **Stage E inline vs. a separate reprice run** (recommended: separate / async, because it takes longer than the migration).
2. **Price preservation:** keep today's mechanism (proven by T14-3), or also build your `CPQ_Final_Price__c` pricing-procedure step (T14-10) as hardening.
3. **Configuration validation:** stay on `Skip`, or fix Product Discovery / refresh the Decision Tables for the migrated products and switch to `System`.
4. **Concurrency model:** by-Opportunity grouping + 3 workers (proposed), and the timeout / re-run policy.
5. **Backfill** of the ~490 already-migrated unpriced quotes: when, and through which entry point.
