"""Resolved input to the Phase 19 loader and its persisted verification baseline."""
import json
from dataclasses import dataclass, field
from decimal import Decimal

from app.migration.values import fmt

SNAPSHOT_VERSION = 2


@dataclass
class PriceBaseline:
    currency: str
    scale: int
    subtotal: Decimal
    line_totals: dict[str, Decimal]

    def as_dict(self) -> dict:
        return {
            "currency": self.currency, "scale": self.scale, "subtotal": fmt(self.subtotal),
            "lines": {key: fmt(value) for key, value in sorted(self.line_totals.items())},
        }

    @classmethod
    def from_dict(cls, value: dict):
        scale = value["scale"]
        if not isinstance(scale, int) or not 0 <= scale <= 9:
            raise ValueError("Invalid currency scale in price baseline")
        subtotal = Decimal(value["subtotal"])
        lines = {key: Decimal(amount) for key, amount in value["lines"].items()}
        if not lines or not subtotal.is_finite() or any(not amount.is_finite() for amount in lines.values()):
            raise ValueError("Invalid amounts in price baseline")
        return cls(value["currency"], scale, subtotal, lines)


@dataclass
class Ramp:
    line_ids: list[str]
    group_ids: list[str] = field(default_factory=list)


@dataclass
class QuotePlan:
    header: dict
    lines: dict[str, dict]
    baseline: PriceBaseline
    source_type: str
    ordered: bool
    shape: str
    groups: dict[str, dict] = field(default_factory=dict)
    line_groups: dict[str, str] = field(default_factory=dict)
    relationships: dict[str, dict] = field(default_factory=dict)
    attributes: dict[str, list[dict]] = field(default_factory=dict)
    ramps: list[Ramp] = field(default_factory=list)

    def snapshot(self) -> str:
        # The recovery payload contains identities and mapped values only.
        return json.dumps({
            "version": SNAPSHOT_VERSION,
            "source": {"id": self.header["Legacy_Quote__c"], "type": self.source_type, "ordered": self.ordered},
            "shape": self.shape,
            "topology": {
                "lineGroups": self.line_groups,
                "relationships": {child: [link["MainQuoteLineId"], link["RootQuoteLineId"]]
                                  for child, link in self.relationships.items()},
                "attributeDefinitions": {line: sorted(row["AttributeDefinitionId"] for row in rows)
                                         for line, rows in self.attributes.items()},
                "ramps": [ramp.line_ids for ramp in self.ramps],
            },
            "price": self.baseline.as_dict(),
        }, sort_keys=True, separators=(",", ":"))
