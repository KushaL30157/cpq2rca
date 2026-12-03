"""Service settings, read from environment variables or migration-service/.env."""
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_ROOT = Path(__file__).resolve().parents[2]


class QuoteAttributeMapping(BaseModel):
    definition_id: str
    picklist_values: dict[str, str] = Field(default_factory=dict)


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
    sf_api_version: str = "v68.0"         # D-1

    # Salesforce -> Python (OAuth Client Credentials issued by this service, D-24/D-51)
    service_client_id: str = "migration-console"
    service_client_secret: str = "change-me"        # set in .env; never commit a real secret here
    service_token_secret: str = "change-me-too"     # set in .env
    service_token_ttl_s: int = 3600

    chunk_size: int = 200
    data_dir: Path = SERVICE_ROOT / "data"

    phase19_enabled: bool = False
    phase19_verified_shapes: set[str] = Field(default_factory=set)
    phase19_fixture_quote_ids: set[str] = Field(default_factory=set)
    phase19_unconfigured_product_ids: set[str] = Field(default_factory=set)
    phase19_attribute_mappings: dict[str, dict[str, QuoteAttributeMapping]] = Field(default_factory=dict)

    # Contract migration (Phases 26-28). Off unless enabled in .env. The fixture allowlist (CPQ Contract Ids, 15 or 18 chars)
    # limits which contracts the endpoint accepts; empty = any contract in the expected org.
    contract_migration_enabled: bool = False
    contract_fixture_ids: set[str] = Field(default_factory=set)
    expected_org_id: str = "00DdN000012SXAg"
    contract_default_bill_to_contact_id: str = ""  # used when neither the CPQ order nor its quote has a contact (D-138)
    contract_amount_tolerance_pct: float = 1.0    # D-135: RCA (day-prorated) vs CPQ (month-prorated) amendment amounts

    # Reprice after each batch (Phase 15): Place Sales Transaction, Force pricing, configuration skipped (D-77/D-78)
    reprice_enabled: bool = True
    reprice_concurrency: int = 5          # quotes repriced in parallel (no Opportunity grouping, D-89)
    reprice_timeout_s: float = 60
    reprice_pricing_pref: str = "Force"
    reprice_config_method: str = "Skip"
    reprice_poll_s: float = 5             # async only: how often the AsyncOperationTracker records are polled
    reprice_async_timeout_s: float = 600  # async only: give up (Failed / ASYNC_TIMEOUT) after this long

    def consumer_key(self) -> str:
        if self.sf_client_id:
            return self.sf_client_id
        if self.sf_client_id_file:
            return Path(self.sf_client_id_file).read_text(encoding="utf-8").strip()
        raise ValueError("Set SF_CLIENT_ID or SF_CLIENT_ID_FILE")


@lru_cache
def get_settings() -> Settings:
    return Settings()
