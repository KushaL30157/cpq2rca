"""FastAPI gateway (spec 5.1). Basic version: no Salesforce calls in the request path; work runs in a BackgroundTask (D-47).
Exception: the Phase 36 custom mapping endpoints (app/api/mappings.py) describe and write synchronously (D-153)."""
import base64
import hmac
import logging
import time
import uuid
from contextlib import asynccontextmanager
from urllib.parse import unquote

import jwt
from fastapi import BackgroundTasks, Depends, FastAPI, Form, Header, HTTPException, Path, status
from fastapi.responses import JSONResponse

from app.api import automation as automation_api
from app.api import mappings as mappings_api
from app.api.idempotency import IdempotencyStore
from app.api.schemas import (ContractMigrationRequest, MigrationAccepted, MigrationRequest, ProductPreviewRequest,
                             ProductRollbackRequest, SF_ID,
                             RepriceAccepted, RepriceRequest, TokenResponse)
from app.core.config import get_settings
from app.mappings.cache import CACHE as MAPPING_CACHE
from app.migration import reprice
from app.workers.contract_tasks import run_contract_batch
from app.workers.product_tasks import reserve_write, release_write, run_product_mutation, run_product_preview
from app.workers.tasks import reprice_key, run_batch, run_reprice

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("migration.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Phase 36 (D-153): load the custom mappings into memory once; a failure is logged and retried on first use."""
    if get_settings().custom_mappings_enabled:
        try:
            MAPPING_CACHE.reload(mappings_api.sf_client())
        except Exception:  # noqa: BLE001
            log.warning("custom mappings not loaded at startup; retried on first use")
    # Phase 41g (D-181): restore any window left open by an earlier run, then keep checking. Always, whatever
    # AUTOMATION_CONTROL_ENABLED says: a window may have been opened from the command line, or before the switch was
    # turned off. Runs in a daemon thread, so the API starts at once; an unreachable org is retried next tick.
    from app.automation import recovery
    from app.automation.window import manager
    recovery.start(manager())
    yield


app = FastAPI(title="CPQ to RCA Migration Service", version="0.1.0-basic", lifespan=lifespan)
_store: IdempotencyStore | None = None


def get_store() -> IdempotencyStore:
    global _store
    if _store is None:
        _store = IdempotencyStore(get_settings().data_dir / "requests.db")
    return _store


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.post("/oauth/token", response_model=TokenResponse)
def issue_token(grant_type: str = Form(...), client_id: str | None = Form(default=None),
                client_secret: str | None = Form(default=None),
                authorization: str | None = Header(default=None)) -> TokenResponse:
    """OAuth 2.0 Client Credentials for the Salesforce External Credential (D-24, D-51).
    Accepts the client credentials either as form fields or as an HTTP Basic header (RFC 6749 2.3.1)."""
    s = get_settings()
    if grant_type != "client_credentials":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "unsupported_grant_type")
    if authorization and authorization.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(authorization[6:]).decode("utf-8")
            basic_id, basic_secret = decoded.split(":", 1)
            client_id, client_secret = unquote(basic_id), unquote(basic_secret)
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_client")
    if not client_id or not client_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_client")
    if not (hmac.compare_digest(client_id, s.service_client_id) and hmac.compare_digest(client_secret, s.service_client_secret)):
        log.warning("token request rejected for client_id %s", client_id)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_client")
    log.info("token issued to %s", client_id)
    now = int(time.time())
    token = jwt.encode({"sub": client_id, "iat": now, "exp": now + s.service_token_ttl_s}, s.service_token_secret, algorithm="HS256")
    return TokenResponse(access_token=token, expires_in=s.service_token_ttl_s)


def require_token(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    try:
        claims = jwt.decode(authorization[7:], get_settings().service_token_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token")
    return claims["sub"]


# Phase 36: Review Mapping (built-in mapping, D-151; custom mappings, D-152/D-153), all behind the bearer token
app.include_router(mappings_api.router, dependencies=[Depends(require_token)])
# Phase 41g: automation window state and "Restore now"
app.include_router(automation_api.router, prefix="/v1/automation", dependencies=[Depends(require_token)])


@app.post("/v1/migrations", status_code=status.HTTP_202_ACCEPTED, response_model=MigrationAccepted)
def create_migration(body: MigrationRequest, background: BackgroundTasks,
                     _client: str = Depends(require_token), store: IdempotencyStore = Depends(get_store)):
    request_id = str(uuid.uuid4())
    original = store.claim(body.batchId, request_id)
    if original is not None:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"requestId": original, "accepted": 0})
    background.add_task(run_batch, body, request_id)
    log.info("accepted batch %s (%d jobs) as request %s", body.batchId, len(body.jobs), request_id)
    return MigrationAccepted(requestId=request_id, accepted=len(body.jobs))


@app.post("/v1/reprices", status_code=status.HTTP_202_ACCEPTED, response_model=RepriceAccepted)
def create_reprice(body: RepriceRequest, background: BackgroundTasks, _client: str = Depends(require_token)):
    """Phase 15: reprice the Succeeded jobs of a batch and/or a job list (backfill, re-runs). Repricing is idempotent
    (Phase 14 T14-8), so there is no stored idempotency; only an overlapping run for the same target gets 409."""
    request_id = str(uuid.uuid4())
    key = reprice_key(body.batchId, body.jobIds)
    if not reprice.try_start(key):
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"requestId": None, "accepted": "already running"})
    background.add_task(run_reprice, key, batch_id=body.batchId, job_ids=body.jobIds, only_unpriced=body.onlyUnpriced)
    target = " + ".join(t for t in (f"batch {body.batchId}" if body.batchId else "",
                                    f"{len(body.jobIds)} job(s)" if body.jobIds else "") if t)
    log.info("accepted reprice of %s as request %s (key %s)", target, request_id, key)
    return RepriceAccepted(requestId=request_id, accepted=target)


@app.post("/v1/contract-migrations", status_code=status.HTTP_202_ACCEPTED, response_model=MigrationAccepted)
def create_contract_migration(body: ContractMigrationRequest, background: BackgroundTasks,
                              _client: str = Depends(require_token), store: IdempotencyStore = Depends(get_store)):
    """Phase 26: migrate CPQ contracts (one job each). Same 202 / 409 contract as /v1/migrations; never reprices."""
    s = get_settings()
    if not s.contract_migration_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Contract migration is not enabled on this service")
    if body.orgId[:15] != s.expected_org_id[:15]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Unexpected org")
    allowed = {cid[:15] for cid in s.contract_fixture_ids}
    if allowed and any(job.cpqContractId[:15] not in allowed for job in body.jobs):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This service accepts only the allowlisted contract fixtures")
    request_id = str(uuid.uuid4())
    original = store.claim(body.batchId, request_id)
    if original is not None:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"requestId": original, "accepted": 0})
    background.add_task(run_contract_batch, body, request_id)
    log.info("accepted contract batch %s (%d jobs) as request %s", body.batchId, len(body.jobs), request_id)
    return MigrationAccepted(requestId=request_id, accepted=len(body.jobs))


@app.post("/v1/product-migrations", status_code=status.HTTP_202_ACCEPTED, response_model=MigrationAccepted)
def create_product_preview(body: ProductPreviewRequest, background: BackgroundTasks,
                           _client: str = Depends(require_token), store: IdempotencyStore = Depends(get_store)):
    _check_product_org(body.orgId)
    request_id = str(uuid.uuid4())
    if body.mode != "PREVIEW":
        return _queue_product_write(background, request_id, body.batchId, body.orgId, body.mode, store)
    original = store.claim(f"product-preview:{body.batchId[:15]}", request_id)
    if original is not None:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"requestId": original, "accepted": 0})
    background.add_task(run_product_preview, body.batchId, body.orgId, request_id)
    return MigrationAccepted(requestId=request_id, accepted=1)


def _check_product_org(org_id):
    settings = get_settings()
    if not settings.product_migration_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Product migration is disabled")
    if org_id[:15] != settings.expected_org_id[:15]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Unexpected org")


def _queue_product_write(background, request_id, batch_id, org_id, mode, store=None):
    busy = reserve_write(request_id)
    if busy:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT,
                            content={"requestId": busy, "accepted": 0, "reason": "PRODUCT_BATCH_BUSY"})
    try:
        if mode == "EXECUTE":
            original = store.claim(f"product-execute:{batch_id[:15]}", request_id)
            if original is not None:
                release_write(request_id)
                return JSONResponse(status_code=status.HTTP_409_CONFLICT,
                                    content={"requestId": original, "accepted": 0})
        background.add_task(run_product_mutation, batch_id, org_id, request_id, mode)
    except Exception:
        release_write(request_id)
        raise
    return MigrationAccepted(requestId=request_id, accepted=1)


@app.post("/v1/product-migrations/{batch_id}/rollback", status_code=status.HTTP_202_ACCEPTED,
          response_model=MigrationAccepted)
def rollback_product_migration(body: ProductRollbackRequest, background: BackgroundTasks,
                               batch_id: str = Path(pattern=SF_ID), _client: str = Depends(require_token)):
    _check_product_org(body.orgId)
    return _queue_product_write(background, str(uuid.uuid4()), batch_id, body.orgId, "ROLLBACK")
