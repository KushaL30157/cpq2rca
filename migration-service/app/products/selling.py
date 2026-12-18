"""Resolve CPQ commercial terms into D-192 selling model signatures."""
from dataclasses import dataclass

from app.migration.values import number


@dataclass(frozen=True)
class SellingModel:
    kind: str
    term: int | None = None
    unit: str | None = None

    @property
    def key(self):
        return f"{self.kind}:{self.term or ''}:{self.unit or ''}"

    def fields(self):
        name = {"TermDefined": "Term", "OneTime": "One Time", "Evergreen": "Evergreen"}[self.kind]
        if self.term is None:
            return {"Name": name, "SellingModelType": self.kind, "Status": "Active"}
        return {"Name": f"{name} {self.term} {self.unit}", "SellingModelType": self.kind, "Status": "Active",
                "PricingTerm": self.term, "PricingTermUnit": self.unit}

    def matches(self, row):
        return (row["SellingModelType"], number(row.get("PricingTerm")), row.get("PricingTermUnit") or None) == (
            self.kind, self.term, self.unit
        )


def resolve(product: dict) -> SellingModel:
    subscription = product.get("SBQQ__SubscriptionType__c")
    pricing = product.get("SBQQ__SubscriptionPricing__c")
    if subscription == "One-time" or not pricing:
        return SellingModel("OneTime")
    if subscription not in {"Evergreen", "Renewable"}:
        raise ValueError(f"Subscription type {subscription or '(empty)'} has no single D1 selling model")
    months = number(product.get("SBQQ__SubscriptionTerm__c"))
    if months is None or months < 1 or months != int(months):
        raise ValueError("A subscription requires a positive whole-month CPQ subscription term")
    unit = {1: "Months", 3: "Quarterly", 6: "Semi-Annual", 12: "Annual"}.get(int(months))
    return SellingModel("Evergreen" if subscription == "Evergreen" else "TermDefined",
                        1 if unit else int(months), unit or "Months")
