# Phase 10: Validate + Transform (basic)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24): **basic, expected-outcome tests only** |
| **Code** | [app/migration/](../../migration-service/app/migration/) |
| **Decisions** | D-2, D-3, D-6, D-7, D-8, D-53, D-54 in [DECISIONS.md](../DECISIONS.md) |

## 1. What was built
These are pure functions: Bulk CSV rows (strings) go in, and errors plus RCA CSV rows come out. There is no I/O. Phase 11 feeds them from the extract and loads their output.

| Module | Purpose |
|---|---|
| `codes.py` | The spec §8 error codes |
| `values.py` | CSV value parsing (text, boolean, Decimal, date), number formatting, and `add_months_minus_day` (D-53) |
| `catalog.py` | `Catalog.from_rows(std_pb, products, psmos, pbes, rca_quotes)`. It holds: RCA products by `Legacy_CPQ_Product__c`; products by name; selling-model options per product; active PBEs keyed by (product, pricebook, currency, PSM); and existing RCA quotes (IsMigrated) |
| `validate.py` | `validate_quote(quote, lines, catalog) → QuoteCheck` (collects **all** errors; `error_code` = the first; `error_message()` lists each with its line Id) |
| `transform.py` | `transform_quote(quote, check, job_id) → (Quote row, QLI rows)` and `snapshot()` (JSON for `Mapping_Snapshot__c`) |

### Validation rules
| Rule | Code |
|---|---|
| Type ≠ Quote | `NOT_ELIGIBLE_TYPE` |
| Ordered | `ALREADY_ORDERED` |
| No lines | `NO_LINES` |
| Segment index > 1 | `MULTI_YEAR` |
| RequiredBy set or Bundle = true | `HAS_BUNDLE` |
| RCA quote already `IsMigrated__c = true` | `ALREADY_MIGRATED` |
| Product: the `Legacy_CPQ_Product__c` link, else **exactly one** product with the same name that is not a CPQ product on the quote | `PRODUCT_NOT_MAPPED` (also for an ambiguous name, D-7) |
| PBE: the default PSMO's PSM (D-2), the quote currency (D-3), the resolved pricebook then the std pricebook; products with no PSMO use the PBE without a PSM | `PBE_NOT_FOUND` |

Pricebook resolution: `SBQQ__PricebookId__c` if it is a valid `01s…` Id (D-8) → the Opportunity pricebook → the std pricebook.

### Mapping (spec §6.2 / §6.3)
- **Header:**
  - Name keeps the `Q-` rule ("Quote for <Account> - <Name>", at most 80 characters).
  - Opportunity, Pricebook, **CurrencyIsoCode**, Status, Expiration date, Contact plus Email/Phone/Fax, `Payment_Term__c`, billing and shipping.
  - `IsMigrated__c = false`, `Migration_Job__c`.
  - `Adjustment__c` only if it is ≠ 0.
- **Lines:**
  - Quantity; UnitPrice = NetPrice; `CPQ_Final_Price__c` = NetTotal ÷ Qty (2 decimals); `CPQ_Discount__c`.
  - The spec's quantity-0 fallback.
  - StartDate = Effective ?? Start.
- **Subscription lines** (TermDefined/Evergreen, or no PSM with a CPQ SubscriptionType other than One-time):
  - BillingFrequency **Annual**, PeriodBoundary **Anniversary**.
  - SubscriptionTerm = line term ?? quote term (D-54).
  - EndDate = Effective ?? End ?? **start + term months − 1 day** (D-53).
- **Never** `ProductSellingModelId` or the standard `Discount`.

## 2. Tests (`tests/test_validate_transform.py`; 6 tests, all pass)
| Test | Expected outcome | ✅ |
|---|---|---|
| Q1 | No errors. Name "Quote for MIGTEST Account - Q-00006". Line 1: P-RCA-SUB / Term Annual PBE, Qty 5, UnitPrice 90, Final 90, Discount 10, Annual / Anniversary / term 12, **EndDate 2027-11-30 (derived)**. Line 2: one-time, no billing fields. No `Adjustment__c` | ✅ |
| Q2 | `PRODUCT_NOT_MAPPED` only for the P-CPQ-UNMAPPED line | ✅ |
| Q3 | `ALREADY_ORDERED` | ✅ |
| Q4 | `MULTI_YEAR` on the segment-2 line | ✅ |
| Q5 | Passes (its qty-13 line is rejected by Salesforce in Phase 11) | ✅ |
| Already migrated | `ALREADY_MIGRATED` | ✅ |

Run: `cd migration-service; .\.venv\Scripts\python -m pytest`

## 3. Deliberately not built yet (basic version)
- a full branch-by-branch test table
- coverage targets
- edge cases (multi-currency PBEs, pricebook fallbacks, the quantity-0 fallback, Evergreen without a term)

These are recorded for later.
