"""Request/response models for the inbound contract (spec 5.1)."""
from pydantic import BaseModel, Field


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


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
