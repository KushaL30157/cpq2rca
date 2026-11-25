# Phase 8: Python Gateway (basic)

| | |
|---|---|
| **Status** | ✅ Done (2026-11-24): **basic, positive flow only** |
| **Code** | [migration-service/](../../migration-service/) ([README](../../migration-service/README.md)) |
| **Runtime** | Python 3.12.10 (installed per user with winget), venv `migration-service/.venv` |
| **Decisions** | D-47, D-48, D-50, D-51 in [DECISIONS.md](../DECISIONS.md) |

## 1. What was built
- **`GET /healthz`**: returns 200.
- **`POST /oauth/token`**: OAuth 2.0 Client Credentials (D-24/D-51). It checks the client id/secret from `.env` and returns a 1-hour HS256 JWT. Salesforce's External Credential `Migration_Service` will use it, once the service is reachable (Phase 11/12).
- **`POST /v1/migrations`**: needs `Authorization: Bearer`. It validates the spec §5.1 body and returns **202** `{requestId, accepted}`.
  - A repeated `batchId` returns **409** with the **original** `requestId`. This is stored in SQLite `data/requests.db` (D-48).
  - There are no Salesforce calls in the request path.
- **Background work:** FastAPI `BackgroundTasks` → `run_batch` splits the jobs into chunks of `CHUNK_SIZE` (200) → `migrate_chunk`. That is a **stub that only logs** until Phases 10–11 (D-47). Both are plain functions, so they can become Celery tasks later.
- **Config:** `.env` (gitignored; the two service secrets are generated randomly). [.env.example](../../migration-service/.env.example) documents every key.

## 2. Deliberately not built yet (basic version, D-50)
- Celery and Redis
- `docker-compose.yml` / `Dockerfile` (Docker is deferred: virtualization is off and there is no admin)
- negative and edge-case tests
- ruff, mypy and coverage gates
- structlog and tenacity
- a latency benchmark

## 3. Tests (positive flow)
| Test | Result |
|---|---|
| `pytest` (`tests/test_api.py`): healthz; POST 202 then a repeat → 409 with the same requestId; no token → 401 | **3 passed** |
| Manual: `uvicorn` on :8000 → `GET /healthz` | `{"status":"ok"}` |
| Manual: `POST /oauth/token` | Token issued, `expires_in=3600` |
| Manual: `POST /v1/migrations` (1 job) | **202** `{"requestId":"257d83e1-…","accepted":1}` |
| Manual: the same POST again | **409** |
| Server log | `batch a1MMANUAL0000001AA … 1 jobs in 1 chunk(s)` → `chunk …-1: 1 job(s) received (pipeline not implemented yet)` |

## 4. Reachable from Salesforce (added 2026-11-24; D-55, D-56)
A basic setup: a free **Cloudflare quick tunnel** in front of the local uvicorn.

| Step | Command | Result 2026-11-24 |
|---|---|---|
| 1. Start the service + tunnel | `powershell -ExecutionPolicy Bypass -File scripts\phase8\Start-LocalService.ps1` | uvicorn on 127.0.0.1:8000; tunnel `https://translation-administration-ordinary-muslim.trycloudflare.com`; public `/healthz` → `{"status":"ok"}` |
| 2. Point Salesforce at the tunnel | `scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl <tunnel url>` | Named Credential URL + External Credential token URL updated; deploy `0AfdN00000KPPvlSAH` |
| 3. Store the client id/secret on principal `MigrationService` | `scripts\phase8\Set-ServicePrincipal.ps1` (reads `.env`; Connect API through `sf api request rest`) | `POST ok` (secret encrypted in Salesforce, never printed) |
| 4. Real dispatch | `sf apex run --file scripts/apex/phase6_manual_dispatch.apex --target-org cpq2rca` | Batch MB-00009 **Submitted**, `Service_Request_Id__c = 766d2189-…`, response `202 {"requestId":…,"accepted":1}`. Service log: `token issued to migration-console` → `accepted batch …` → `1 jobs in 1 chunk(s)` |
| 5. Stop | `scripts\phase8\Stop-LocalService.ps1` | — |

**Important:**
- The quick-tunnel URL **changes on every start**, so re-run step 2 after each `Start-LocalService`. Steps 3+ are needed only when the secret changes.
- While the tunnel is down, the console shows *Dispatch Failed* again.
- The test batch MB-00009 was deleted afterwards. Its job stays `Queued`, because the pipeline is still a stub, and that would block Q1.

**Fixed while setting it up:**
- `.env` had been overwritten with the `.env.example` placeholders (empty secrets, `<you>` paths). It was rebuilt with new random secrets.
- The client id/secret you entered in `config.py` were the `Migration_Integration` ECA consumer key/secret. They were removed from source (D-56). **If `config.py` was shared anywhere, rotate that ECA consumer secret** (Setup → External Client App Manager → Migration Integration).
- `/oauth/token` now also accepts HTTP Basic client authentication.
- The Connect API call needed `authenticationProtocolVariant`. `sf org display` masks the access token, so the script uses `sf api request rest` (D-57).

## 5. How to run
See the [README](../../migration-service/README.md):
- `python -m uvicorn app.api.main:app --port 8000`
- `python -m pytest`
