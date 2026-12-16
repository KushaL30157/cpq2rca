"""Saved configuration for a Phase 43 preview and execution."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.schemas import SF_ID

SalesforceId = Annotated[str, Field(pattern=SF_ID)]
RecordName = Annotated[str, Field(min_length=1, max_length=255, pattern=r"\S")]


class CatalogTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    mode: Literal["reuse", "create"] = "reuse"
    target_id: SalesforceId | None = None
    name: RecordName | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if self.mode == "create" and (self.target_id or not self.name):
            raise ValueError("Catalog creation requires a name and no target ID")
        if self.target_id and self.name:
            raise ValueError("Choose a catalog by ID or name")
        return self


class PriceBookMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_id: SalesforceId
    mode: Literal["reuse", "existing", "create"]
    target_id: SalesforceId | None = None
    name: RecordName | None = None

    @model_validator(mode="after")
    def validate_target(self):
        if (self.mode == "existing") != bool(self.target_id):
            raise ValueError("An existing price book mapping requires a target ID")
        if self.name and self.mode != "create":
            raise ValueError("A price book name override only applies to creation")
        return self


class ProductConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal["create_new"] = "create_new"
    selection: Literal["all", "selected"]
    product_ids: list[SalesforceId] = Field(default_factory=list)
    structures: set[Literal["standalone", "bundle"]] = Field(
        default_factory=lambda: {"standalone", "bundle"}, min_length=1
    )
    catalog: CatalogTarget = Field(default_factory=CatalogTarget)
    price_books: list[PriceBookMapping] = Field(min_length=1)
    include_price_entries: bool = True
    product_code_prefix: str = Field(default="", max_length=255)

    @model_validator(mode="after")
    def validate_selection(self):
        if (self.selection == "selected") != bool(self.product_ids):
            raise ValueError("Selected mode requires at least one product ID. All mode accepts no product IDs.")
        if len({p[:15] for p in self.product_ids}) != len(self.product_ids):
            raise ValueError("Duplicate product IDs")
        if len({m.source_id[:15] for m in self.price_books}) != len(self.price_books):
            raise ValueError("Choose one mapping for each source price book")
        return self
