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

    # CPQ configuration attribute -> RCA AttributeDefinition crosswalk (D-150), JSON in .env:
    # {"<CPQ Product2 Id>": {"<CPQ quote line field>": {"definition_id": "<AttributeDefinition Id>", "picklist_values": {...}}}}
    quote_attribute_mappings: dict[str, dict[str, QuoteAttributeMapping]] = Field(default_factory=dict)

    # Contract migration (Phases 26-28). Off unless enabled in .env. The fixture allowlist (CPQ Contract Ids, 15 or 18 chars)
    # limits which contracts the endpoint accepts; empty = any contract in the expected org.
    contract_migration_enabled: bool = False
    contract_fixture_ids: set[str] = Field(default_factory=set)
    expected_org_id: str = "00DdN000012SXAg"
    contract_default_bill_to_contact_id: str = ""  # used when neither the CPQ order nor its quote has a contact (D-138)
    contract_amount_tolerance_pct: float = 1.0    # D-135: RCA (day-prorated) vs CPQ (month-prorated) amendment amounts
    # Phase 33: write the CPQ net total on every replayed amendment line (OrderItem.CPQ_Net_Total__c); the org pricing
    # procedure V2 then sets the line total to it, and each line must equal CPQ to the cent. Needs the rca-pricing/
    # metadata deployed. Off = the Phase 30 behaviour (RCA day-based amounts within the tolerance above).
    contract_pin_cpq_total: bool = False
    # Phase 39 (D-158): migrate a CPQ contract IN PLACE. The RCA orders, assets and amendment quotes attach to the CPQ
    # contract itself, which is then marked RCA_Managed__c and moves to the RCA record type. Off = a new RCA contract per
    # CPQ contract (D-112). New runs only: a retry continues in the mode its first attempt used (load.contract_target).
    contract_reuse_source: bool = False

    # Phase 34: CPQ Draft amendment quotes (SBQQ__Type__c = 'Amendment', not ordered) -> native RCA amendment quotes of the
    # migrated contract, every line pinned to the CPQ net total (app/migration/amendment_quote.py). Needs the Phase 33
    # pricing procedure V3 (D-148). Off = unordered ones migrate like any other quote, as a new RCA quote (D-100).
    # Quotes of type 'Quote' are never affected. An ordered quote of any type is never migrated as a quote (D-156).
    quote_amendment_enabled: bool = False

    # Phase 36: custom CPQ -> RCA field mappings added from the console (Migration_Field_Mapping__c, D-152/D-153).
    # Off = the Review Mapping screen shows the built-in mapping only and the candidate / validate / add / deactivate /
    # delete / reload endpoints answer 403.
    custom_mappings_enabled: bool = False

    # Phase 43 D1: catalog execution and operator-controlled shared catalog refresh.
    product_migration_enabled: bool = False
    product_proration_policy_name: str = "Default Proration Policy"
    product_bulk_min_rows: int = Field(default=10, ge=1)
    product_refresh_enabled: bool = False
    product_decision_tables: list[str] = Field(default_factory=list)
    product_index_snapshot_id: str = ""
    product_pricing_sync_origin: str = ""
    product_pricing_recipe_id: str = ""
    product_refresh_timeout_s: float = Field(default=120, gt=0)

    # Phase 41 (D-170): local copy of each automation snapshot's backup (original.zip, restore plan, snapshot, report).
    # The second copy is a Salesforce File on the snapshot record. The write-ahead journal is data_dir/automation.db.
    automation_backup_dir: Path = SERVICE_ROOT / "data" / "automation"
    # Phase 41f (D-167): switch org automation off around every migration and contract batch, and restore it after.
    # Off = batches run exactly as before. The first batch opens the window, overlapping ones join, the last restores.
    automation_control_enabled: bool = False
    automation_lease_minutes: int = 30            # Lease_Expires_At__c = now + this, renewed by the heartbeat
    automation_heartbeat_s: float = 300
    # Phase 41e: test level of a restore deploy (and of RESTORE_CHECK) that contains a trigger. Rules alone always deploy
    # with NoTestRun. Production must run tests for Apex: RunLocalTests, or RunSpecifiedTests with the list below (15.4).
    automation_apex_test_level: str = "NoTestRun"
    automation_apex_tests: list[str] = Field(default_factory=list)
    automation_restore_attempts: int = 3          # a failed restore deploy or flow activation is retried
    automation_retry_backoff_s: float = 30        # wait attempt x this between attempts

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
