# Phase 36: Review Mapping, and custom field mappings

Decisions: D-151 … D-155 in [DECISIONS.md](../DECISIONS.md). Test cases: [TEST-CASES.md](../TEST-CASES.md).

## 1. What it adds

- **Review Mapping.** A button in the Migration Console shows which CPQ field goes to which RCA field, per
  migration (Quote Migration first, then Contract Migration) and per RCA object. The rows come from the migration
  service, so the screen always matches the code.
- **Custom mappings.** A console user can add a mapping for an RCA field the migration doesn't write yet: copy a CPQ
  field, or write a fixed value. The migration service checks it, stores it, and applies it in the next migrations.

The built-in mapping is unchanged. Custom mappings are added after the built-in plan is made, and they can only
write fields the built-in mapping doesn't write.

## 2. Review Mapping screen

Migration Console → **Review Mapping**.

- **Tabs:** one tab per migration, then one per RCA object. Quote and Quote Line come first.
- **Columns:** CPQ Source Field, RCA Target Field, Mapping Description, Kind, Path, Origin (built-in or custom),
  Requested By, Requested At.
- **Built-in rows** are read-only. They are described in `migration-service/app/mappings/catalog.py`. The test
  `test_mapping_catalog.py` fails if the code writes a field the catalog doesn't list, or the other way round.
- **Custom rows** have **Deactivate** and **Delete** actions. **Show deactivated** lists the deactivated ones too.
- **Add Mapping** appears on the tabs of the five objects that accept custom mappings (section 3).
- **Reload** re-reads the custom mappings from Salesforce into the service.

## 3. Custom mapping rules (D-152)

| Migration | CPQ object | RCA object |
|---|---|---|
| Quote | `SBQQ__Quote__c` | `Quote` |
| Quote | `SBQQ__QuoteLine__c` | `QuoteLineItem` |
| Contract | `Contract` | `Contract` |
| Contract | `Order` | `Order` |
| Contract | `OrderItem` | `OrderItem` |

Two kinds:

- **Field Copy:** the value of a CPQ field on the same record.
- **Constant:** the same fixed value on every record.

The service refuses an RCA field when:

- the integration user can't see it, or can't both create and update it;
- the built-in mapping already writes it;
- it is reserved: system and audit fields, pricing, ramp, renewal and order lifecycle fields, and the prefixes
  `SBQQ__`, `blng__`, `Legacy_`, `Migrat`, `CPQ_`, `RLM_` (full list in `app/mappings/rules.py`);
- its type isn't supported (lookups and Ids included), or it is a formula, roll-up, auto-number, unique, external
  Id or encrypted field;
- another active custom mapping already writes it.

A CPQ source field must be a direct field (no relationship path) that the integration user can read. The types
must fit without loss: text into text at least as long, picklist into a picklist that has its values (or into text
long enough), numbers into numbers with enough precision, dates into dates, checkboxes into checkboxes. A constant
is checked against the RCA field type and stored in its canonical form.

The editor's **Validate** button lists every rule that fails. **Save** runs the same checks again.

## 4. Where the mappings are stored (D-153)

Object `Migration_Field_Mapping__c` (`MFM-0001`, …):

| Field | Holds |
|---|---|
| `Migration__c`, `Pair__c` | Quote or Contract, and one of the five pairs |
| `Mapping_Type__c` | Field Copy or Constant |
| `Source_Object__c`, `Source_Field__c` | CPQ object and field (Field Copy) |
| `Target_Object__c`, `Target_Field__c` | RCA object and field |
| `Constant_Value__c` | The value (Constant) |
| `Description__c` | The user's note |
| `Active__c`, `Unique_Key__c` | Active; `<Object>.<Field>` while active, blank once deactivated (one active mapping per RCA field) |
| `Requested_By__c`, `Requested_At__c` | Who added it, and when (set by Apex from the logged-in user) |
| `Deactivated_By__c`, `Deactivated_At__c` | Who deactivated it, and when |
| `Validation_Snapshot__c` | The field descriptions the check used |

- Only the integration user writes the object. Console users and admins can read it.
- The service keeps a copy in memory. It loads every record at startup and updates the copy after each successful
  write. A migration run never queries the object.
- `POST /v1/mappings/reload` (the **Reload** button) re-reads it, for example after a data fix.

## 5. How they are applied (D-154)

The service checks the active mappings once per batch, against the field descriptions the batch loads anyway.

| Migration | Record | Value from |
|---|---|---|
| Quote | `Quote` | the CPQ quote |
| Quote | every `QuoteLineItem`, ramp and bundle segments included | the CPQ line it comes from |
| Amendment quote | `Quote` and every line, Cancel lines included | the CPQ quote and line |
| Contract | `Contract` | the CPQ contract |
| Contract | initial `Order` and its `OrderItem`s, MDQ ramp copies included | the CPQ original order and its lines |
| Contract | each amendment `Order` and its changed `OrderItem`s | that CPQ amendment order and its lines |

- A bundle "no change" parent line on an amendment order has no CPQ line of its own and gets no custom value.
- Values are written when the record is created. A contract or order that already exists from an earlier attempt
  keeps what it has.
- The job's `Mapping_Snapshot__c` lists the mappings used (`customMappings`).
- With no active mappings, or with the switch off, the migration is exactly the built-in one.

## 6. Custom mappings never fail a job

Your decision (2026-12-09): if the built-in fields come out as expected, the job succeeds.

- **Not read back.** Custom-mapped fields are written but never compared afterwards. If an org automation
  overwrites one, the job still succeeds.
- **Invalid mapping.** A mapping that no longer passes the rules (its field was deleted, access was removed, the
  built-in mapping now writes it) is skipped for the batch.
- **Value the field can't hold.** A value that is too long, not a value of a restricted picklist, or not a number
  is left out of that record.
- Both are listed in the job snapshot under `customMappingsSkipped`, and logged by the service.

## 7. Switch and access

- `CUSTOM_MAPPINGS_ENABLED` in `migration-service/.env`. Off: the screen shows the built-in rows only, custom
  mappings can't be added or changed, and migrations use the built-in mapping only.
- Every Migration Console user may add, deactivate and delete custom mappings (D-155). Built-in rows can't be changed.
- Before a field can be picked, give the integration user access to it: read on a CPQ source field
  (`Migration_Integration` for quotes, `Contract_Migration_Integration` for contracts), edit on an RCA target field.
- `MappingReviewController` (Apex) calls the service and always sends the logged-in user and the org, never values
  from the browser.

## 8. Service endpoints

All need the bearer token. These endpoints call Salesforce synchronously (exception to D-47).

| Method | Path | Result |
|---|---|---|
| GET | `/v1/mappings?includeInactive=` | Migrations → objects → rows (built-in and custom); `customEnabled`, `customError` |
| GET | `/v1/mappings/candidates?pair=` | The CPQ and RCA fields that can be picked for one pair |
| POST | `/v1/mappings/custom/validate` | Dry run: `{ok, issues[], resolved}` |
| POST | `/v1/mappings/custom` | 201 created; 422 with the failing rules; 409 the RCA field already has an active mapping |
| POST | `/v1/mappings/custom/{id}/deactivate` | 200; 409 already deactivated |
| DELETE | `/v1/mappings/custom/{id}?orgId=&requestedBy=` | 200; 404 not a custom mapping |
| POST | `/v1/mappings/reload` | Re-reads the records from Salesforce |

With the switch off, every endpoint except `GET /v1/mappings` answers 403. Validate, add, deactivate, delete and
reload also answer 403 for another org.

## 9. Tests

- **Offline:** 165 tests pass (`migration-service\.venv\Scripts\python.exe -m pytest`). The new ones cover the
  catalog against the code, the rules, the endpoints, and applying the mappings to quote, amendment quote,
  contract, MDQ and amendment order plans.
- **Apex:** `MappingReviewControllerTest`, 11 tests.
- **Live, the whole showcase catalog with six test mappings:** see section 10.

## 10. Live results (cpq2rca)

Run on 9 December 2026. The showcase was cleaned and re-seeded, then the whole catalog was run
([TEST-CASES.md](../TEST-CASES.md)) with `CUSTOM_MAPPINGS_ENABLED=true` and six test mappings active:

| Mapping | RCA field | Value |
|---|---|---|
| MFM-0004 | `Quote.Description` | Field Copy of `SBQQ__Quote__c.Name` |
| MFM-0005 | `QuoteLineItem.Description` | Constant "Migrated by the Phase 36 live test" |
| MFM-0006 | `QuoteLineItem.UnitCost` | Field Copy of `SBQQ__QuoteLine__c.SBQQ__Number__c` |
| MFM-0007 | `Contract.SpecialTerms` | Field Copy of `Contract.ContractNumber` |
| MFM-0008 | `Order.Description` | Constant "Migrated by the Phase 36 live test" |
| MFM-0009 | `OrderItem.Description` | Constant "Migrated by the Phase 36 live test" |

**Results: identical to the run without custom mappings.**

- **Contracts** (batch a1MdN00000831arUAA):
  - TC-01..08 and the three TQ base contracts succeeded with Amount Variance 0.
  - TC-09 failed with `UNMAPPED_PRODUCT` and TC-10 with `RAMPED_BUNDLE_NOT_SUPPORTED`, as expected.
- **Quotes** (batch a1MdN00000832jpUAA):
  - The 19 expected quotes succeeded and repriced with `Succeeded`, the amendment quotes TQ-05..07 included.
  - TQ-10, TQ-11, TQ-22 and TQ-23 failed with their expected codes.
  - The 16 quotes migrated in an earlier batch the same day were re-migrated in place.

**Values written (checked with SOQL):**

- **Contracts:** all 11 RCA contracts have `SpecialTerms` = their CPQ contract number.
- **Orders:** all 18 orders have the constant `Description`, the 7 amendment orders included.
- **Order products:** all 23 have the constant, including:
  - the Amend and Cancel lines;
  - the three MDQ ramp segments of TC-08.
- **Quote lines:** all 42 have `Description` and `UnitCost`, including:
  - the ramp and bundle segments;
  - the Cancel line of TQ-07, with UnitCost = the CPQ line number.
- **`Quote.Description`:** an org automation overwrites it with "Claude-Description Added" on every quote. Custom
  fields are not read back (section 6), so the jobs still succeeded.
- **Job snapshots:** every job's `Mapping_Snapshot__c` lists the mappings under `customMappings`. None has
  `customMappingsSkipped`.

**Not covered by the showcase:**

- **"No change" parents:** no showcase contract has a bundle on an amendment order, so a "no change" parent line
  isn't covered live. It is covered offline in `test_mapping_apply.py`.
- **Skipped mappings:** skipping an invalid mapping or a value the field can't hold is also covered offline only.

**After the run:** MFM-0004..0009 were deactivated through the service, so no custom mapping is active.
`CUSTOM_MAPPINGS_ENABLED` is still `true` in `migration-service/.env`.
