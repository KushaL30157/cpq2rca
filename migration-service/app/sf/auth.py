"""Python -> Salesforce authentication: OAuth 2.0 JWT Bearer as the integration user (Phase 3, D-23/D-34).
Basic version: token cached in memory, refreshed once on HTTP 401 (see SalesforceClient.request)."""
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import jwt

from app.core.config import Settings, get_settings

JWT_GRANT = "urn:ietf:params:oauth:grant-type:jwt-bearer"


@dataclass
class SfToken:
    access_token: str
    instance_url: str
    identity_url: str = ""   # https://login.salesforce.com/id/<orgId>/<userId>

    @property
    def org_id(self) -> str:
        parts = self.identity_url.rstrip("/").split("/")
        return parts[-2] if len(parts) >= 2 else ""


class SalesforceAuth:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or get_settings()
        self._token: SfToken | None = None

    def token(self) -> SfToken:
        if self._token is None:
            self._token = self._login()
        return self._token

    def invalidate(self) -> None:
        self._token = None

    def _login(self) -> SfToken:
        key = Path(self.s.sf_private_key_path).read_text(encoding="utf-8")
        claims = {"iss": self.s.consumer_key(), "sub": self.s.sf_username,
                  "aud": self.s.sf_login_url, "exp": int(time.time()) + 180}
        assertion = jwt.encode(claims, key, algorithm="RS256")
        r = httpx.post(f"{self.s.sf_login_url}/services/oauth2/token",
                       data={"grant_type": JWT_GRANT, "assertion": assertion}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"AUTH_ERROR: JWT login failed ({r.status_code}): {r.text}")
        body = r.json()
        return SfToken(access_token=body["access_token"], instance_url=body["instance_url"], identity_url=body.get("id", ""))


class SalesforceClient:
    """Thin HTTP client: adds the bearer token, builds /services/data/{v} URLs, retries once after a 401."""

    def __init__(self, auth: SalesforceAuth | None = None):
        self.auth = auth or SalesforceAuth()
        self.version = self.auth.s.sf_api_version
        self.http = httpx.Client(timeout=120)

    def url(self, path: str) -> str:
        return f"{self.auth.token().instance_url}/services/data/{self.version}/{path.lstrip('/')}"

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        for attempt in (1, 2):
            headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {self.auth.token().access_token}"}
            r = self.http.request(method, self.url(path), headers=headers, **kwargs)
            if r.status_code == 401 and attempt == 1:
                self.auth.invalidate()
                kwargs["headers"] = {k: v for k, v in headers.items() if k != "Authorization"}
                continue
            return r
        return r
