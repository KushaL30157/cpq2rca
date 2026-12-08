# Phase 24 — Native feasibility spike

| | |
|---|---|
| Status | ✅ Done (2026-12-03). 24a READY, 24b READY. 24c stopped by your decision (amendments stay blocked until Phase 30) |
| Target | `cpq2rca` only, API v68.0, as the **migration integration user** (D-127) |
| Decisions | D-127 … D-131 in the [decision log](../DECISIONS.md) |
| Evidence | Request / response logs in `scripts/phase24/out/*.jsonl` (not committed); state files `out/K04|K05|K07_state.json` |

## 1. Result

| Scenario | Source (Phase 23) | Target created | Verdict |
|---|---|---|---|
| 24a Backdated initial sale | K04 MIXED, contract #00000130 | Contract `800dN00000WpBlSQAV`, order #00000144 → assets `02idN000004fWo1QAE` (subscription 5), `02idN000004fWo2QAE` (one-time 1) | **READY** |
| 24b Bundle (recurring parent, recurring + one-time children) | K05 BUNDLE-MIXED, #00000126 | Contract `800dN00000WpHSbQAN`, order #00000145 → 3 assets + 2 AssetRelationships (suite → licence, suite → device) | **READY** |
| 24a repeat for the amendment base | K07 AMEND-UP, #00000131 | Contract `800dN00000WpHcHQAV`, asset `02idN000004fUcdQAE` (qty 10) | READY |
| 24c Backdated amendment as an order | K07 amendment #139 (+5 from 2026-07-01) | Draft order `801dN000017CXZyQAO` (OrderAction `Amend`, SourceAssetId = asset). Builds and prices, **not activated** | **Open**: Phase 30 |

## 2. The working recipe (input to Phases 26–29)
1. **Contract:** create it as Draft (`AccountId`, `Name`, `StartDate`, `ContractTerm`) with an `AppUsageAssignment` of type `RevenueLifecycleManagement`. **Activate it before the order:** RCA refuses to activate an order whose contract is inactive.
2. **Order:** create it as Draft, with `ContractId`, `EffectiveDate` = the CPQ order date, the price book, and the billing and shipping address plus `BillToContactId` (all required for activation). Addresses come from the CPQ order; bill-to falls back to the CPQ quote's primary contact. Add a `RevenueLifecycleManagement` usage assignment and one `OrderAction` with Type `Add`.
3. **Lines:** for each in-scope CPQ line, the product comes from `Legacy_CPQ_Product__c` and the price book entry from the default selling model (D-2). Set `Quantity`, `UnitPrice` = the CPQ unit price, and `ServiceDate` / `EndDate` from the CPQ order line (D-119). One-time lines have no end date. Recurring lines get `BillingFrequency2`, `PeriodBoundary` and `PricingTermCount`. RCA fills `ProductSellingModelId` from the price book entry.
4. **Bundles:** add an `OrderItemRelationship` per child, using `MainOrderItemId`, `AssociatedOrderItemId`, `RootOrderItemId` and `ProductRelatedComponentId`. `ProductRelationshipTypeId`, `AssociatedOrderItemPricing` and `AssociatedQuantScaleMethod` all come from the catalog's ProductRelatedComponent.
5. **Pricing (D-128):** activation needs `CalculationStatus` = calculated, and that field is system-managed. Run **Place Sales Transaction once with `pricingPref=Force`** and a header-only Order `PATCH` graph. Every line then keeps the CPQ amount (K04, K05, K07: all equal). Wait for `CompletedWithTax`.
6. **Activate the order.** The org flow `RLM_Submit_Order_on_Activation` calls `createOrUpdateAssetFromOrder` itself, so **the migration never calls assetization** (it would run twice). Assets appear a few seconds later.
7. **Correlate:** `AssetActionSource.ReferenceEntityItemId` = our order line, then `AssetAction.AssetId`. RCA creates the `AssetContractRelationship` rows with the contract dates, and the `AssetRelationship` rows for bundles. CPQ is not touched: `SBQQ__Contracted__c` stays false and no CPQ records are created.

## 3. Findings
- **Access (D-127):** the sf CLI redacts the admin token, so the spike used the integration user. It got the new `Contract_Migration_Integration` permission set (Account read; Contract and Order CRUD; Asset create/edit; field access for Contract, Order, OrderItem and Asset; ViewSetup, ActivateOrder, ActivateContract) plus the standard sets *Assetize Order*, *PlaceOrder API*, *CreateContract API*, *InitiateAmendment / Cancellation / Renewal API*.
- **Tax (D-129):** RCA's tax engine adds tax on activation (K04: 100 on 1000). CPQ had none. Pre-tax amounts match CPQ, and billing is out of scope.
- **Amendments (D-130):** an RCA order with `OrderAction` = `Amend` and `SourceAssetId` builds and prices. The line holds the delta quantity, `StartQuantity` (`EndQuantity` is derived) and the annual unit price. RCA prorates by days: K07 +5 for 2026-07-01 … 2026-12-31 comes to **252.05**, where CPQ booked **250.00** (D-125). The org's own RCA amendment #00000119, created 2026-12-02 and effective 2026-08-01, shows RCA does accept backdated amendments (via a quote). The Connect amend API needs an output-type field that couldn't be identified without the developer guide. **Activation of a migrated amendment was not tested** (your decision); contracts with amendments stay `HAS_AMENDMENTS` until Phase 30.
- **Automation on these objects:** CPQ triggers on Contract, Order and OrderItem; RCA flows on Order (activation → assetize + submit) and Asset. Billing and fulfilment flows are out of scope (your rule).

## 4. Scripts
`scripts/phase24/`:
- `sfapi.py`: integration-user session plus call log
- `step0_inventory.py`: read-only inventory
- `spike_initial_sale.py`: stages plan, create, party, price via `price_order.py`, contract, activate, verify
- `spike_amend_order.py`: the 24c amendment order
- `spike_amend.py`: the Connect amend API attempt
- `compare_item_fields.py`, `set_line_pricing.py`: diagnostics
