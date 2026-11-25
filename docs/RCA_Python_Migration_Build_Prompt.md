# Build Prompt — CPQ → Revenue Cloud (RCA/RLM) Quote Migration with a Python Bulk API 2.0 Worker

> Paste this whole document into the AI coding agent working in the **target** org/project. It is self-contained.

## 0. Role and how to work
You are a senior Salesforce + Python engineer. Build the system below **phase by phase** (§12). Rules:
- After each phase, stop and report what was built and how to test it.
- Do not add scope beyond §2. **Do not change the architecture or the mapping rules.** If something is genuinely ambiguous, choose the simplest option, record it in `DECISIONS.md`, and continue.
- Never modify CPQ (`SBQQ__*`) data. Only **read** CPQ, and **write** only RCA objects and the tracking objects.

## 1. Goal
An admin selects legacy **Salesforce CPQ quotes** (`SBQQ__Quote__c`) in an LWC. An external Python service migrates them, using **Bulk API 2.0**, into native **Revenue Cloud / RLM `Quote` + `QuoteLineItem`** records, with full tracking in Salesforce.

## 2. Scope (v1)
**In scope:**
- CPQ quotes where:
  - `SBQQ__Type__c = 'Quote'`
  - `SBQQ__Ordered__c = false`
  - every line has `SBQQ__SegmentIndex__c` null or 1 (single-year)
  - no line has `SBQQ__RequiredBy__c` set and no line has `SBQQ__Bundle__c = true`
  - every CPQ product on the quote maps to an RCA product with a PricebookEntry (§6.1)
- Header and line mapping (§6), tracking, retry of failed jobs, and deleting a migrated quote so it can be migrated again

**Out of scope (do NOT build):** Orders, Contracts, Assets, renewals, amendments, multi-year/MDQ, bundles, attributes, repricing, catalog/product creation.

## 3. Architecture

```
SALESFORCE ORG
  LWC "Migration Console"  ──@AuraEnabled──>  MigrationConsoleController
     ^ polls getBatchStatus (5s)                 │ 1. validate eligibility
     │                                           │ 2. insert Migration_Batch__c + Migration_Job__c
     │                                           │ 3. System.enqueueJob(MigrationDispatchQueueable)
  Tracking objects <──────────────┐              v
  Migration_Batch__c / _Job__c    │    MigrationDispatchQueueable (AllowsCallouts)
                                  │        1 async POST callout:Migration_Service/v1/migrations
                                  │              │ HTTPS JSON, OAuth 2.0 Client Credentials / mTLS
EXTERNAL CLOUD                    │              v
  FastAPI gateway  ── authenticates, validates, idempotent on batchId, enqueues → HTTP 202 (<200 ms)
  Broker (Redis / SQS)
  Celery workers  (one task per CHUNK of quotes, default 200)
     1. EXTRACT    Bulk API 2.0 query jobs  (quotes, lines, RCA catalog, existing RCA quotes)
     2. VALIDATE   per quote (in memory)
     3. TRANSFORM  CPQ rows → RCA Quote CSV + QuoteLineItem CSV
     4. LOAD       Bulk API 2.0 ingest jobs: upsert Quote → upsert QuoteLineItem → compensate → finalize
     5. CALLBACK   sObject Collections PATCH on Migration_Job__c / Migration_Batch__c
                   auth to Salesforce: OAuth 2.0 JWT Bearer, dedicated integration user
```

**Design rules (follow exactly):**
1. **Callout through a Queueable.** Apex cannot make a callout after DML in the same transaction. The controller does the DML, then enqueues `MigrationDispatchQueueable`, which sends the single POST and sets the batch to `Submitted` or `Dispatch Failed`.
2. **Idempotency:**
   - `Quote.Legacy_Quote__c` and `QuoteLineItem.Legacy_Quote_Line__c` are **External ID + Unique** text(18) fields.
   - All loads are Bulk **upserts** on them, so retries never create duplicates.
   - `Migration_Job__c.Idempotency_Key__c` (unique) = CPQ quote Id.
3. **Bulk API 2.0 only** for migration data, both extract (query jobs) and load (ingest jobs).
4. **Quote-level consistency with Bulk.** Bulk API is not atomic across objects, so the load runs in 4 ordered stages (§7 step 4):
   - Quotes are inserted with `IsMigrated__c = false`.
   - Any quote whose lines fail is **deleted** (compensation).
   - Only fully loaded quotes are flipped to `IsMigrated__c = true`.
5. **No silent skips.** Any line that cannot be mapped fails its quote in VALIDATE, with a reason listing every bad line.

## 4. Salesforce metadata (target org)

### 4.1 Fields on standard objects
| Object | Field | Type | Notes |
|---|---|---|---|
| Quote | `Legacy_Quote__c` | Text(18), External ID, Unique | CPQ quote Id; upsert key and back-link |
| Quote | `IsMigrated__c` | Checkbox | `false` on insert, `true` after lines load (rule 4) |
| Quote | `Migration_Job__c` | Lookup(Migration_Job__c) | |
| Quote | `Payment_Term__c` | Text(255) | From `SBQQ__PaymentTerms__c` |
| Quote | `Adjustment__c` | Currency(16,2) | Σ line adjustment (§6.3) |
| QuoteLineItem | `Legacy_Quote_Line__c` | Text(18), External ID, Unique | CPQ line Id; upsert key |
| QuoteLineItem | `CPQ_Final_Price__c` | Currency(16,2) | §6.3 |
| QuoteLineItem | `CPQ_Discount__c` | Percent / Number(16,2) | §6.3 |
| Product2 | `Legacy_CPQ_Product__c` | Lookup(Product2) | On the **RCA** product, pointing to the **CPQ** product |

### 4.2 Tracking objects
**`Migration_Batch__c`** (Auto Number `MB-{00000}`):
- `Status__c` picklist: `Draft, Submitted, Dispatch Failed, In Progress, Completed, Completed With Errors`
- `Total_Jobs__c`, `Succeeded_Jobs__c`, `Failed_Jobs__c`: roll-up COUNTs with status filters
- `Requested_By__c` (User), `Submitted_At__c`, `Completed_At__c`, `Dispatch_Response__c` (Long Text), `Service_Request_Id__c` (Text 64)

**`Migration_Job__c`** (Auto Number `MJ-{000000}`, Master-Detail to the batch):
- `CPQ_Quote__c` (Lookup SBQQ__Quote__c), `Idempotency_Key__c` (Text 18, Unique, External ID)
- `Status__c` picklist: `Queued, Extracting, Validating, Transforming, Loading, Succeeded, Failed`
- `RCA_Quote__c` (Lookup Quote), `Source_Line_Count__c`, `Migrated_Line_Count__c`
- `Error_Code__c` (Text 80), `Error_Message__c` (Long Text 32k), `Attempt__c` (Number)
- `Started_At__c`, `Completed_At__c`, `Worker_Trace_Id__c` (Text 64)
- `Bulk_Job_Ids__c` (Long Text): the Bulk query/ingest job Ids that touched this quote, for audit
- `Mapping_Snapshot__c` (Long Text 131k): the transformed JSON for this quote

### 4.3 Auth and connectivity
- **Salesforce → Python:** External Credential + **Named Credential `Migration_Service`**, using OAuth 2.0 Client Credentials (or mTLS).
  - Permission Set `Migration_Console_User`: External Credential principal access, Apex class access, CRUD on the tracking objects, read on CPQ.
- **Python → Salesforce:** an External Client App / Connected App with **JWT Bearer**, for a dedicated **integration user**.
  - Permission Set `Migration_Integration`: **API Enabled + Bulk API Hard Delete off** (use soft delete); read on `SBQQ__Quote__c`, `SBQQ__QuoteLine__c`, Product2, PricebookEntry, ProductSellingModelOption, Opportunity, Contact, Pricebook2; create/edit/delete on Quote and QuoteLineItem; edit on the tracking objects.

### 4.4 Apex
**`MigrationConsoleController`** (`with sharing`):
| Method | Behaviour |
|---|---|
| `getQuotes(String statusFilter, Id accountId, String migrationFilter)` (cacheable) | Up to 200 CPQ quotes (Type='Quote'), each with `eligible`/`ineligibleReason` (§2, using an aggregate query on the lines), `migrationStatus` and `rcaQuoteId`. `migrationFilter` = Pending / Migrated / All. |
| `startMigration(List<Id> cpqQuoteIds)` | Re-validates eligibility on the server. Rejects quotes that already have a job in `Queued…Loading` or `Succeeded`. Inserts 1 batch (Draft) + jobs (upsert on `Idempotency_Key__c`; a Failed job is reset and `Attempt__c` incremented). Enqueues the dispatch Queueable. Returns `batchId`. Max 2 000 quotes per call. |
| `getBatchStatus(Id batchId)` | Batch plus jobs (status, error, RCA quote). |
| `retryFailed(Id batchId)` | New batch over the failed jobs (same job records), then dispatch. |
| `deleteMigratedQuote(Id rcaQuoteId)` | Deletes the RCA Quote (CRUD check) and sets its job to `Failed / DELETED_BY_USER`, so the quote becomes migratable again. |

**`MigrationDispatchQueueable`** (Queueable, AllowsCallouts):
- Sends payload §5.1 by POST with a 20 s timeout.
- 202 → `Submitted` + `Service_Request_Id__c`.
- Anything else → batch `Dispatch Failed`, jobs `Failed / DISPATCH_FAILED`, and the response body stored.

Tests with `HttpCalloutMock`, coverage ≥ 85 %.

### 4.5 LWC `migrationConsole` (basic)
- **Filters:** CPQ status, account (`lightning-record-picker`), Pending/Migrated/All.
- **`lightning-datatable`** with selection. Columns: CPQ quote link, account, status, net amount, line count, eligibility badge + reason, migration status, RCA quote link. Ineligible rows cannot be selected.
- **"Migrate Selected"** → `startMigration`, then polls `getBatchStatus` every 5 s until a terminal state (clears the interval in `disconnectedCallback`).
- **Progress bar and per-job status/errors**, plus "Retry Failed" and "Delete migrated quote" (confirm modal).
- Every Apex error shows a toast. Errors are never swallowed.

## 5. Python service

### 5.1 Inbound contract
`POST /v1/migrations`
```json
{ "batchId": "a0B...", "orgId": "00D...", "requestedBy": "005...",
  "jobs": [ { "jobId": "a0C...", "cpqQuoteId": "a0q...", "attempt": 1 } ] }
```
Responses:
- `202 {"requestId":"<uuid>","accepted":N}`
- `400` schema error
- `401/403` authentication failure
- `409` when the `batchId` was already accepted: return the original `requestId` and enqueue nothing

`GET /healthz` → `200`.

### 5.2 Stack and layout
Python 3.12, FastAPI + Uvicorn, Pydantic v2, Celery 5 (Redis broker; SQS optional through config), `httpx`, `PyJWT`, `tenacity`, `structlog`, the stdlib `csv` module, `pytest` + `respx`, and Docker Compose (api, worker, redis).

```
migration-service/
  app/
    api/main.py, api/schemas.py
    core/config.py          # SF_LOGIN_URL, SF_CLIENT_ID, SF_USERNAME, SF_PRIVATE_KEY_PATH, SF_API_VERSION=v66.0,
                            # REDIS_URL, CHUNK_SIZE=200, BULK_POLL_MIN_S=2, BULK_POLL_MAX_S=30, BULK_TIMEOUT_S=1800
    core/logging.py
    sf/auth.py              # JWT bearer token cache, refresh on 401
    sf/bulk.py              # Bulk API 2.0 client (see 5.3)
    sf/rest.py              # sObject Collections PATCH for status callbacks only
    migration/extract.py    # Bulk queries -> dict rows
    migration/validate.py
    migration/transform.py  # pure functions -> rows for quotes.csv / lines.csv
    migration/load.py       # 4 ingest stages + result reconciliation
    migration/status.py
    workers/celery_app.py, workers/tasks.py   # run_batch -> migrate_chunk
  tests/  docker-compose.yml  Dockerfile  .env.example  README.md  DECISIONS.md
```

### 5.3 Bulk API 2.0 client requirements (`sf/bulk.py`)
- **`query(soql) -> list[dict]`**:
  1. `POST /services/data/{v}/jobs/query` with `{"operation":"query","query":soql}`.
  2. Poll `GET /jobs/query/{id}` with exponential backoff until `JobComplete` (raise on `Failed`/`Aborted`, including `errorMessage`).
  3. Stream `GET /jobs/query/{id}/results?maxRecords=50000`, following the `Sforce-Locator` header until it is `null`, and parse the CSV.
  4. Return the rows plus the job id.
- **`ingest(object, operation, rows, external_id_field=None) -> IngestResult`**:
  1. `POST /jobs/ingest` (`object`, `operation` ∈ upsert/update/delete, `externalIdFieldName`, `contentType: CSV`, `lineEnding: LF`).
  2. `PUT /jobs/ingest/{id}/batches` with the CSV (split into multiple jobs if larger than 100 MB).
  3. `PATCH {"state":"UploadComplete"}`, then poll until `JobComplete` / `Failed`.
  4. Download `successfulResults/` (`sf__Id`, `sf__Created` + columns), `failedResults/` (`sf__Error` + columns) and `unprocessedrecords/`.
  5. Return them keyed by the external-id column.
- **Dates:** `YYYY-MM-DD`. **Nulls:** `#N/A` for nulling; omit the column if it is empty for all rows. **Relationship by external id:** a CSV header such as `Quote.Legacy_Quote__c`.
- **Retries:** transient HTTP (5xx, 429, `REQUEST_LIMIT_EXCEEDED`) via tenacity. Never retry a completed job blindly; use the result files.
- **Logging:** log every Bulk job id with `batchId`/`chunkId`, and keep the job ids so they can be written to `Bulk_Job_Ids__c`.

## 6. Mapping rules (same as the current Apex implementation, reduced to single-year quotes)

### 6.1 Products (prerequisite; the migration never creates products)
- **Product match:**
  1. RCA `Product2` where `Legacy_CPQ_Product__c = SBQQ__Product__c`
  2. otherwise an RCA `Product2` with the same `Name` (a product that is not one of the CPQ products on the quote)
  3. otherwise → `PRODUCT_NOT_MAPPED`
- **Pricebook:**
  1. `SBQQ__PricebookId__c`
  2. else `SBQQ__Opportunity2__r.Pricebook2Id`
  3. else the standard pricebook
- **PBE:** for (RCA product, resolved pricebook), else the standard pricebook, else `PBE_NOT_FOUND`.
- **Selling model:** the `ProductSellingModelOption` of the RCA product, giving `ProductSellingModelId` and `ProductSellingModel.SellingModelType`.

### 6.2 Header: `SBQQ__Quote__c` → `Quote`
| CPQ | RCA Quote |
|---|---|
| `Id` | `Legacy_Quote__c` (upsert key) |
| `Name` | `Name`. Kept as is unless it starts with `Q-`; then `"Quote for <Account.Name> - <Name>"`, truncated to 80 |
| `SBQQ__Opportunity2__c` | `OpportunityId` |
| resolved pricebook | `Pricebook2Id` |
| `SBQQ__Status__c` | `Status` |
| `SBQQ__StartDate__c` / `SBQQ__ExpirationDate__c` | `StartDate` / `ExpirationDate` |
| `SBQQ__PrimaryContact__c`, `.Email`, `.Phone`, `.Fax` | `ContactId`, `Email`, `Phone`, `Fax` |
| `SBQQ__PaymentTerms__c` | `Payment_Term__c` |
| `SBQQ__Billing{Name,Street,City,State,PostalCode,Country}__c` | `Billing{Name,Street,City,State,PostalCode,Country}` |
| `SBQQ__Shipping{Name,Street,City,State,PostalCode,Country}__c` | `Shipping{Name,Street,City,State,PostalCode,Country}` |
| Σ line adjustment (§6.3) | `Adjustment__c` (set only if ≠ 0) |
| — | `IsMigrated__c = false` (stage A), `Migration_Job__c = jobId` |

### 6.3 Lines: `SBQQ__QuoteLine__c` → `QuoteLineItem`
This is the current `aggregateLifecycleFinancials` logic applied to a single quote (no amendments).

| RCA QuoteLineItem | Value |
|---|---|
| `Legacy_Quote_Line__c` | CPQ line `Id` (upsert key) |
| `Quote.Legacy_Quote__c` | CPQ quote `Id` (relationship column, links the line to its quote) |
| `Product2Id` / `PricebookEntryId` | §6.1 |
| `Quantity` | `SBQQ__Quantity__c` |
| `UnitPrice` | `SBQQ__NetPrice__c` |
| `CPQ_Final_Price__c` | `SBQQ__NetTotal__c ÷ SBQQ__Quantity__c` (blended price) |
| `CPQ_Discount__c` | `SBQQ__Discount__c` |
| line adjustment (for the header) | `SBQQ__NetTotal__c − SBQQ__NetPrice__c × SBQQ__Quantity__c` |

Fallback, used only when `SBQQ__Quantity__c` is null or 0 (no aggregate possible), exactly as in the current Apex:
- `Quantity = SBQQ__EffectiveQuantity__c` if > 0, else 1
- `UnitPrice = SBQQ__NetPrice__c` (else `SBQQ__RegularPrice__c`, else 0), divided by Quantity when Quantity > 1
- `CPQ_Final_Price__c = UnitPrice`, adjustment = 0

| RCA QuoteLineItem | Rule |
|---|---|
| `StartDate` | `SBQQ__EffectiveStartDate__c` ?? `SBQQ__StartDate__c` |
| `ProductSellingModelId` | from §6.1 if present |
| `BillingFrequency = 'Annual'` | when SellingModelType ∈ {TermDefined, Evergreen}, **or** there is no selling model and the CPQ product `SBQQ__SubscriptionType__c` is not null and not 'One-time' |
| `EndDate`, `SubscriptionTerm`, `PeriodBoundary = 'Anniversary'` | under the same condition: `EndDate = SBQQ__EffectiveEndDate__c ?? SBQQ__EndDate__c`; `SubscriptionTerm = SBQQ__SubscriptionTerm__c` (integer, if > 0) |

`transform.py` must be **pure** (rows in → CSV rows + warnings out) and fully unit-tested against these tables.

## 7. Worker pipeline (`migrate_chunk`, one chunk = up to `CHUNK_SIZE` quotes)
The gateway task `run_batch` splits the jobs into chunks and enqueues `migrate_chunk` for each. Each step updates the job statuses for the chunk through sObject Collections PATCH (200 records per call).

1. **EXTRACT** (Bulk query jobs, run concurrently):
   - (a) quotes: all §6.2 fields + `SBQQ__Type__c`, `SBQQ__Ordered__c`, `SBQQ__Account__r.Name`, `SBQQ__Opportunity2__r.Pricebook2Id`, `SBQQ__PrimaryContact__r.Email/Phone/Fax`, `WHERE Id IN (...)`
   - (b) lines: all §6.3 fields + `SBQQ__Quote__c`, `SBQQ__Product__c`, `SBQQ__Product__r.Name`, `SBQQ__Product__r.SBQQ__SubscriptionType__c`, `SBQQ__SegmentIndex__c`, `SBQQ__RequiredBy__c`, `SBQQ__Bundle__c`, `WHERE SBQQ__Quote__c IN (...)`
   - (c) existing RCA quotes: `SELECT Id, Legacy_Quote__c, IsMigrated__c FROM Quote WHERE Legacy_Quote__c IN (...)`

   Then, from the distinct CPQ product Ids and names:
   - (d) RCA `Product2`
   - (e) `PricebookEntry` for those products in the resolved pricebooks + the standard pricebook
   - (f) `ProductSellingModelOption`
   - (g) the standard `Pricebook2` Id
2. **VALIDATE** (per quote): §2 eligibility + §6 rules; collect **all** errors.
   - Quotes with errors → `Failed`, `Error_Code__c` = the first code, `Error_Message__c` = every error with its line Id/product name. They are excluded from loading.
   - A quote that already has `IsMigrated__c = true` → `Failed / ALREADY_MIGRATED`.
3. **TRANSFORM:** build `quotes.csv` rows and `lines.csv` rows, and write each quote's JSON to `Mapping_Snapshot__c`.
4. **LOAD** (Bulk ingest, in this order):
   - **Stage A:** upsert `Quote` on `Legacy_Quote__c`. Quotes in `failedResults` → `Failed / SF_LOAD_ERROR` with `sf__Error`.
   - **Stage B:** upsert `QuoteLineItem` on `Legacy_Quote_Line__c`, only for quotes that succeeded in A. A quote with **any** failed or unprocessed line is marked as failed.
   - **Stage C (compensation):** Bulk `delete` of the RCA Quotes marked failed in B (soft delete; their lines cascade). Their jobs → `Failed / SF_LOAD_ERROR` with the line errors. If the compensation itself fails, set `Error_Code__c = 'COMPENSATION_FAILED'` and leave the quote with `IsMigrated__c = false`.
   - **Stage D (finalize):** Bulk `update` of `IsMigrated__c = true` for the quotes fully loaded.
5. **CALLBACK:**
   - Succeeded jobs: `RCA_Quote__c`, `Migrated_Line_Count__c`, `Completed_At__c`, `Bulk_Job_Ids__c`.
   - Then recompute the batch status: all terminal → `Completed` / `Completed With Errors`, otherwise `In Progress`.

**Celery task rules:**
- `acks_late=True`, `max_retries=3` with backoff, for transient errors only.
- **Re-running a chunk is safe:** upserts reuse the external ids, and VALIDATE skips quotes already `IsMigrated__c = true`.
- Worker concurrency is configurable; log `Sforce-Limit-Info`.
- No PII in logs.

## 8. Error codes (use these exact values)
`NOT_ELIGIBLE_TYPE, ALREADY_ORDERED, MULTI_YEAR, HAS_BUNDLE, NO_LINES, PRODUCT_NOT_MAPPED, PBE_NOT_FOUND, ALREADY_MIGRATED, SF_LOAD_ERROR, COMPENSATION_FAILED, BULK_JOB_FAILED, SF_API_TRANSIENT, AUTH_ERROR, DISPATCH_FAILED, DELETED_BY_USER, UNEXPECTED`

## 9. Non-functional requirements
- The gateway responds in < 200 ms and makes no Salesforce calls in the request path.
- **No duplicates on any retry.**
- **Traceability:** CPQ quote ↔ job ↔ RCA quote ↔ Bulk job ids, plus the mapping snapshot.
- Respect Bulk API limits (daily batch allocation, 100 MB per upload). `CHUNK_SIZE` is configurable.
- `ruff` + `mypy` clean; ≥ 85 % test coverage on `migration/` and `sf/bulk.py` (respx mocks for every Bulk endpoint).

## 10. Test data (create in the target org)
1. CPQ products `P-CPQ-SUB` (subscription) and `P-CPQ-ONE` (one-time). RCA products `P-RCA-SUB` (TermDefined, Annual) and `P-RCA-ONE` (OneTime), each with `Legacy_CPQ_Product__c` set and active PBEs in the standard pricebook.
2. One Account, Opportunity and Contact.
3. CPQ quotes:
   - **Q1** valid: 2 lines (qty 5 with a 10 % discount, qty 1)
   - **Q2** with an unmapped product
   - **Q3** with `SBQQ__Ordered__c = true`
   - **Q4** multi-segment
   - **Q5** valid, but a validation rule in the target org rejects one of its QuoteLineItems (to test compensation)

## 11. Acceptance criteria
- [ ] Migrating Q1: batch `Submitted` → `Completed`. One RCA Quote with `Legacy_Quote__c = Q1.Id` and `IsMigrated__c = true`. 2 QLIs whose `Quantity`, `UnitPrice`, `CPQ_Final_Price__c` and `CPQ_Discount__c` follow §6.3. The job shows the Bulk job ids.
- [ ] Migrating Q1 again is rejected. After deleting the RCA quote, migrating again creates exactly one quote.
- [ ] Q2 → `Failed / PRODUCT_NOT_MAPPED` with the product name; no RCA Quote is created.
- [ ] Q3 and Q4 cannot be selected and show their reason.
- [ ] Q5 → `Failed / SF_LOAD_ERROR` with the line error, and its RCA Quote has been deleted by compensation.
- [ ] A batch of 500 eligible quotes completes in chunks with no duplicates. Killing a worker mid-chunk and restarting it completes the work.
- [ ] Python service down → `Dispatch Failed`; "Retry Failed" works once the service is back.
- [ ] The LWC shows live progress and a toast on every server error.

## 12. Build phases (stop after each)
1. Salesforce metadata (fields, tracking objects, permission sets, Named/External Credential placeholders)
2. Apex controller + dispatch Queueable + tests
3. LWC Migration Console
4. Python gateway + Celery wiring + docker-compose + idempotent `POST /v1/migrations`
5. `sf/auth.py` + `sf/bulk.py` (query and ingest, with result files) + `sf/rest.py`, with tests
6. Pipeline: extract → validate → transform (unit tests against §6) → load stages A–D → callback
7. End-to-end with the §10 data against the §11 checklist; `README.md` and `DECISIONS.md`

## 13. Phase-2 backlog (do not build now)
Bundles (`QuoteLineRelationship`), attributes, MDQ ramps (`actions/place` + `actions/clone`), amendments/renewal lifecycle aggregation, Orders/Contracts/Assets, RLM repricing, Platform Event push to the LWC.
