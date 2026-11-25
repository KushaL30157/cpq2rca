"""FastAPI gateway (spec 5.1). Basic version: no Salesforce calls in the request path; work runs in a BackgroundTask (D-47)."""
import base64
import hmac
import logging
import time
import uuid
from urllib.parse import unquote

import jwt
from fastapi import BackgroundTasks, Depends, FastAPI, Form, Header, HTTPException, status
from fastapi.responses import JSONResponse

from app.api.idempotency import IdempotencyStore
from app.api.schemas import MigrationAccepted, MigrationRequest, TokenResponse
from app.core.config import get_settings
from app.workers.tasks import run_batch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("migration.api")

app = FastAPI(title="CPQ to RCA Migration Service", version="0.1.0-basic")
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
