# CPQ → Revenue Cloud (RCA) Quote Migration

This project migrates legacy **Salesforce CPQ quotes** (`SBQQ__Quote__c` / `SBQQ__QuoteLine__c`) into native **Revenue Cloud `Quote` + `QuoteLineItem`** records:
- An admin selects quotes in a Lightning **Migration Console**.
- A **Python service** does the work with **Bulk API 2.0**.
- Every quote is tracked in Salesforce (batch → job → RCA quote → Bulk job ids → mapping snapshot).

**Status:** basic, working version, verified end to end in the org **`cpq2rca`** (2026-11-25).

**Update (2026-11-26):** migrated quotes are now **repriced in RCA** automatically after each batch, with the reprice status shown in the console. 500 quotes take 8 min 49 s end to end ([Phase 16](docs/phases/Phase-16-Reprice-Status-E2E.md)).

See [docs/Project-Summary.md](docs/Project-Summary.md) for what was built and what is kept for the future.

## Architecture
```mermaid
flowchart LR
  LWC["LWC Migration Console"] --> CTRL["Apex MigrationConsoleController"]
  CTRL -->|"Batch + Jobs"| TRK[("Migration_Batch__c / Migration_Job__c")]
  CTRL --> QB["MigrationDispatchQueueable"]
  QB -->|"Named Credential (OAuth Client Credentials)"| TUN["Cloudflare tunnel"]
  TUN --> API["Python FastAPI /v1/migrations (202)"]
  API --> PIPE["extract -> validate -> transform -> load A-D -> callback -> reprice (Phase 15)"]
  PIPE -->|"JWT Bearer, Bulk API 2.0 + REST"| ORG[("cpq2rca: CPQ (read) / RCA Quote+QLI (write) / tracking")]
```
- Details on both auth directions: [docs/Connectivity-and-Auth.md](docs/Connectivity-and-Auth.md).
- Data movement and every API: [docs/Data-Flow-and-APIs.md](docs/Data-Flow-and-APIs.md).

## Repository layout
| Path | Content |
|---|---|
| `force-app/main/default/` | Salesforce metadata: fields, tracking objects, permission sets, External Client App, Named/External Credential, Apex, LWC, App Page |
| `migration-service/` | Python 3.12 service: FastAPI gateway, Salesforce clients, migration pipeline ([README](migration-service/README.md)) |
| `scripts/apex/` | Seed, verify, cleanup and end-to-end scripts (phase-prefixed) |
| `scripts/phase3/`, `scripts/phase8/`, `scripts/jwt/` | Integration-user checks, service/tunnel start-stop, endpoint/credential setup, JWT key generation |
| `scripts/spike/phase0/` | Bulk API spike inputs and evidence |
| `docs/` | All documentation (below) |

## Quick start
**Prerequisites:**
- Salesforce CLI, authorized to the alias `cpq2rca`
- Python 3.12
- `cloudflared`
- the JWT key in `%USERPROFILE%\.cpq2rca\jwt\`

```powershell
# 1. Python service (once)
cd migration-service; py -3.12 -m venv .venv; .\.venv\Scripts\python -m pip install -r requirements.txt; cd ..
#    .env must exist (see migration-service/.env.example); never commit it

# 2. Start the service + tunnel, and point Salesforce at it
powershell -ExecutionPolicy Bypass -File scripts\phase8\Start-LocalService.ps1
powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl <printed url>

# 3. Migrate: App Launcher -> "Migration Console" -> select quotes -> Migrate Selected (migrates, then reprices)
#    Reprice only: filter (Migration Status = Succeeded) -> select -> Reprice Selected
```
Deploying the metadata: `sf project deploy start --source-dir force-app --target-org cpq2rca`.

**Docker / cloud hosting** is parked on the branch `phase13-docker-hosting` (built, CI-tested, not merged; the hosting decision is deferred). Until then, the tunnel above is how Salesforce reaches the service.

More use cases (retry, delete and re-migrate, product mapping, re-seeding, tests, troubleshooting): **[docs/How-To.md](docs/How-To.md)**.

## Documentation
| Doc | Purpose |
|---|---|
| [docs/Project-Summary.md](docs/Project-Summary.md) | What was built per phase, and the **backlog** of skipped items |
| [docs/Connectivity-and-Auth.md](docs/Connectivity-and-Auth.md) | Salesforce → Python (Named Credential, Client Credentials, tunnel) and Python → Salesforce (JWT Bearer, integration user) |
| [docs/Data-Flow-and-APIs.md](docs/Data-Flow-and-APIs.md) | Extract queries, mapping, load stages, callbacks, and **every REST / Bulk API used** |
| [docs/How-To.md](docs/How-To.md) | Step-by-step use cases |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log D-1… (every deviation and finding) |
| [docs/RCA_Migration_Phased_Plan.md](docs/RCA_Migration_Phased_Plan.md) | 13-phase plan and tracker |
| [docs/phases/](docs/phases/) | Phase documentation (0–12, 14–19). Phases 14–17 cover reprice research, implementation, end-to-end evidence, and the **Reprice Selected** button |
| [Phase 18 research](docs/phases/Phase-18-Complex-Quote-Research.md) | How CPQ and Revenue Cloud represent complex quotes, field mappings, and decisions for review before design |
| [Phase 19 design](docs/phases/Phase-19-Quote-Migration-Design.md) | Opt-in Python quote migration, field inventory, test fixtures, and reprice reconciliation |
| [Phase 20 design](docs/phases/Phase-20-Ramped-Bundle-Design.md) | Annual bundles with ramped children, parent price allocation, and native RCA group ramps |
| [Phase 41 operations guide](docs/phases/Phase-41-Operations-Guide.md) | **Org automation control:** switching validation rules, triggers and flows off around migration batches and back on from a snapshot. Everyday steps and what to do in every failure. Design: [Phase 41](docs/phases/Phase-41-Automation-Control-Design.md); manual restore: [runbook](docs/phases/Phase-41-Restore-Runbook.md) |
| [Phase 42](docs/phases/Phase-42-Ramps-And-Bundles.md) | **Ramps and bundles for the demo:** real CPQ MDQ ramps in the showcase quotes, ramp contract + amendment (TC-11), ramped bundles migrated flattened (TC-10), editable bundle components on migrated quotes, and the open whole-bundle ramp item |
| [Quote structure coverage](docs/Quote-Structure-Coverage.md) | Which CPQ quote structures migrate, which are held by rule, and which are not yet covered; test quotes and next-phase candidates |
| [docs/RCA_Python_Migration_Build_Prompt.md](docs/RCA_Python_Migration_Build_Prompt.md) | The original specification |

## Ground rules
- The **only** target org is `cpq2rca` (`00DdN000012SXAg`). `tvrlmsales` is a different org and must never be changed.
- CPQ data is **read only**; only RCA Quote/QLI and the tracking objects are written.
- Secrets live in `migration-service/.env` and `%USERPROFILE%\.cpq2rca\jwt\`, never in source code.
