# Project Summary: what we built, and what we kept for the future

**Goal (spec):** an admin selects legacy **Salesforce CPQ quotes** in a Lightning console. A Python service migrates them, using **Bulk API 2.0**, into native **Revenue Cloud (RCA) `Quote` + `QuoteLineItem`** records, with full tracking in Salesforce.

**Status (2026-11-25):** all 13 phases are done as a **basic, working, positive-flow version**, verified end to end in the `cpq2rca` org (see [Phase 12](phases/Phase-12-E2E-Acceptance.md)).

**Update (2026-11-26), Phases 14–16 (reprice):**
- Migrated quotes are now **repriced in RCA automatically** after each batch (Place Sales Transaction), so they no longer show the "Refresh" banner.
- The console shows the reprice status and progress.
- **End to end from Migrate Selected: 500 quotes migrated + repriced in 8 min 49 s** (MB-00023, [Phase 16](phases/Phase-16-Reprice-Status-E2E.md)).

**Parked work (2026-11-26):** Phase 13, *Docker / cloud hosting*, is built and CI-tested on the branch **`phase13-docker-hosting`**, but **not merged**, because the hosting decision is deferred. `main` keeps the local service + Cloudflare quick tunnel. The full write-up, with the hosting options, the GitHub Actions deploy plan, the E2E test and the rollback, is in `docs/phases/Phase-13-Docker-Cloud-Hosting.md` on that branch.

## 1. What we built
| Phase | What | Doc |
|---|---|---|
| 0 | Org analysis, gates, Bulk API spikes; decided how the selling model, PBE, currency and re-upsert behave | [Phase-00](phases/Phase-00-Org-Readiness.md) |
| 1 | 8 custom fields: upsert keys `Legacy_Quote__c` / `Legacy_Quote_Line__c`, `IsMigrated__c`, CPQ price fields, `Legacy_CPQ_Product__c` | [Phase-01](phases/Phase-01-Custom-Fields.md) |
| 2 | Tracking objects `Migration_Batch__c` / `Migration_Job__c` (roll-ups, reparentable master-detail) | [Phase-02](phases/Phase-02-Tracking-Objects.md) |
| 3 | Permission sets, integration user, **JWT** External Client App, Named Credential / External Credential | [Phase-03](phases/Phase-03-Security-Integration.md) |
| 4 | MIGTEST test data: products, selling models, PBEs, Q1–Q5 priced by the CPQ calculator, scoped validation rule | [Phase-04](phases/Phase-04-Test-Data.md) |
| 5 | Apex `MigrationConsoleController` (5 methods, basic) | [Phase-05](phases/Phase-05-Apex-Controller.md) |
| 6 | Apex `MigrationDispatchQueueable` (callout to the service) | [Phase-06](phases/Phase-06-Dispatch-Queueable.md) |
| 7 | LWC `migrationConsole` on the App Page "Migration Console" | [Phase-07](phases/Phase-07-LWC-Console.md) |
| 8 | Python gateway (FastAPI): `/healthz`, `/oauth/token`, `/v1/migrations` (202/409); Cloudflare tunnel so Salesforce can reach it | [Phase-08](phases/Phase-08-Python-Gateway.md) |
| 9 | Python Salesforce clients: JWT auth, Bulk API 2.0 query/ingest, REST collections | [Phase-09](phases/Phase-09-Salesforce-Clients.md) |
| 10 | Validate (spec §2 + mapping) and transform (spec §6), pure functions | [Phase-10](phases/Phase-10-Validate-Transform.md) |
| 11 | Pipeline: extract → validate → transform → load A–D (with compensation) → status callback | [Phase-11](phases/Phase-11-Pipeline.md) |
| 12 | End-to-end acceptance; 25-quote volume run; documentation | [Phase-12](phases/Phase-12-E2E-Acceptance.md) |
| 14 | Reprice research: why migrated quotes show the "Refresh" banner, every reprice API, org tests of Place Sales Transaction, Python design proposal | [Phase-14](phases/Phase-14-Reprice-Research.md) |
| 15 | Reprice implementation: Place Sales Transaction after each batch (automatic) and via `POST /v1/reprices`; 3 job tracking fields | [Phase-15](phases/Phase-15-Reprice-Implementation.md) |
| 16 | Reprice status + progress in the console, success from the API response (sync, plus async via tracker), end to end from Migrate Selected: 500 quotes in 8 min 49 s | [Phase-16](phases/Phase-16-Reprice-Status-E2E.md) |
| 17 | **Reprice Selected** button (a Reprice batch, all-or-nothing check) and Migration / Reprice Status filters with the real picklist values | [Phase-17](phases/Phase-17-Reprice-Button.md) |

Cross-cutting docs:
- [Connectivity-and-Auth.md](Connectivity-and-Auth.md)
- [Data-Flow-and-APIs.md](Data-Flow-and-APIs.md)
- [How-To.md](How-To.md)
- [DECISIONS.md](DECISIONS.md) (every decision and finding, D-1 onwards)
- the original spec [RCA_Python_Migration_Build_Prompt.md](RCA_Python_Migration_Build_Prompt.md)
- the tracker [RCA_Migration_Phased_Plan.md](RCA_Migration_Phased_Plan.md)

## 2. Proven behaviour
- Q1 migrates with the exact spec §6.3 values. The RCA selling model is taken from the default PSMO's price book entry, and a missing end date is derived from the term.
- The expected failures work: `PRODUCT_NOT_MAPPED`, `ALREADY_ORDERED`, `MULTI_YEAR`, and `SF_LOAD_ERROR` with **compensation** (the half-loaded quote is deleted).
- **No duplicates:**
  - re-runs are rejected
  - delete → re-migrate creates exactly 1 quote
  - 25 quotes in 3 chunks produced 0 duplicate keys
- **Volume:** 500 quotes / 1000 lines in one batch (3 chunks of 200 / 200 / 100) → 500/500 Succeeded in **200 s** (~150 quotes/min), 0 duplicates (D-67)
- **Service down** → `Dispatch Failed` → **Retry** works once the service is back.
- Least-privilege integration user: no Hard Delete, no Modify/View All Data, CPQ is read-only.

## 3. Skipped / kept for the future (backlog)
| # | Item | Why skipped now | Where it plugs in |
|---|---|---|---|
| B1 | **Eligibility service** (spec §2 in the console: block Q3/Q4 from selection, with a reason) | Your decision: keep it basic (D-39) | `MigrationConsoleController.getQuotes` / `startMigration`; the worker already has the same rules in `validate.py` |
| B2 | Console **filters**: Migration Status and Reprice Status are **done in Phase 17**; still open: CPQ status and an account picker | Basic LWC (D-44) | LWC only; the Apex already accepts the filters |
| B3 | **Delete migrated quote** button + confirm modal in the LWC | Basic LWC (D-44) | LWC only; the Apex `deleteMigratedQuote` exists and is tested |
| B4 | **Jest** tests for the LWC | Node.js is not installed (D-45) | `lwc/migrationConsole/__tests__/` |
| B5 | **Celery + Redis** worker, `acks_late`, `max_retries=3` | No Docker/Redis; BackgroundTasks instead (D-47) | `workers/tasks.py`: `run_batch` / `migrate_chunk` are plain functions, ready to wrap |
| B6 | **Docker / docker-compose** (api, worker, redis). A one-container version is built and CI-tested on branch `phase13-docker-hosting` (parked, not merged) | No local Docker (D-52); the hosting decision is deferred | `migration-service/` (on the branch: `Dockerfile`, `docker-compose.yml`, `.github/workflows/container.yml`) |
| B7 | **Retries** for transient errors (5xx, 429, `REQUEST_LIMIT_EXCEEDED`) via tenacity | Basic (D-50) | `sf/auth.py` `SalesforceClient.request`, `sf/bulk.py` |
| B8 | Concurrent extract queries | Basic (D-58) | `migration/extract.py` |
| B9 | `Sforce-Limit-Info` logging, structlog, no-PII log review | Basic (D-50) | `sf/auth.py`, logging setup |
| B10 | Bulk uploads over 100 MB split into several jobs | Not needed at this volume | `sf/bulk.py` `ingest` |
| B11 | respx-mocked unit tests for bulk/extract/load; ≥ 85 % coverage; ruff + mypy | Basic (D-50) | `migration-service/tests/` |
| B12 | ~~500-quote volume run~~ **done** (D-67: 500/500 in 200 s). Still open: the **kill-a-worker** recovery test | There is no separate worker (D-47) | Needs Celery (B5) |
| B13 | **Postman collection** for the Salesforce Bulk/REST APIs and the service | Your decision: skip for now (D-65) | See [Data-Flow-and-APIs.md](Data-Flow-and-APIs.md): every endpoint is listed there, ready to turn into requests |
| B14 | **Stable hosting** for the service (fixed URL, TLS, process manager) instead of the Cloudflare quick tunnel | Local only for now (D-55). Hosting decision deferred (2026-11-26) | Options and deploy plan: Phase 13 doc on branch `phase13-docker-hosting`. Then run `Set-ServiceEndpoint.ps1` once with the fixed URL |
| B15 | **Rotate the ECA consumer secret** (it was pasted into `config.py` once) | Your action | Setup → External Client App Manager → Migration Integration (D-56) |
| B16 | 409 ("batch already accepted") treated as success | Spec literal: only 202 is success (D-41) | `MigrationDispatchQueueable` |
| B17 | The old batch is left empty (0 jobs) after `retryFailed` | Accepted (D-43) | Controller |
| B18 | Cosmetic: the MULTI_YEAR message says "Segment index 2.0" | Cosmetic | `validate.py` |
| B19 | The org flow overwrites the migrated billing/shipping address with the Opportunity Account's | Accepted (D-4) | Flow `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` |
| B20 | Phase-2 scope from the spec: bundles, attributes, MDQ/ramps, amendments/renewals, Orders/Contracts/Assets, Platform Event push to the LWC (repricing moved to B21). **Contracts / Orders / Assets in progress** as Phases 22–30 (D-110…D-118); quote bundles/attributes/ramps done in Phases 19–20 | Out of scope for v1 (spec §13) | [Phase 22 design](phases/Phase-22-Contract-Migration-Design.md) |
| B21 | ~~Reprice migrated quotes~~ **done in Phases 15–17** (automatic after each batch, batch status + progress in the console, **Reprice Selected** button). Still open: a live test of the async path on an org with large-transaction pricing | Phase 15 basic version | `app/sf/rca.py`, `app/migration/reprice.py`, `workers/tasks.py` |
| B22 | Product Discovery / Decision Tables for the migrated products, so a reprice can run with configuration validation on | `configurationMethod = Skip` for now (D-78) | Org setup (Decision Tables refresh, catalog) |
| B24 | **Proper logging**: a structured, rotated Python log, and Salesforce-side logging (a log object or batch log) | Deferred by you (2026-11-26) | `app/core/logging.py`; a new object or batch field |
| B23 | Optional: `CPQ_Final_Price__c` as a context attribute + a pricing-procedure step (your approach) | Not needed today: the CPQ price is kept by a Force reprice (D-77) | `RLM_SalesTransactionContext`, a new version of `RLM_DefaultPricingProcedure` |
| B25 | Contract **preview-only** mode (read-only discovery job, scope shown before Migrate) | No separate preview (D-115) | `ContractMigrationController`, `/v1/contract-migrations` `mode=PREVIEW` |
| B26 | Contract **volume / concurrency** test (many contracts per batch, locks on shared source records) | First release first | `workers/contract_tasks.py` |
| B27 | **Opportunity-contracted** contracts and approved synthetic initial orders (v4 F06/F07) | This org contracts from orders | `app/contracts/discovery` |
| B28 | **Durable work queue** for contract jobs (lease, heartbeat, recovery scan) | BackgroundTasks + SQLite kept (D-47); journal covers recovery | With B5 |
| B29 | Contracts that **originate from a renewal**, and **evergreen** contracts | `RENEWAL_ORIGIN_NOT_SUPPORTED` / `EVERGREEN_NOT_SUPPORTED` in the first release (D-116) | `app/contracts/validate` |
| B30 | ~~Contract **MDQ / ramps**~~ **done in Phase 31** for annual MDQ and several series (D-140…D-143) | — | [Phase 31](phases/Phase-31-MDQ-Ramp-Design.md) |
| B33 | ~~**Ramped bundles** in contract migration via the RCA quote route~~ **migrated flattened since [Phase 42](phases/Phase-42-Ramps-And-Bundles.md) (D-185); ramping the whole bundle is open there**; the quote route would keep the bundle links | A bundle parent can't carry ramp fields on a direct order (D-143); `plan.py` already builds the per-year shape | `app/contracts/` + `app/sf/rca.py` |
| B31 | **Shared-order** split with an accounting allocation | `SHARED_ORDER` blocks (v4 §6.2) | `app/contracts/scope` |
| B32 | Link already migrated RCA quotes / a historical quote archive to migrated contract orders | Optional lineage (v4 §3) | — |
| B34 | Product migration **"enable the existing CPQ Product2 for RCA"** (in place) | D1 creates new products only (D-190); the in-place strategy needs a spike first (a second entry with a selling model beside CPQ's own, `Type` on an existing product, CPQ quoting on it) | [Phase 43](phases/Phase-43-Product-Migration-D1.md) `app/products/`, the disabled option on the configuration page |
