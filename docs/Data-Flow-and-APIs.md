# Data Flow and APIs: from CPQ quotes to RCA quotes

This document covers how one migration batch moves data, and lists **every API** the solution calls. All Salesforce calls use API version **v68.0** against `https://cpq2rca-dev-ed.develop.my.salesforce.com`, as the integration user (JWT), unless noted.

**Rule:** CPQ (`SBQQ__*`) is **only read**. The service writes only RCA `Quote` / `QuoteLineItem` and the tracking objects.

```mermaid
flowchart TB
  A["1 EXTRACT<br/>7 Bulk API 2.0 query jobs"] --> B["2 VALIDATE<br/>spec section 2 + section 6.1 mapping (pure)"]
  B -->|failed quotes| CB1["Job: Failed + codes"]
  B --> C["3 TRANSFORM<br/>spec 6.2 header / 6.3 lines (pure)"]
  C --> D["4 LOAD (Bulk API 2.0 ingest)<br/>A upsert Quote -> B upsert QLI -> C delete broken quotes -> D IsMigrated=true"]
  D --> E["5 CALLBACK<br/>sObject Collections PATCH on jobs + batch"]
  E -->|after the last chunk| F["6 REPRICE (Phases 15-16)<br/>Place Sales Transaction per quote, 5 in parallel<br/>success from the API response"]
```

Code: [workers/tasks.py](../migration-service/app/workers/tasks.py) (`migrate_chunk`) calls [extract.py](../migration-service/app/migration/extract.py), [validate.py](../migration-service/app/migration/validate.py), [transform.py](../migration-service/app/migration/transform.py), [load.py](../migration-service/app/migration/load.py) and [status.py](../migration-service/app/migration/status.py).

---

## 1. Extract: what is read from CPQ and the catalog (Bulk API 2.0 query jobs)
| # | Object | Fields | Filter |
|---|---|---|---|
| (a) | `SBQQ__Quote__c` | `Id, Name, SBQQ__Type__c, SBQQ__Ordered__c, SBQQ__Status__c, SBQQ__Account__r.Name, SBQQ__Opportunity2__c, SBQQ__Opportunity2__r.Pricebook2Id, SBQQ__PricebookId__c, SBQQ__StartDate__c, SBQQ__ExpirationDate__c, SBQQ__SubscriptionTerm__c, SBQQ__PrimaryContact__c, SBQQ__PrimaryContact__r.Email/Phone/Fax, SBQQ__PaymentTerms__c, CurrencyIsoCode, SBQQ__Billing{Name,Street,City,State,PostalCode,Country}__c, SBQQ__Shipping{…}__c` | `Id IN (chunk quote ids)` |
| (b) | `SBQQ__QuoteLine__c` | `Id, SBQQ__Quote__c, SBQQ__Product__c, SBQQ__Product__r.Name, SBQQ__Product__r.SBQQ__SubscriptionType__c, SBQQ__Quantity__c, SBQQ__EffectiveQuantity__c, SBQQ__NetPrice__c, SBQQ__NetTotal__c, SBQQ__RegularPrice__c, SBQQ__Discount__c, SBQQ__SegmentIndex__c, SBQQ__RequiredBy__c, SBQQ__Bundle__c, SBQQ__StartDate__c, SBQQ__EndDate__c, SBQQ__EffectiveStartDate__c, SBQQ__EffectiveEndDate__c, SBQQ__SubscriptionTerm__c` | `SBQQ__Quote__c IN (…)` |
| (c) | `Quote` (RCA) | `Id, Legacy_Quote__c, IsMigrated__c` | `Legacy_Quote__c IN (…)` → `ALREADY_MIGRATED` |
| (d) | `Product2` | `Id, Name, Legacy_CPQ_Product__c` | `IsActive AND (Legacy_CPQ_Product__c IN (cpq product ids) OR Name IN (product names))` |
| (e) | `PricebookEntry` | `Id, Product2Id, Pricebook2Id, CurrencyIsoCode, ProductSellingModelId, IsActive` | `IsActive AND Product2Id IN (products from d)` |
| (f) | `ProductSellingModelOption` | `Product2Id, ProductSellingModelId, ProductSellingModel.SellingModelType, IsDefault` | `Product2Id IN (…)` |
| (g) | `Pricebook2` | `Id` | `IsStandard = true` |

## 2. Validate and transform (pure; no API calls)
- **Validate** (`validate_phase19`, the only quote path since D-150; the original basic rules are in [Phase 10](phases/Phase-10-Validate-Transform.md)):
  - every unordered quote type is accepted (D-100); an ordered quote fails first with `ALREADY_ORDERED`, as it migrates with its contract (D-156); multi-year MDQ, bundles, groups and attributes are supported ([Quote-Structure-Coverage](Quote-Structure-Coverage.md))
  - `NO_LINES`, `ALREADY_MIGRATED`; unsupported structures → `STRUCTURE_NOT_SUPPORTED`; totals that can't be rebuilt → `QUOTE_DATA_NOT_RECONCILABLE`; missing read/create access → `SOURCE_ACCESS_MISSING` / `TARGET_ACCESS_MISSING`
  - Draft amendment quotes take the Phase 34 path when `QUOTE_AMENDMENT_ENABLED` is on (`ALREADY_ORDERED`, `CONTRACT_NOT_MIGRATED`, `ASSET_NOT_FOUND`)
  - product match (legacy link → a unique name) → `PRODUCT_NOT_MAPPED`
  - pricebook (`SBQQ__PricebookId__c` → Opportunity → standard)
  - PBE for (RCA product, pricebook, currency, **default PSMO's PSM**) → `PBE_NOT_FOUND`
- **Transform:**

| RCA `Quote` (header) | From CPQ |
|---|---|
| `Legacy_Quote__c` (upsert key) | `Id` |
| `Name` | `Name`, or "Quote for <Account> - <Name>" when it starts with `Q-` (max 80) |
| `OpportunityId`, `Pricebook2Id`, `CurrencyIsoCode`, `Status`, `ExpirationDate` | Opportunity, resolved pricebook, currency, status, expiration date |
| `ContactId`, `Email`, `Phone`, `Fax` | Primary contact (+ its email/phone/fax) |
| `Payment_Term__c` | `SBQQ__PaymentTerms__c` |
| `Billing*`, `Shipping*` | `SBQQ__Billing*__c`, `SBQQ__Shipping*__c` (the org flow overwrites the address on create, D-4) |
| `Adjustment__c` | Not set since D-150: each line carries its CPQ price and the reprice checks every line against CPQ (`PRICE_DRIFT`) |
| `IsMigrated__c` / `Migration_Job__c` | `false` (Stage A) / job Id |

| RCA `QuoteLineItem` | From the CPQ line |
|---|---|
| `Legacy_Quote_Line__c` (upsert key), `Quote.Legacy_Quote__c` (link) | line `Id`, quote `Id` |
| `Product2Id`, `PricebookEntryId` | the matched RCA product, the resolved PBE (the selling model comes from the PBE) |
| `Quantity`, `UnitPrice`, `CPQ_Final_Price__c`, `CPQ_Discount__c` | Qty, NetPrice, NetTotal ÷ Qty, Discount (with the qty-0 fallback) |
| `StartDate` | EffectiveStartDate ?? StartDate |
| Subscriptions only: `BillingFrequency = Annual`, `PeriodBoundary = Anniversary`, `SubscriptionTerm`, `EndDate` | term = line ?? quote; EndDate = EffectiveEndDate ?? EndDate ?? **start + term − 1 day** (D-53) |
| never sent | `ProductSellingModelId` (read-only), standard `Discount` (D-2, D-6) |

## 3. Load: what is written to RCA (Bulk API 2.0 ingest jobs)
| Stage | Object / operation | Key | Rows | Outcome handling |
|---|---|---|---|---|
| **A** | `Quote` **upsert** | `Legacy_Quote__c` | valid quotes, `IsMigrated__c = false` | failed row → `SF_LOAD_ERROR` |
| **B** | `QuoteLineItem` **upsert** | `Legacy_Quote_Line__c` | lines of the quotes that loaded in A | any failed/unprocessed line → that quote fails |
| **C** | `Quote` **delete** (soft) | `Id` | quotes that failed B (their lines cascade) | delete failed → `COMPENSATION_FAILED` |
| **D** | `Quote` **update** | `Id` | fully loaded quotes, `IsMigrated__c = true` | → `Succeeded` |

## 4. Callback: what is written to the tracking objects (REST)
- **`Migration_Job__c`:**
  - `Status__c` per stage (Extracting → Validating → Transforming → Loading → Succeeded/Failed)
  - `Error_Code__c` / `Error_Message__c`, `RCA_Quote__c`
  - `Source_Line_Count__c` / `Migrated_Line_Count__c`, `Started_At__c` / `Completed_At__c`
  - `Worker_Trace_Id__c`, `Bulk_Job_Ids__c`, `Mapping_Snapshot__c`
- **`Migration_Batch__c`:** `In Progress` → `Completed` / `Completed With Errors` + `Completed_At__c`.

---

## 5. API inventory
### 5.1 Salesforce APIs called by the Python service
| # | Method | Path | Purpose | Code |
|---|---|---|---|---|
| S1 | POST | `https://login.salesforce.com/services/oauth2/token` (`grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer`, `assertion=<JWT>`) | Access token for the integration user | `sf/auth.py` `SalesforceAuth._login` |
| S2 | POST | `/services/data/v68.0/jobs/query` `{"operation":"query","query":…}` | Create a Bulk query job (extract a–g) | `sf/bulk.py` `query` |
| S3 | GET | `/services/data/v68.0/jobs/query/{jobId}` | Poll the query job state (backoff 2→30 s) | `bulk.py` `_wait` |
| S4 | GET | `/services/data/v68.0/jobs/query/{jobId}/results?maxRecords=50000[&locator=…]` (`Accept: text/csv`) | Result CSV pages, following `Sforce-Locator` | `bulk.py` `query` |
| S5 | POST | `/services/data/v68.0/jobs/ingest` `{"object","operation":upsert/update/delete,"externalIdFieldName","contentType":"CSV","lineEnding":"LF"}` | Create an ingest job (Stages A–D) | `bulk.py` `ingest` |
| S6 | PUT | `/services/data/v68.0/jobs/ingest/{jobId}/batches` (`Content-Type: text/csv`) | Upload the CSV | `bulk.py` `ingest` |
| S7 | PATCH | `/services/data/v68.0/jobs/ingest/{jobId}` `{"state":"UploadComplete"}` | Start processing | `bulk.py` `ingest` |
| S8 | GET | `/services/data/v68.0/jobs/ingest/{jobId}` | Poll the ingest job state | `bulk.py` `_wait` |
| S9 | GET | `/services/data/v68.0/jobs/ingest/{jobId}/successfulResults/` | `sf__Id`, `sf__Created` + columns | `bulk.py` `ingest` |
| S10 | GET | `/services/data/v68.0/jobs/ingest/{jobId}/failedResults/` | `sf__Error` + columns | `bulk.py` `ingest` |
| S11 | GET | `/services/data/v68.0/jobs/ingest/{jobId}/unprocessedrecords/` | Rows that were never processed | `bulk.py` `ingest` |
| S12 | PATCH | `/services/data/v68.0/composite/sobjects` `{"allOrNone":false,"records":[…]}` (≤ 200 per call) | Job/batch status callbacks | `sf/rest.py` `patch_records` |
| S13 | GET | `/services/data/v68.0/query?q=SELECT Status__c FROM Migration_Job__c WHERE Migration_Batch__c = …` | Batch completion check (tracking data only) | `sf/rest.py` `query` |

**Reprice (Phase 15, after each batch and via `POST /v1/reprices`):**

| # | Method | Path | Purpose | Code |
|---|---|---|---|---|
| S14 | POST | `/services/data/v68.0/connect/rev/sales-transaction/actions/place` `{"pricingPref":"Force","configurationPref":{"configurationMethod":"Skip",…},"graph":{… Quote, method PATCH, id …}}` | Reprice one migrated quote (pricing procedure + tax + save); success needs `isSuccess` | `sf/rca.py` `place_sales_transaction` ([Phase 14](phases/Phase-14-Reprice-Research.md) §3.1) |
| S15 | GET | `/services/data/v68.0/query?q=SELECT Id, Status, FinishedAt, FailedJobItems, Response FROM AsyncOperationTracker WHERE Id IN (…)` (≤ 200 ids) | **Async responses only**: poll the trackers until Completed / CompletedWithFailures / Failure (5 s, 600 s timeout). A sync success is final from the response; the Quote is never re-checked (D-90) | `migration/reprice.py` `fetch_trackers` |
| S16 | GET | `/services/data/v68.0/query?q=SELECT Id, Reprice_Status__c, RCA_Quote__c, RCA_Quote__r.OpportunityId, RCA_Quote__r.CalculationStatus FROM Migration_Job__c WHERE Status__c = 'Succeeded' AND …` | Select the jobs to reprice | `workers/tasks.py` `select_reprice_jobs` |

The job results (`Reprice_Status__c`, `Reprice_Error__c`, `Repriced_At__c`, `Reprice_Tracker_Id__c`) and the batch reprice fields (`Reprice_Status__c`, `Reprice_Started_At__c`, `Reprice_Completed_At__c`) are written with S12. Success rule: HTTP 2xx + `isSuccess: true` + empty `errorResponse` ([Phase 16](phases/Phase-16-Reprice-Status-E2E.md) §2.1).

### 5.2 APIs called by Salesforce
| # | Method | Path | Purpose | Code |
|---|---|---|---|---|
| P1 | POST | `<service>/oauth/token` (`grant_type=client_credentials` + `client_id`/`client_secret`, form or Basic) | Token for the callout (issued by the External Credential automatically) | External Credential `Migration_Service` → `app/api/main.py` |
| P2 | POST | `callout:Migration_Service/v1/migrations` → `<service>/v1/migrations` with Bearer | Dispatch a batch | `MigrationDispatchQueueable` |
| P4 | POST | `callout:Migration_Service/v1/reprices` → `<service>/v1/reprices` with Bearer, `{"batchId": <Reprice batch>, "onlyUnpriced": false}` | **Reprice Selected** (Phase 17): only 202 is success; otherwise the batch reprice is Completed With Errors and the jobs `DISPATCH_FAILED` | `MigrationRepriceQueueable` |

### 5.3 Python service endpoints
| # | Method | Path | Request | Responses |
|---|---|---|---|---|
| P0 | GET | `/healthz` | — | 200 `{"status":"ok"}` |
| P1 | POST | `/oauth/token` | form `grant_type=client_credentials`, `client_id`, `client_secret` (or `Authorization: Basic`) | 200 `{access_token, token_type: "Bearer", expires_in: 3600}`; 400 `unsupported_grant_type`; 401 `invalid_client` |
| P2 | POST | `/v1/migrations` | `Authorization: Bearer …`; `{"batchId","orgId","requestedBy","jobs":[{"jobId","cpqQuoteId","attempt"}]}` | **202** `{requestId, accepted}`; **409** `{requestId: <original>, accepted: 0}` for a repeated `batchId`; 401; 422 schema error |
| P3 | POST | `/v1/reprices` (Phase 15) | `Authorization: Bearer …`; `{"batchId"?, "jobIds"?: [≤ 2000], "onlyUnpriced": true}` | **202** `{requestId, accepted}`; **409** while the same target is being repriced; 401; 422 (no target / bad Id) |
| P5 | GET, POST, DELETE | `/v1/mappings…` (Phase 36) | `Authorization: Bearer …`; Review Mapping and custom field mappings | see [Phase 36 §8](phases/Phase-36-Mapping-Review-And-Custom-Mappings.md#8-service-endpoints) |

### 5.4 Admin / setup APIs (scripts, run as the admin)
| # | Method | Path | Purpose | Script |
|---|---|---|---|---|
| A1 | POST (or PUT) | `/services/data/v68.0/named-credentials/credential` `{externalCredential:"Migration_Service", principalName:"MigrationService", principalType:"NamedPrincipal", authenticationProtocol:"Oauth", authenticationProtocolVariant:"ClientCredentialsClientSecret", credentials:{clientId, clientSecret(encrypted)}}` | Store the service client id/secret on the principal | `scripts/phase8/Set-ServicePrincipal.ps1` (via `sf api request rest`) |
| A2 | Metadata deploy | `NamedCredential` / `ExternalCredential` `Migration_Service` | Point Salesforce at the current service URL | `scripts/phase8/Set-ServiceEndpoint.ps1` |
| A3 | Apex (`@AuraEnabled`) | `MigrationConsoleController.getQuotes / getFilterOptions / startMigration / startReprice / getBatchStatus / retryFailed / deleteMigratedQuote` | Called by the LWC (and the test scripts) | `force-app/main/default/classes/` |

A Postman collection built from these endpoints is in the backlog (B13).
