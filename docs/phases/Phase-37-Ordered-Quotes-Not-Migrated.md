# Phase 37: ordered CPQ quotes are never migrated as quotes

Decision: D-156 in [DECISIONS.md](../DECISIONS.md). Test cases: [TEST-CASES.md](../TEST-CASES.md).

## 1. Why

Before this phase, an ordered CPQ quote of type `Quote` was listed on the Quotes tab and migrated as a new RCA quote
(D-100). Its order and contract are migrated on the Contracts tab, so the same business could end up in RCA twice:
once as a quote and once as a contract. That was the "known risk" in D-150.

Now a quote that has been ordered is migrated only with its contract.

## 2. The rule

- **Ordered** means `SBQQ__Ordered__c = true`, for any quote type (Quote, Amendment, Renewal, Re-Quote). Whether an
  Order record exists is not checked.
- **RCA quotes already migrated** from ordered quotes before this phase stay as they are. Example: TQ-12's RCA quote
  00001817.

## 3. Where it is enforced

| Layer | Where | What happens to an ordered quote |
|---|---|---|
| Quotes tab list | `MigrationConsoleController.getQuotes` | Not listed. The list returns unordered quotes of type Quote or Amendment only. |
| Migrate Selected | `MigrationConsoleController.startMigration` | The request is **not** rejected; the quote is queued with the others. An RCA quote migrated from it earlier is not deleted (the D-108 re-migration delete is skipped). |
| Service | `validate_phase19` (`app/migration/validate.py`) | The job fails with `ALREADY_ORDERED`: "The quote is ordered: it is migrated with its contract". This is checked first, before anything is written. The other quotes of the batch are not affected. |
| Retry Failed | `MigrationConsoleController.retryFailed` | No special rule: the job is retried and fails again with `ALREADY_ORDERED`. |

**Amendment quotes:**
- Unordered ones still take the Phase 34 path.
- Ordered ones were already refused (`amendment_quote.py`) and hidden.

**Not changed:** the Contracts tab, the contract migration and the reprice.

## 4. Changed files

- `force-app/main/default/classes/MigrationConsoleController.cls` and `MigrationConsoleControllerTest.cls`.
- `migration-service/app/migration/validate.py` and `app/core/config.py` (comment).
- Tests: `tests/test_phase19.py` and `tests/test_amendment_quote.py` (comment).
- Showcase:
  - `scripts/showcase/run_cases.py`: no longer submits ordered cases, and reports them as "Not listed (ordered)";
  - `seed.apex` and `seed_quotes.apex`: the new TQ-12 label.
- Docs: DECISIONS (D-156), TEST-CASES, Quote-Structure-Coverage (A3), Data-Flow-and-APIs.

## 5. Tests

- **Offline:** 169 tests pass (`migration-service\.venv\Scripts\python.exe -m pytest`). The new test checks that an
  ordered Quote, Renewal, Amendment or Re-Quote fails with `ALREADY_ORDERED` only, even when an RCA quote was
  migrated from it earlier.
- **Apex:** `MigrationConsoleControllerTest` and `MigrationRepriceTest`, 22 tests. Deploy with both: alone,
  `MigrationConsoleControllerTest` covers 74.4 % of the controller, under the 75 % a specified-tests deploy needs.
  The new tests check that:
  - the list shows only unordered quotes;
  - an ordered quote is queued with the others, and its earlier RCA quote and the job's link to it are kept.

## 6. Live results (cpq2rca, 9 December 2026)

1. **Quotes tab list:** `getQuotes`, called live, returns no ordered quote.
   - *Test cases only* on: 22 rows, every case except TQ-12.
   - *Test cases only* off: 23 rows.
   - The org has 24 ordered quotes, and none is listed.
2. **Ordered quote submitted anyway** (batch a1MdN00000839QLUAY): `startMigration` with TQ-12 (Q-00789) and TQ-01
   (Q-00778).
   - TQ-12's job MJ-001687 failed with `ALREADY_ORDERED`.
   - TQ-01 succeeded and repriced in the same batch.
   - TQ-12's RCA quote 00001817 from the earlier migration is still there, unchanged (last modified this morning).
3. **Quote catalog** (batch a1MdN00000839erUAA, 22 quotes):
   - 18 succeeded and repriced `Succeeded`, the amendment quotes TQ-05..07 included.
   - TQ-10, TQ-11, TQ-22 and TQ-23 failed with their expected codes.
   - TQ-12 was not submitted; the runner reports it as "Not listed (ordered)".
