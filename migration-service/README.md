# CPQ → RCA Migration Service (basic version)

A FastAPI service. It receives migration batches from Salesforce and runs the pipeline: **extract** (Bulk API 2.0 queries) → **validate** → **transform** → **load** (Bulk ingest stages A–D, with compensation) → **callback** (job/batch status in Salesforce).

**Basic, positive-flow version** (DECISIONS D-47…D-61): a FastAPI background task instead of Celery/Redis, no retries yet. Since Phase 13 it also runs as **one Docker container** (D-68…D-72). See [../docs/Project-Summary.md](../docs/Project-Summary.md) for the backlog.

## Setup (Windows, Python 3.12)
```powershell
cd migration-service
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { copy .env.example .env }   # ONLY if .env is missing; then fill in the values
# All real values and secrets live in .env. The defaults in app/core/config.py are placeholders, and .env overrides them.
```

## Run
**Locally only:**
```powershell
.\.venv\Scripts\python -m uvicorn app.api.main:app --port 8000
```

**Reachable from Salesforce** (Cloudflare quick tunnel, D-55; run from the repo root):
```powershell
powershell -ExecutionPolicy Bypass -File scripts\phase8\Start-LocalService.ps1                   # uvicorn + tunnel; prints the URL
powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl <url>   # after EVERY start (the URL changes)
powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServicePrincipal.ps1                 # only when the client secret changes
powershell -ExecutionPolicy Bypass -File scripts\phase8\Restart-LocalApi.ps1                     # after a code change (keeps the tunnel)
powershell -ExecutionPolicy Bypass -File scripts\phase8\Stop-LocalService.ps1
```

**With Docker** (Phase 13; on a machine that has Docker):
```bash
CPQ2RCA_JWT_DIR=/path/to/jwt docker compose up -d --build    # one container on :8000; key + consumer key mounted as secrets
```
- Configuration comes from environment variables. The key can also be given as PEM text in `SF_PRIVATE_KEY`.
- `/app/data` must be a persistent volume (the compose file has one).
- Run exactly 1 replica. Salesforce needs HTTPS and a fixed URL in front of the container.
- See [Phase 13](../docs/phases/Phase-13-Docker-Cloud-Hosting.md).

| Endpoint | Purpose |
|---|---|
| `GET /healthz` | 200 `{"status":"ok"}` |
| `POST /oauth/token` | Client Credentials (form fields or HTTP Basic). Returns a 1-hour bearer token; Salesforce's External Credential calls it |
| `POST /v1/migrations` | Bearer required; spec §5.1 body. Returns **202** `{requestId, accepted}`; a repeated `batchId` returns **409** with the original `requestId`. The pipeline runs in the background |

## Test
```powershell
.\.venv\Scripts\python -m pytest                                  # offline: gateway, key loading, validate, transform (never calls the org)
.\.venv\Scripts\python -m pytest -m live -o addopts=""            # live, against cpq2rca as the integration user
```

## Layout
| Path | Purpose |
|---|---|
| `app/api/` | FastAPI app, schemas, SQLite idempotency store (`data/requests.db`) |
| `app/core/config.py` | Settings (from `.env`) |
| `app/workers/tasks.py` | `run_batch` (chunks of `CHUNK_SIZE`) → `migrate_chunk` (the whole pipeline, with status updates at each stage) |
| `app/migration/extract.py` | The 7 Bulk queries (a)–(g) → rows + `Catalog` |
| `app/migration/validate.py`, `catalog.py`, `values.py`, `codes.py` | Spec §2 rules + §6.1 mapping (pure) |
| `app/migration/transform.py` | Spec §6.2/§6.3 → Quote/QLI CSV rows + snapshot (pure) |
| `app/migration/load.py` | Bulk ingest stages A (upsert Quote), B (upsert QLI), C (compensating delete), D (`IsMigrated__c = true`) |
| `app/migration/status.py` | Job/batch status callbacks (sObject Collections PATCH) |
| `app/sf/auth.py` | JWT Bearer login as the integration user; `SalesforceClient` (re-logs in once on 401) |
| `app/sf/bulk.py` | Bulk API 2.0 `query()` / `ingest()` |
| `app/sf/rest.py` | `query()` (tracking data) and `patch_records()` (sObject Collections) |
| `data/` | Runtime files (gitignored): logs, tunnel URL, pids, idempotency DB. In the image: `/app/data` (`DATA_DIR`), a volume |
| `Dockerfile`, `.dockerignore`, `docker-compose.yml` | One-container image and compose file (Phase 13). The CI build/smoke test is in `../.github/workflows/container.yml` |

APIs and data flow: [../docs/Data-Flow-and-APIs.md](../docs/Data-Flow-and-APIs.md). Auth: [../docs/Connectivity-and-Auth.md](../docs/Connectivity-and-Auth.md).
