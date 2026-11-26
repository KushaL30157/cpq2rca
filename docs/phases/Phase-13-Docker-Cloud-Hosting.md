# Phase 13: Run the service in Docker / the cloud (basic)

| | |
|---|---|
| **Status** | ⏸ **Parked on branch `phase13-docker-hosting`** (not merged into `main`; 2026-11-26). Built; tested locally (2026-11-25) and in GitHub Actions (2026-11-26, green). **The hosting decision is deferred** (D-73, §10). Pending: a host, the cut-over to a fixed URL, then the hosted end-to-end test |
| **Code** | [Dockerfile](../../migration-service/Dockerfile), [.dockerignore](../../migration-service/.dockerignore), [docker-compose.yml](../../migration-service/docker-compose.yml), [.github/workflows/container.yml](../../.github/workflows/container.yml), `SF_PRIVATE_KEY` in [config.py](../../migration-service/app/core/config.py) / [auth.py](../../migration-service/app/sf/auth.py) |
| **Decisions** | D-68 … D-73 in [DECISIONS.md](../DECISIONS.md) |
| **Backlog** | Covers B6 (Docker) and prepares B14 (stable hosting). B5 (Celery + Redis) stays open |

## 1. Why
Salesforce makes only **two** calls to the service: P1 `POST /oauth/token` and P2 `POST /v1/migrations`. All other calls (S1–S13 in [Data-Flow-and-APIs.md](../Data-Flow-and-APIs.md)) go **from** the service **to** Salesforce. So hosting changes only where the service runs and how Salesforce reaches it. The API calls stay the same.

What breaks when the service leaves the laptop:

| Today (local) | Problem outside the laptop | Phase 13 answer |
|---|---|---|
| Cloudflare quick tunnel; the URL changes on every start (D-55) | Salesforce needs a stable HTTPS URL | A fixed URL behind TLS, set once with `Set-ServiceEndpoint.ps1` (D-71) |
| `.env` with Windows paths to the key and the consumer key | No Windows paths or `.env` in a container | Env vars; the key as a mounted secret file **or** as PEM text in `SF_PRIVATE_KEY` (D-69) |
| uvicorn on 127.0.0.1 | Not reachable from outside a container | `--host 0.0.0.0` in the image |
| SQLite `data/requests.db` on the local disk | Container disk is ephemeral, so a restart forgets the accepted batchIds (no 409) | A persistent volume on `/app/data` (D-70) |
| Pipeline in a FastAPI BackgroundTask after the 202 | Serverless platforms throttle CPU or stop the instance after the response; a restart mid-batch loses the batch | Exactly 1 replica, CPU always on, min 1 instance (D-68). Celery + Redis is the next step (B5) |

## 2. What changed
| File | Change |
|---|---|
| `migration-service/app/core/config.py` | New setting `sf_private_key` and `Settings.private_key()`: `SF_PRIVATE_KEY` (PEM text, literal `\n` allowed) wins over `SF_PRIVATE_KEY_PATH`; neither set → a clear `ValueError` |
| `migration-service/app/sf/auth.py` | `SalesforceAuth._login` signs with `private_key()` instead of reading the file itself |
| `migration-service/tests/test_auth_key.py` (new) | 5 offline tests: a throw-away RSA key via env text, via escaped one-line text and via a file each sign a valid RS256 JWT; env wins over the file; no key → error |
| `migration-service/Dockerfile` (new) | `python:3.12-slim`, non-root user `app` (uid 10001), only `app/` copied, `DATA_DIR=/app/data` as a volume, `HEALTHCHECK` on `/healthz`, `uvicorn --host 0.0.0.0 --port 8000 --workers 1` |
| `migration-service/.dockerignore` (new) | Keeps `.env`, keys, `consumer_key.txt`, `.venv`, `data/` and `tests/` out of the build |
| `migration-service/docker-compose.yml` (new) | One service `api`. `.env` for the plain settings; the key and the consumer key mounted as compose **secrets** from `CPQ2RCA_JWT_DIR`; the volume `data` on `/app/data`; port 8000; `restart: unless-stopped` |
| `migration-service/.env.example` | Documents `SF_PRIVATE_KEY` and `DATA_DIR` (commented out: an **empty** `DATA_DIR=` would mean the current folder) |
| `.github/workflows/container.yml` (new) | Builds the image; checks that there are no secrets or tests in it; runs the offline pytest inside it; smoke-tests healthz, token (200/401), migrations (202 → 409), 409 still after a restart (volume), Docker health = healthy. Dummy secrets only; never calls Salesforce |

Not changed: Apex, LWC, the External Client App/JWT setup, the integration user, the Salesforce API calls, and `Set-ServiceEndpoint.ps1` / `Set-ServicePrincipal.ps1` (they already do what the cut-over needs).

## 3. Tasks
| # | Task | Exit test | Status |
|---|---|---|---|
| T1 | `SF_PRIVATE_KEY` setting; `_login` uses it before the file | Live JWT login works with only the env var (§8) | ✅ |
| T2 | Offline key tests | `pytest`: 5 new tests pass, no org calls | ✅ |
| T3 | `Dockerfile` | CI: image builds, healthy | ✅ CI green (b51f3fe) |
| T4 | `.dockerignore` | CI: no `.env`, tests, `.venv` or `*.key` in the image | ✅ CI green (b51f3fe) |
| T5 | `docker-compose.yml` | `docker compose up` on a Docker host → `/healthz` 200 | ◐ needs a Docker host |
| T6 | `.env.example` | Reviewed | ✅ |
| T7 | GitHub Actions workflow | The workflow is green on a push | ✅ 2026-11-26, 35 s |
| T8 | Cut-over: Salesforce → fixed URL | Q1 migrates through the hosted URL; service down → Dispatch Failed → Retry works | ☐ needs a host |
| T9 | Documentation | This doc plus the updates in §9 | ✅ |

## 4. Configuration in a container
| Env var | Secret? | Notes |
|---|---|---|
| `SF_LOGIN_URL` | no | `https://login.salesforce.com` (or `test.salesforce.com` / My Domain for a sandbox) |
| `SF_USERNAME` | no | The integration user |
| `SF_CLIENT_ID` **or** `SF_CLIENT_ID_FILE` | low | The ECA consumer key. Compose mounts it at `/run/secrets/sf_consumer_key` |
| `SF_PRIVATE_KEY` **or** `SF_PRIVATE_KEY_PATH` | **yes** | The JWT key. A file secret at `/run/secrets/sf_private_key` (compose), or PEM text from a secret manager |
| `SERVICE_CLIENT_ID` / `SERVICE_CLIENT_SECRET` | **yes** (secret) | Must equal the values on the Salesforce principal `MigrationService` |
| `SERVICE_TOKEN_SECRET` | **yes** | Signs the service's own tokens |
| `SF_API_VERSION`, `CHUNK_SIZE` | no | `v68.0`, `200` |
| `DATA_DIR` | no | Set to `/app/data` by the image; mount a persistent volume there |

The image contains **no** secrets and no `.env`. Never pass secrets as `docker build` args.

## 5. Platform checklist
| Platform | HTTPS + fixed URL | Secrets | Volume for `/app/data` | Single instance, CPU after the 202 |
|---|---|---|---|---|
| Plain VM (any cloud or on-prem) + `docker compose` | Caddy or nginx in front of :8000 with a public certificate (Let's Encrypt) and a DNS name | Compose secrets / files readable only by the service | The named volume `data` (already in compose) | Naturally (1 container, always running) |
| Azure Container Apps | Built-in ingress (`*.azurecontainerapps.io` or a custom domain) | Key Vault references → env vars (use `SF_PRIVATE_KEY`) | Azure Files mount | `minReplicas = maxReplicas = 1` |
| AWS App Runner / ECS Fargate | App Runner URL, or ALB + ACM certificate | Secrets Manager → env vars | EFS (ECS). App Runner has no volume, so prefer ECS or accept the lost 409 memory on a restart | ECS desired count 1; App Runner min = max = 1 |
| GCP Cloud Run | `*.run.app` or a mapped domain | Secret Manager → env var or file | Cloud Storage FUSE / Filestore mount | **CPU always allocated**, min = max instances = 1 |

**Network, on every platform:**
- **In:** Salesforce callout IP ranges if a firewall/WAF filters. No Remote Site Setting is needed (Named Credential).
- **Out:** `login.salesforce.com` (or the sandbox/My Domain login URL) and `*.my.salesforce.com`.

## 6. Cut-over (when a host exists)
1. Start the container on the host behind HTTPS. Check `https://<host>/healthz` → `{"status":"ok"}`.
2. `powershell -ExecutionPolicy Bypass -File scripts\phase8\Set-ServiceEndpoint.ps1 -BaseUrl https://<host>`. It updates the Named Credential URL and the External Credential token URL in `force-app` and deploys both to `cpq2rca`. **Commit the two XML files**, so a later full deploy keeps the fixed URL.
3. Only if `SERVICE_CLIENT_SECRET` on the host differs from the principal: run `Set-ServicePrincipal.ps1` with that value in `.env`.
4. Migrate Q1 from the console → batch Completed, job Succeeded.
5. **Back to local:** `Start-LocalService.ps1`, then `Set-ServiceEndpoint.ps1 -BaseUrl <tunnel url>`.

## 7. Deliberately not built (basic version)
- Celery + Redis, separate worker, retries after a restart (B5, B7)
- More than one replica (needs a shared idempotency store; D-70)
- An image registry push, or deployment to a specific cloud (cloud-neutral decision, D-68)
- Structured logging / `Sforce-Limit-Info` (B9)

## 8. Tests
| Test | Result 2026-11-25 |
|---|---|
| `pytest` (offline) | **14 passed** (9 existing + 5 new in `test_auth_key.py`), 3 live deselected |
| Live JWT login with `SF_PRIVATE_KEY` = the key text and `SF_PRIVATE_KEY_PATH` = a missing file (`pytest -m live -k test_jwt_login`) | **1 passed**: the key came from the env var only |
| Container-like local run: uvicorn `--host 127.0.0.1 --port 8010 --workers 1`, env vars only, `DATA_DIR` = a scratch folder, an unreadable key path (so nothing can reach Salesforce) | `/healthz` → 200; wrong secret → **401**; first POST → **202**; repeat → **409**; **after a restart → 409** (the SQLite file in `DATA_DIR` survived). The background task failed at `private_key()` before any HTTP call, as intended |
| GitHub Actions `migration-service container` on push of `b51f3fe` (branch `phase13-docker-hosting`) | **Success, 35 s** (2026-11-26): image build, no secrets in the image, offline pytest inside it, healthz / token 200+401 / migrations 202→409, 409 after a restart (volume), Docker health `healthy` |
| `docker compose up` (the compose file itself) | **Pending:** needs a Docker host (no Docker on this laptop, D-52) |
| Cut-over (T8) | **Pending:** needs a host with a fixed HTTPS URL |

## 9. Docs updated in this phase
- [RCA_Migration_Phased_Plan.md](../RCA_Migration_Phased_Plan.md): tracker row 13 and the Phase 13 section
- [DECISIONS.md](../DECISIONS.md): D-68 … D-73
- [Project-Summary.md](../Project-Summary.md): the Phase 13 row; B6 / B14
- [Connectivity-and-Auth.md](../Connectivity-and-Auth.md): reachability, config, rotation, troubleshooting
- [How-To.md](../How-To.md): new §12
- [README.md](../../README.md) and [migration-service/README.md](../../migration-service/README.md)

## 10. Hosting: options reviewed, decision deferred (2026-11-26, D-73)
**Decision:** no host is chosen yet. This branch stays as it is (not merged). Work continues on `main` with the local service + Cloudflare quick tunnel (D-55).

**Where Salesforce can and cannot reach the service:**

| Option | Works? | Why |
|---|---|---|
| GitHub Pages | ❌ | Serves static files only. It can't run Python or accept the `POST /oauth/token` and `POST /v1/migrations` calls |
| The GitHub Actions CI runner | ❌ as a host | Builds and tests the image, then is deleted. There is no lasting URL |
| Container + quick tunnel inside a GitHub Actions job | Test only | A random `*.trycloudflare.com` URL for up to ~6 h. Needs `SF_PRIVATE_KEY`, `SERVICE_CLIENT_SECRET` and `SERVICE_TOKEN_SECRET` as repository secrets. Uses ~360 of the 2,000 free private-repo minutes per run |
| Render / Fly.io / Railway | ✅ | Fixed `*.onrender.com`-style URL. Free tiers sleep when idle; a cold start can exceed Salesforce's 20 s callout timeout (→ Dispatch Failed). Paid small plans avoid that |
| Azure / AWS / GCP | ✅ | See the checklist in §5 |
| Own Linux VM + Docker + Caddy/nginx | ✅ | The host name is your DNS name |

**Continuous deployment with GitHub Actions (for when a host is chosen).** No extra CD tool is needed. Add jobs after the existing `build-and-smoke-test` job in `.github/workflows/container.yml`:

| Job | What it does | Needs |
|---|---|---|
| `publish` | Push the tested image to GitHub Container Registry, `ghcr.io/kushal30157/cpq2rca-migration-service:<sha>` and `:latest`. Only on `main` | `permissions: packages: write` and the built-in `GITHUB_TOKEN`; no new account |
| `deploy` | Tell the host to run the new image: `az containerapp update`, `gcloud run deploy`, `aws ecs update-service`, an SSH `docker compose pull && up -d`, or a Render/Fly deploy hook | The host, plus its login stored as a GitHub secret (or OIDC for Azure/AWS/GCP) |
| `post-deploy-smoke` | `curl https://<host>/healthz` and a token request with a test client. A red job means the go/rollback decision below | The host URL as a repository variable |

**Cost:** about 35 s per run today, and about 1–2 min with publish and deploy, so far inside the 2,000 free minutes a month for a private repo.

**Not automated:** the Salesforce end-to-end test changes data in `cpq2rca` and needs its login, so it is run **by hand after a deploy** and its evidence is recorded in §8.

**End-to-end test after a deployment** (against `cpq2rca` only):
1. `https://<host>/healthz` → 200; a token is issued.
2. `Set-ServiceEndpoint.ps1 -BaseUrl https://<host>`.
3. Q1–Q5 from the console:
   - Q1 Succeeded with the §6.3 values
   - Q2 `PRODUCT_NOT_MAPPED`
   - Q3 `ALREADY_ORDERED`
   - Q4 `MULTI_YEAR`
   - Q5 `SF_LOAD_ERROR` with compensation
4. Re-migrating Q1 is rejected; delete the RCA quote → migrate again → exactly 1 quote.
5. Stop the container → Dispatch Failed → start it → Retry Failed works.
6. Restart the container → re-send a batch → still 409 (volume).
7. Optional: the 500-quote volume run (compare with 200 s in D-67).

**If something fails: go / fix forward / roll back.**
- **Roll back** = `Set-ServiceEndpoint.ps1 -BaseUrl <tunnel url>` after `Start-LocalService.ps1` (about 1 minute). Nothing else in the org changes in this phase.
- The code rollback is to not merge this branch (or `git revert` the merge if it was merged).
- **Fix forward** only if the cause is clear and small (config, secret, volume); otherwise roll back first and investigate.
