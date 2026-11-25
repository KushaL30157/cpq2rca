# Phase 9: Salesforce Clients (basic)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24): **basic, positive flow only** |
| **Code** | [app/sf/](../../migration-service/app/sf/) |
| **Target org** | `cpq2rca`, as `migration.integration@cpq2rca.tattvavid.dev` (JWT, Phase 3) |
| **Decisions** | D-49, D-50 in [DECISIONS.md](../DECISIONS.md) |

## 1. What was built
| Module | Behaviour |
|---|---|
| `auth.py` | `SalesforceAuth`: signs an RS256 JWT with the Phase 3 key (`SF_PRIVATE_KEY_PATH`, consumer key from `SF_CLIENT_ID_FILE`) → `POST /services/oauth2/token` → access token, instance URL, and **org Id** (from the identity URL). The token is cached in memory. `SalesforceClient.request()` adds the bearer header, builds `/services/data/v68.0/...` URLs, and **logs in again once after a 401** |
| `bulk.py` | `query(soql) → (rows, jobId)`: create the job → poll with backoff (2→30 s, 30 min timeout) → read results, following `Sforce-Locator` → parse the CSV. `ingest(object, operation, rows, external_id) → IngestResult`: create the job (CSV, LF) → PUT the CSV → `UploadComplete` → poll → download `successfulResults`, `failedResults` and `unprocessedrecords`. `IngestResult.by_key(column)` indexes rows by the external id. A Failed/Aborted job → `BulkJobError` (`BULK_JOB_FAILED`). The CSV writer takes the union of columns, writes None as empty, and passes `#N/A` through for nulling |
| `rest.py` | `patch_records(client, sobject, records)`: sObject Collections PATCH, `allOrNone = false`, 200 records per call |

## 2. Deliberately not built yet (basic version, D-50)
- tenacity retries for 5xx/429/`REQUEST_LIMIT_EXCEEDED`
- splitting uploads over 100 MB
- `Sforce-Limit-Info` logging
- respx-mocked unit tests and coverage
- concurrent queries

## 3. Live test against cpq2rca (`pytest -m live`)
| Test | Result | Bulk jobs |
|---|---|---|
| `test_jwt_login`: token + instance URL; guard org = `00DdN000012SXAg` | ✅ | — |
| `test_bulk_query_migtest_quotes`: Bulk query returns exactly MIGTEST Q1–Q5 | ✅ | query `750dN00000HeK1SQAV` |
| `test_bulk_upsert_rest_patch_bulk_delete`: std price book query → Bulk **upsert** one SPIKE Quote on `Legacy_Quote__c` → REST **PATCH** `Payment_Term__c` → Bulk **delete** → re-query shows 0 left | ✅ | query `750dN00000HeLaDQAV`, upsert `750dN00000HeLbpQAF` (1 ok), delete `750dN00000HeLdRQAV` (1 ok), check `750dN00000HeLf3QAF` |

Result: **3 passed** in about 20 s. No test data was left behind.

**Issue fixed during the build:** the first org-guard version queried `Organization`, which the integration user may not read (least privilege). The org Id now comes from the login response's identity URL.

## 4. How to run
```powershell
cd migration-service
.\.venv\Scripts\python -m pytest -m live -o addopts=""
```
