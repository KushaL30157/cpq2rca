"""RCA catalog lookups used by validate.py. Built from the Bulk extract rows (Phase 11). Pure, no I/O."""
from dataclasses import dataclass, field

from app.migration.values import boolean, text


@dataclass
class Catalog:
    std_pricebook_id: str
    rca_by_legacy: dict[str, list[str]] = field(default_factory=dict)      # CPQ product Id -> RCA product Ids
    products_by_name: dict[str, list[str]] = field(default_factory=dict)   # Name -> Product2 Ids (any product)
    psmo_by_product: dict[str, list[tuple[str, str, bool]]] = field(default_factory=dict)  # -> [(psmId, SellingModelType, isDefault)]
    pbe: dict[tuple[str, str, str, str | None], str] = field(default_factory=dict)        # (product, pricebook, currency, psm) -> PBE Id
    migrated: dict[str, bool] = field(default_factory=dict)               # Legacy_Quote__c -> IsMigrated__c

    existing_quotes: dict[str, dict] = field(default_factory=dict)
    selling_terms: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    components: dict[tuple[str, str], list[dict]] = field(default_factory=dict)
    attribute_definitions: dict[str, dict] = field(default_factory=dict)
    attribute_picklists: dict[str, dict] = field(default_factory=dict)
    currency_scales: dict[str, int] = field(default_factory=dict)
    ambiguous_pbe: set[tuple[str, str, str, str | None]] = field(default_factory=set)
    ramp_eligible: dict[str, bool] = field(default_factory=dict)
    selling_model_policies: dict[tuple[str, str], str] = field(default_factory=dict)
    proration_policies: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, std_pricebook_id: str, products: list[dict], psmos: list[dict],
                  pbes: list[dict], rca_quotes: list[dict]) -> "Catalog":
        c = cls(std_pricebook_id=std_pricebook_id)
        for p in products:
            c.products_by_name.setdefault(p["Name"], []).append(p["Id"])
            legacy = text(p.get("Legacy_CPQ_Product__c"))
            if legacy:
                c.rca_by_legacy.setdefault(legacy, []).append(p["Id"])
            if "CanRamp" in p:
                c.ramp_eligible[p["Id"]] = boolean(p["CanRamp"])
        for o in psmos:
            c.psmo_by_product.setdefault(o["Product2Id"], []).append(
                (o["ProductSellingModelId"], o.get("ProductSellingModel.SellingModelType", ""), boolean(o.get("IsDefault"))))
            c.selling_terms[o["ProductSellingModelId"]] = (
                text(o.get("ProductSellingModel.PricingTerm")),
                text(o.get("ProductSellingModel.PricingTermUnit")),
            )
            if policy_id := text(o.get("ProrationPolicyId")):
                c.selling_model_policies[o["Product2Id"], o["ProductSellingModelId"]] = policy_id
        for e in pbes:
            if boolean(e.get("IsActive", "true")):
                key = (e["Product2Id"], e["Pricebook2Id"], e["CurrencyIsoCode"], text(e.get("ProductSellingModelId")))
                if key in c.pbe and c.pbe[key] != e["Id"]:
                    c.ambiguous_pbe.add(key)
                c.pbe[key] = e["Id"]
        for q in rca_quotes:
            c.migrated[q["Legacy_Quote__c"]] = boolean(q.get("IsMigrated__c"))
            c.existing_quotes[q["Legacy_Quote__c"]] = q
        return c
