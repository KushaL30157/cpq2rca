"""Request/response models for the inbound contract (spec 5.1)."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class JobIn(BaseModel):
    jobId: str
    cpqQuoteId: str
    attempt: int = 1


class MigrationRequest(BaseModel):
    batchId: str
    orgId: str
    requestedBy: str | None = None
    jobs: list[JobIn] = Field(min_length=1)


class MigrationAccepted(BaseModel):
    requestId: str
    accepted: int


SF_ID = r"^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$"


class RepriceRequest(BaseModel):
    """POST /v1/reprices (Phase 15): reprice the Succeeded jobs of a batch and/or a list of jobs (backfill, re-runs)."""
    batchId: str | None = Field(default=None, pattern=SF_ID)
    jobIds: list[Annotated[str, Field(pattern=SF_ID)]] = Field(default_factory=list, max_length=2000)
    onlyUnpriced: bool = True

    @model_validator(mode="after")
    def need_target(self):
        if not self.batchId and not self.jobIds:
            raise ValueError("give batchId and/or jobIds")
        return self


class RepriceAccepted(BaseModel):
    requestId: str
    accepted: str          # "batch <id>" and/or "<n> job(s)"


class ContractJobIn(BaseModel):
    jobId: str = Field(pattern=SF_ID)
    cpqContractId: str = Field(pattern=SF_ID)
    attempt: int = 1


class ContractMigrationRequest(BaseModel):
    """POST /v1/contract-migrations (Phase 26): one job per CPQ contract (D-115: no preview mode yet)."""
    batchId: str = Field(pattern=SF_ID)
    orgId: str
    requestedBy: str | None = None
    jobs: list[ContractJobIn] = Field(min_length=1, max_length=20)


class ProductPreviewRequest(BaseModel):
    """Both steps use a Salesforce batch. Execution batches reference their approved preview."""
    model_config = ConfigDict(extra="forbid")

    batchId: str = Field(pattern=SF_ID)
    orgId: str = Field(pattern=SF_ID)
    mode: Literal["PREVIEW", "EXECUTE", "RETRY"] = "PREVIEW"


class ProductRollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    orgId: str = Field(pattern=SF_ID)
    confirm: Literal[True]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
