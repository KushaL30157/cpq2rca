"""Phase 13 (D-69): the JWT signing key can come from SF_PRIVATE_KEY (PEM text) or SF_PRIVATE_KEY_PATH (a file).
Offline: a throw-away RSA key is generated here and the token endpoint is faked, so the org is never called."""
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import Settings
from app.sf import auth as auth_module
from app.sf.auth import SalesforceAuth


@pytest.fixture(scope="module")
def keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    return pem, key.public_key()


def settings(**overrides) -> Settings:
    base = {"sf_client_id": "CONSUMER_KEY", "sf_username": "user@example.com", "sf_private_key": "", "sf_private_key_path": ""}
    return Settings(_env_file=None, **{**base, **overrides})   # never read the real .env


def login_assertion(s: Settings, monkeypatch) -> str:
    captured = {}

    def fake_post(url, data, timeout):
        captured.update(data)
        return httpx.Response(200, json={"access_token": "T", "instance_url": "https://x.my.salesforce.com",
                                         "id": "https://login.salesforce.com/id/00D000000000001/005000000000001"})

    monkeypatch.setattr(auth_module.httpx, "post", fake_post)
    tok = SalesforceAuth(s).token()
    assert tok.access_token == "T" and tok.org_id == "00D000000000001"
    return captured["assertion"]


def check_signed(assertion: str, public_key) -> None:
    claims = jwt.decode(assertion, public_key, algorithms=["RS256"], audience="https://login.salesforce.com")
    assert claims["iss"] == "CONSUMER_KEY" and claims["sub"] == "user@example.com"


def test_key_from_env_text(keypair, monkeypatch):
    pem, pub = keypair
    check_signed(login_assertion(settings(sf_private_key=pem), monkeypatch), pub)


def test_key_from_env_single_line_with_escaped_newlines(keypair, monkeypatch):
    pem, pub = keypair
    check_signed(login_assertion(settings(sf_private_key=pem.strip().replace("\n", "\\n")), monkeypatch), pub)


def test_key_from_file(keypair, tmp_path, monkeypatch):
    pem, pub = keypair
    path = tmp_path / "key.pem"
    path.write_text(pem, encoding="utf-8")
    check_signed(login_assertion(settings(sf_private_key_path=str(path)), monkeypatch), pub)


def test_env_text_wins_over_file(keypair, tmp_path):
    pem, _ = keypair
    s = settings(sf_private_key=pem, sf_private_key_path=str(tmp_path / "missing.pem"))
    assert s.private_key().startswith("-----BEGIN PRIVATE KEY-----")


def test_no_key_is_a_clear_error():
    with pytest.raises(ValueError, match="SF_PRIVATE_KEY"):
        settings().private_key()
