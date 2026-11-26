# Project Summary: what we built, and what we kept for the future

**Goal (spec):** an admin selects legacy **Salesforce CPQ quotes** in a Lightning console. A Python service migrates them, using **Bulk API 2.0**, into native **Revenue Cloud (RCA) `Quote` + `QuoteLineItem`** records, with full tracking in Salesforce.

**Status (2026-11-25):**
- Phases 0–12 are done as a **basic, working, positive-flow version**, verified end to end in the `cpq2rca` org (see [Phase 12](phases/Phase-12-E2E-Acceptance.md)).
- Phase 13 (Docker / cloud hosting) is built and tested locally and in GitHub Actions (green). It is **parked on branch `phase13-docker-hosting`**: the hosting decision is deferred (D-73), and `main` keeps the local service + tunnel.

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
| 13 | Docker image + compose (one container, cloud-neutral), key from an env var or a mounted file, CI build/smoke test, platform checklist. Local and CI tests pass; the host and the cut-over are pending | [Phase-13](phases/Phase-13-Docker-Cloud-Hosting.md) |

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
| B2 | Console **filters** (CPQ status, account picker, Pending/Migrated/All) | Basic LWC (D-44) | LWC only; the Apex already accepts the filters |
| B3 | **Delete migrated quote** button + confirm modal in the LWC | Basic LWC (D-44) | LWC only; the Apex `deleteMigratedQuote` exists and is tested |
| B4 | **Jest** tests for the LWC | Node.js is not installed (D-45) | `lwc/migrationConsole/__tests__/` |
| B5 | **Celery + Redis** worker, `acks_late`, `max_retries=3` | No Docker/Redis; BackgroundTasks instead (D-47) | `workers/tasks.py`: `run_batch` / `migrate_chunk` are plain functions, ready to wrap |
| B6 | ~~Docker / docker-compose~~ **built in Phase 13** as one container (D-68). Still open: the worker + redis services, which come with B5 | No local Docker (D-52), so the image is tested in GitHub Actions (D-72) | `migration-service/Dockerfile`, `docker-compose.yml` |
| B7 | **Retries** for transient errors (5xx, 429, `REQUEST_LIMIT_EXCEEDED`) via tenacity | Basic (D-50) | `sf/auth.py` `SalesforceClient.request`, `sf/bulk.py` |
| B8 | Concurrent extract queries | Basic (D-58) | `migration/extract.py` |
| B9 | `Sforce-Limit-Info` logging, structlog, no-PII log review | Basic (D-50) | `sf/auth.py`, logging setup |
| B10 | Bulk uploads over 100 MB split into several jobs | Not needed at this volume | `sf/bulk.py` `ingest` |
| B11 | respx-mocked unit tests for bulk/extract/load; ≥ 85 % coverage; ruff + mypy | Basic (D-50) | `migration-service/tests/` |
| B12 | ~~500-quote volume run~~ **done** (D-67: 500/500 in 200 s). Still open: the **kill-a-worker** recovery test | There is no separate worker (D-47) | Needs Celery (B5) |
| B13 | **Postman collection** for the Salesforce Bulk/REST APIs and the service | Your decision: skip for now (D-65) | See [Data-Flow-and-APIs.md](Data-Flow-and-APIs.md): every endpoint is listed there, ready to turn into requests |
| B14 | **Stable hosting** for the service (fixed URL, TLS) instead of the Cloudflare quick tunnel. **Prepared in Phase 13:** the image, a platform checklist and the cut-over steps | Hosting decision deferred (D-73) | [Phase-13 §5–6, §10](phases/Phase-13-Docker-Cloud-Hosting.md) (options, GitHub Actions deploy jobs, E2E + rollback); then run `Set-ServiceEndpoint.ps1` once with the fixed URL |
| B15 | **Rotate the ECA consumer secret** (it was pasted into `config.py` once) | Your action | Setup → External Client App Manager → Migration Integration (D-56) |
| B16 | 409 ("batch already accepted") treated as success | Spec literal: only 202 is success (D-41) | `MigrationDispatchQueueable` |
| B17 | The old batch is left empty (0 jobs) after `retryFailed` | Accepted (D-43) | Controller |
| B18 | Cosmetic: the MULTI_YEAR message says "Segment index 2.0" | Cosmetic | `validate.py` |
| B19 | The org flow overwrites the migrated billing/shipping address with the Opportunity Account's | Accepted (D-4) | Flow `RLM_Update_Quote_Billing_Info_From_Opportunity_Account` |
| B20 | Phase-2 scope from the spec: bundles, attributes, MDQ/ramps, amendments/renewals, Orders/Contracts/Assets, repricing, Platform Event push to the LWC | Out of scope for v1 (spec §13) | — |
