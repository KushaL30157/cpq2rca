"""Service settings, read from environment variables or migration-service/.env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=SERVICE_ROOT / ".env", extra="ignore")

    # Python -> Salesforce (JWT Bearer, Phase 3)
    # Defaults are placeholders only. Real values (and ALL secrets) go in migration-service/.env, which wins over these (D-56).
    sf_login_url: str = "https://login.salesforce.com"      # JWT audience + token endpoint; no trailing slash
    sf_instance_url: str = "https://cpq2rca-dev-ed.develop.my.salesforce.com"
    sf_client_id: str = ""
    sf_client_id_file: str = ""          # alternative to sf_client_id: path to a file holding the consumer key
    sf_username: str = ""
    sf_private_key_path: str = ""
    sf_private_key: str = ""             # alternative to sf_private_key_path: the PEM text itself (containers, D-69)
    sf_api_version: str = "v68.0"         # D-1

    # Salesforce -> Python (OAuth Client Credentials issued by this service, D-24/D-51)
    service_client_id: str = "migration-console"
    service_client_secret: str = "change-me"        # set in .env; never commit a real secret here
    service_token_secret: str = "change-me-too"     # set in .env
    service_token_ttl_s: int = 3600

    chunk_size: int = 200
    data_dir: Path = SERVICE_ROOT / "data"

    def consumer_key(self) -> str:
        if self.sf_client_id:
            return self.sf_client_id
        if self.sf_client_id_file:
            return Path(self.sf_client_id_file).read_text(encoding="utf-8").strip()
        raise ValueError("Set SF_CLIENT_ID or SF_CLIENT_ID_FILE")

    def private_key(self) -> str:
        """The JWT signing key: SF_PRIVATE_KEY (PEM text) wins over SF_PRIVATE_KEY_PATH (a file). A single-line env value
        may carry literal \\n sequences; they are turned back into newlines."""
        if self.sf_private_key.strip():
            return self.sf_private_key.strip().replace("\\n", "\n") + "\n"
        if self.sf_private_key_path:
            return Path(self.sf_private_key_path).read_text(encoding="utf-8")
        raise ValueError("Set SF_PRIVATE_KEY or SF_PRIVATE_KEY_PATH")


@lru_cache
def get_settings() -> Settings:
    return Settings()
