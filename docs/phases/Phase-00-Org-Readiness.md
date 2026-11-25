# Phase 0: Org Readiness, Gates and Spikes

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24) |
| **Target org** | `cpq2rca`, `00DdN000012SXAg`, `https://cpq2rca-dev-ed.develop.my.salesforce.com` |
| **Depends on** | — (the Bulk spike ran right after Phase 1, because it needs the external-id fields) |
| **Decisions** | D-1…D-4, D-7…D-9, D-11, D-12, D-16, D-17, D-20, D-22 in [DECISIONS.md](../DECISIONS.md) |

## 1. Goal
Prove every risky assumption in the spec against the real org **before** any code is written. That covers licensing, catalog shape, the automation that fires on Quote/QLI, and how Bulk API 2.0 behaves with our upsert keys.

## 2. Scope
- **In:** read-only org analysis; temporary spike records that were deleted afterwards.
- **Out:** permanent data, the integration user (Phase 3), and any change to existing org automation.

## 3. Gates

| # | Gate | How it was checked | Result |
|---|---|---|---|
| G1 | CPQ and RCA are both installed | `sf package installed list`; EntityDefinition query | ✅ CPQ `SBQQ` 262.0; `Quote` (label "RCA Quote"), `QuoteLineItem`, `ProductSellingModel(Option)` present |
| G2 | Every CPQ source field in §6/§7 exists | `sf sobject describe` on `SBQQ__Quote__c`, `SBQQ__QuoteLine__c`, `Product2` | ✅ all present. `SBQQ__PricebookId__c` is Text (D-8) |
| G3 | Every RCA target field in §6.2/§6.3 exists and is createable | describe on `Quote`, `QuoteLineItem` | ✅, except `QLI.ProductSellingModelId`, which is read-only and derived from the PBE (D-2) |
| G4 | CPQ status values exist in RCA `Quote.Status` | Compare picklist values | ✅ all 7 (Draft, In Review, Approved, Denied, Presented, Accepted, Rejected) |
| G5 | CPQ license for non-admin users | `SELECT ... FROM PackageLicense` | ✅ SBQQ is a site license (`AllowedLicenses = -1`), so no per-user license is needed (D-16) |
| G6 | Integration user license | `UserLicense` query: Salesforce 18 free, Salesforce Integration 1 free | ✅ Full Salesforce license chosen (D-11); the user is created in Phase 3 |
| G7 | `Quote.Name` length for the 80-char rule | describe | ✅ 255, so the 80-char limit is only the spec's business rule (D-17) |
| G8 | Selling model and PBE shape | PSMO / PBE aggregate queries | ✅ 248 products have PSMOs, each with exactly 1 `IsDefault`; 34 PBEs have no PSM (D-2) |
| G9 | Multi-currency | `CurrencyType` | ⚠ On (7 currencies), so currency is mapped (D-3) |
| G10 | Name collisions for the §6.1 name fallback | `GROUP BY Name HAVING COUNT > 1` | ⚠ Duplicates exist, so an ambiguous match fails the quote (D-7) |
| G11 | No name clashes with the new metadata | `EntityDefinition LIKE 'Migration%'`, Named Credential / Permission Set lists | ✅ none |

### Automation that fires on migrated records
| Automation | Effect | Decision |
|---|---|---|
| Flow `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` (Quote, after create) | Replaces Billing/Shipping and `BillToContactId` with the Opportunity Account's values | Accepted (D-4) |
| Flow `Quote_Before_Save_Set_Description` (Quote, before create) | `Description = 'Claude-Description Added'` | Ignored (D-22) |
| Trigger `RLM_QuoteLineItemRampTrigger` | `Discount = 0` and `UnitPriceUplift = 0` on ungrouped lines | Never map `Discount` (D-6) |
| Trigger `RLM_QuoteItemTrigger` | Acts only when `QuoteActionId` is set | No impact |

## 4. Bulk API 2.0 spike

**Purpose:** prove that the load design in spec §7, step 4, works on this org through the real Bulk API 2.0 path (`sf data upsert bulk` creates `V2Ingest` jobs).

**Inputs** are in [scripts/spike/phase0/](../../scripts/spike/phase0/): `quote.csv`, `lines.csv`, `lines_update.csv` and `lines_changed_pbe.csv`, all with LF line endings.

**Catalog used**
| Role | Product | Default PSM | PBE (USD, Standard Price Book) |
|---|---|---|---|
| Subscription | QuantumBit Subscription `01tdN000009ZwDUQA0` (4 PSMOs) | Term Annual `0jPdN000000CIVqUAO` | `01udN000001FopTQAS` |
| One-time | PowerSwerve R750 Rack Server `01tdN000009ZwCBQA0` | One-Time `0jPdN000000CIVsUAO` | `01udN000001FonwQAC` |
| Opportunity | `006dN00000FvoaYQAR` (Standard Price Book, USD) | | |

### Results
| Step | Command (all with `--target-org cpq2rca`) | Bulk job | Expected | Actual | ✅ |
|---|---|---|---|---|---|
| S1 | `sf data upsert bulk -s Quote -f quote.csv -i Legacy_Quote__c --line-ending LF -w 10` | `750dN00000He24XQAR` | 1 inserted | 1 processed, 0 failed | ✅ |
| S2 | `sf data upsert bulk -s QuoteLineItem -f lines.csv -i Legacy_Quote_Line__c --line-ending LF -w 10`. Uses the relationship column `Quote.Legacy_Quote__c` | `750dN00000He269QAB` | 2 inserted, linked to the quote | 2 processed, 0 failed | ✅ |
| S3 | SOQL on the Quote and its QLIs | — | PSM derived from the PBE; subscription fields stored | Sub line: PSM = Term Annual, Qty 5, UnitPrice 324, `CPQ_Discount__c` 10, `Discount` **0**, Annual / Anniversary / Term 12. One-time line: PSM = One-Time. Quote `BillingCity` = San Francisco (set by the flow), Description set by the flow | ✅ |
| S4 | Re-run S2 with the **same** file (update path, create-only columns included) | `750dN00000He29NQAR` | Unknown: this was the D-12 question | 2 processed, 0 failed, `sf__Created=false` | ✅ |
| S4b | Upsert one line with a **different** `PricebookEntryId` | `750dN00000He2EDQAZ` | Fails | 1 failed: `INVALID_FIELD_FOR_INSERT_UPDATE: Unable to create/update fields: PricebookEntryId` (see [evidence](../../scripts/spike/phase0/evidence_S4b_failed-records.csv)) | ✅ |
| S5 | Upsert `lines_update.csv`: no create-only columns, `#N/A` used to null a value | `750dN00000He24YQAR` | 2 updated | 2 processed, 0 failed; Qty 6 / 2; `CPQ_Discount__c` set to null | ✅ |
| S6 | Re-run S1 (Quote update path) | `750dN00000He0QwQAJ` | 1 updated, no duplicate | 1 processed, 0 failed; still 1 Quote | ✅ |
| S7 | `sf data delete bulk -s Quote -f quote_ids.csv` (soft delete) | `750dN00000Hdx1eQAB` | Quote and its lines removed | 0 Quotes and 0 QLIs left; Quote in the Recycle Bin (`IsDeleted = true`) | ✅ |
| S8 | Re-run S1 after S7, then delete again | `750dN00000He2KfQAJ` / `750dN00000He2MHQAZ` | Unknown: does the Recycle Bin block the unique key? | New Quote created (`sf__Created=true`), then deleted | ✅ |

### What the spike established
1. **D-12:** Stage B can always send the full line CSV. A retry with unchanged values is a clean update. A changed product or PBE fails only that line, and compensation then removes the quote.
2. **D-2:** PSM selection works through the PBE. The worker must **not** send `ProductSellingModelId`.
3. **Compensation (Stage C):** a Bulk soft delete of the Quote cascades to its lines.
4. **D-20:** a deleted quote does not block re-migration. Never undelete an old copy from the Recycle Bin.
5. The relationship-by-external-id column `Quote.Legacy_Quote__c` works for linking lines to their quote.

### Cleanup proof
```
SELECT COUNT() FROM Quote         WHERE Legacy_Quote__c      LIKE 'SPIKE%'  -> 0
SELECT COUNT() FROM QuoteLineItem WHERE Legacy_Quote_Line__c LIKE 'SPIKE%'  -> 0
SELECT COUNT() FROM Quote                                                   -> 4 (baseline)
SELECT COUNT() FROM QuoteLineItem                                           -> 7 (baseline)
```

## 5. How to re-run the spike
1. Run S1, S2, S4, S5 and S6 from `scripts/spike/phase0/` with the commands above. Update the PBE Ids in the CSVs first if the catalog has changed.
2. Get the Quote Id: `sf data query -q "SELECT Id FROM Quote WHERE Legacy_Quote__c = 'SPIKEQ000000000001'" --target-org cpq2rca`.
3. Write an `Id` CSV and run S7.
4. Confirm the cleanup queries return 0.

## 6. Rollback
None needed: the spike leaves no records behind (proof above).

## 7. Sign-off
- [x] All gates closed or turned into decisions
- [x] Spike results recorded with Bulk job ids
- [x] Org back to its baseline record counts
