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

    @classmethod
    def from_rows(cls, std_pricebook_id: str, products: list[dict], psmos: list[dict],
                  pbes: list[dict], rca_quotes: list[dict]) -> "Catalog":
        c = cls(std_pricebook_id=std_pricebook_id)
        for p in products:
            c.products_by_name.setdefault(p["Name"], []).append(p["Id"])
            legacy = text(p.get("Legacy_CPQ_Product__c"))
            if legacy:
                c.rca_by_legacy.setdefault(legacy, []).append(p["Id"])
        for o in psmos:
            c.psmo_by_product.setdefault(o["Product2Id"], []).append(
                (o["ProductSellingModelId"], o.get("ProductSellingModel.SellingModelType", ""), boolean(o.get("IsDefault"))))
        for e in pbes:
            if boolean(e.get("IsActive", "true")):
                key = (e["Product2Id"], e["Pricebook2Id"], e["CurrencyIsoCode"], text(e.get("ProductSellingModelId")))
                c.pbe[key] = e["Id"]
        for q in rca_quotes:
            c.migrated[q["Legacy_Quote__c"]] = boolean(q.get("IsMigrated__c"))
        return c
