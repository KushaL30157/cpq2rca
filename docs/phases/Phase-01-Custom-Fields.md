# Phase 1: Custom Fields on Standard Objects

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24) |
| **Target org** | `cpq2rca` (`00DdN000012SXAg`) |
| **Depends on** | Phase 0 gates |
| **Deploy** | dry run `0AfdN00000KOlFBSA1` → deploy `0AfdN00000KOlGnSAL` (9 components, Succeeded) |
| **Decisions** | D-5, D-6, D-14, D-15 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
Add the fields that make the migration idempotent and traceable:
- the upsert keys `Legacy_Quote__c` and `Legacy_Quote_Line__c`
- the load-state flag `IsMigrated__c`
- the CPQ financial fields
- the product cross-reference used for mapping

## 2. Scope
- **In:** 8 custom fields on `Quote`, `QuoteLineItem` and `Product2`, and the `Migration_Admin` permission set.
- **Out:**
  - `Quote.Migration_Job__c`, which moves to Phase 2 because it needs the `Migration_Job__c` object.
  - Changes to existing page layouts (D-14).
  - The spec permission sets (Phase 3).

## 3. Components

| Object | API name | Type | Flags | Purpose (spec ref) |
|---|---|---|---|---|
| Quote | `Legacy_Quote__c` | Text(18) | **External ID, Unique**, case-insensitive | CPQ quote Id; Bulk upsert key and back-link (§3 rule 2, §6.2) |
| Quote | `IsMigrated__c` | Checkbox | default `false` | `false` after Stage A, `true` after Stage D (§3 rule 4) |
| Quote | `Payment_Term__c` | Text(255) | | From `SBQQ__PaymentTerms__c` (D-5) |
| Quote | `Adjustment__c` | Currency(16,2) | | Σ line adjustment, set only if ≠ 0 (§6.3) |
| QuoteLineItem | `Legacy_Quote_Line__c` | Text(18) | **External ID, Unique**, case-insensitive | CPQ line Id; Bulk upsert key (§6.3) |
| QuoteLineItem | `CPQ_Final_Price__c` | Currency(16,2) | | `NetTotal ÷ Quantity` (§6.3) |
| QuoteLineItem | `CPQ_Discount__c` | Percent(16,2) | | `SBQQ__Discount__c`; the standard `Discount` is not used (D-6) |
| Product2 | `Legacy_CPQ_Product__c` | Lookup(Product2) | SetNull; child relationship `Migrated_RCA_Products` | Set on the RCA product, pointing to the CPQ product (§6.1 rule 1) |

**Permission set `Migration_Admin`** ([source](../../force-app/main/default/permissionsets/Migration_Admin.permissionset-meta.xml)) gives read/edit FLS on all 8 fields. It is assigned to `dipti.kalaria@tattvavid.comcpq2rca` (D-15). Phase 2 extends it.

**Source files**
- [force-app/main/default/objects/Quote/fields/](../../force-app/main/default/objects/Quote/fields/)
- [force-app/main/default/objects/QuoteLineItem/fields/](../../force-app/main/default/objects/QuoteLineItem/fields/)
- [force-app/main/default/objects/Product2/fields/](../../force-app/main/default/objects/Product2/fields/)

## 4. Deploy steps
```powershell
sf project deploy start --source-dir force-app --target-org cpq2rca --dry-run --wait 15
sf project deploy start --source-dir force-app --target-org cpq2rca --wait 15
sf org assign permset --name Migration_Admin --target-org cpq2rca
```

## 5. Test cases

| ID | Test | How | Expected | Actual | ✅ |
|---|---|---|---|---|---|
| T1-1 | Deploy validates | `--dry-run` | Succeeded | `0AfdN00000KOlFBSA1` Succeeded | ✅ |
| T1-2 | Deploy | real deploy | 9/9 components | `0AfdN00000KOlGnSAL` 9 deployed | ✅ |
| T1-3 | Field properties | `sf sobject describe -s Quote / QuoteLineItem / Product2` | Keys: `externalId=true`, `unique=true`; types as in §3 | `Legacy_Quote__c` string(18) ext=True uniq=True; `Legacy_Quote_Line__c` string(18) ext=True uniq=True; currency/percent (16,2); lookup → Product2; all createable/updateable | ✅ |
| T1-4 | Upsert key is unique (case-insensitive) | [phase1_verify.apex](../../scripts/apex/phase1_verify.apex) inserts the same key twice, the second time in a different case | `DUPLICATE_VALUE` | `duplicate value found: Legacy_Quote__c duplicates value on record with id …` | ✅ |
| T1-5 | `IsMigrated__c` default | same script | `false` on insert | `false` | ✅ |
| T1-6 | Quote fields writable | same script | values persist | `Payment_Term__c = 'Due on receipt'`, `Adjustment__c = -125.50`, `IsMigrated__c = true` | ✅ |
| T1-7 | Product2 self-lookup | same script | RCA product points to the CPQ product | 1 match | ✅ |
| T1-8 | Bulk API works with the keys | Phase 0 spike S1–S8 | upsert, relationship column, no duplicates | All passed ([Phase 0](Phase-00-Org-Readiness.md#results)) | ✅ |

The verification script runs inside a savepoint and rolls back, so it leaves no data. Re-run it any time:
```powershell
sf apex run --file scripts/apex/phase1_verify.apex --target-org cpq2rca
```
The debug log ends with `PHASE 1 VERIFY: ALL PASS`.

## 6. Rollback
The fields hold no data until a migration runs.
1. Remove the field references from `Migration_Admin` (or delete the permission set).
2. Delete the fields, for example:
   ```powershell
   sf project delete source --metadata "CustomField:Quote.Legacy_Quote__c" --metadata "CustomField:Quote.IsMigrated__c" --metadata "CustomField:Quote.Payment_Term__c" --metadata "CustomField:Quote.Adjustment__c" --metadata "CustomField:QuoteLineItem.Legacy_Quote_Line__c" --metadata "CustomField:QuoteLineItem.CPQ_Final_Price__c" --metadata "CustomField:QuoteLineItem.CPQ_Discount__c" --metadata "CustomField:Product2.Legacy_CPQ_Product__c" --target-org cpq2rca
   ```

Deleted fields stay in **Setup → Deleted Fields** for 15 days. Erase them there before reusing the same API names. Phase 2 must be rolled back first, because `Quote.Migration_Job__c` and the permission set depend on this phase.

## 7. Sign-off
- [x] All test cases pass
- [x] No existing layouts or automation changed
- [x] No test data left in the org
