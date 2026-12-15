"""READ-ONLY discovery of one CPQ contract (Phase 22 rules R1-R11, verified on #00000100 and the Phase 23 fixtures).

R1  original order   = Order whose SBQQ__Quote__c = Contract.SBQQ__Quote__c
R2  amendment orders = Orders of quotes with SBQQ__MasterContract__c = the contract (renewal quotes excluded)
R3  Contract.SBQQ__Order__c is ignored (CPQ moves it to the latest order)
R5  all lines of the discovered orders, plus any line whose SBQQ__Contract__c is the contract (completeness)
R6  subscriptions by contract (completeness check against the discovered lines)
R11 REVISES links are never followed out of the contract
"""
from dataclasses import dataclass, field

from app.contracts.soql import lit, query_in
from app.sf import rest
from app.sf.auth import SalesforceClient

CONTRACT_FIELDS = ("Id, ContractNumber, AccountId, StartDate, EndDate, ContractTerm, Status, SBQQ__Quote__c, "
                   "SBQQ__Quote__r.SBQQ__Type__c, Legacy_CPQ_Contract__c, Migrated_To_RCA_Contract__c, RCA_Managed__c")
QUOTE_FIELDS = ("Id, Name, SBQQ__Type__c, SBQQ__Ordered__c, SBQQ__MasterContract__c, SBQQ__PrimaryContact__c, "
                "SBQQ__Opportunity2__c")   # Phase 39: the RCA order's OpportunityId (D-159)
ORDER_FIELDS = ("Id, OrderNumber, Status, Type, EffectiveDate, Pricebook2Id, CurrencyIsoCode, SBQQ__Contracted__c, SBQQ__Quote__c, "
                "BillingStreet, BillingCity, BillingState, BillingPostalCode, BillingCountry, ShippingStreet, ShippingCity, "
                "ShippingState, ShippingPostalCode, ShippingCountry, BillToContactId, ShipToContactId")
LINE_FIELDS = ("Id, OrderId, Product2Id, Product2.ProductCode, Quantity, UnitPrice, TotalPrice, ServiceDate, EndDate, "
               "SBQQ__Contract__c, SBQQ__Subscription__c, SBQQ__Asset__c, SBQQ__RequiredBy__c, SBQQ__RevisedOrderProduct__c, "
               "SBQQ__ContractAction__c, SBQQ__QuoteLine__r.SBQQ__SegmentIndex__c, SBQQ__QuoteLine__r.SBQQ__Number__c, "
               "SBQQ__SegmentIndex__c, SBQQ__SegmentKey__c, "   # Phase 31: MDQ series
               # Phase 30: bundle parent of a component added by an amendment (not on the amendment order itself)
               "SBQQ__QuoteLine__r.SBQQ__RequiredBy__r.SBQQ__UpgradedSubscription__r.SBQQ__OrderProduct__c, "
               "SBQQ__QuoteLine__r.SBQQ__RequiredBy__r.SBQQ__UpgradedAsset__r.SBQQ__OrderProduct__c")
SUB_FIELDS = "Id, Name, SBQQ__OrderProduct__c, SBQQ__Quantity__c, SBQQ__SegmentIndex__c, SBQQ__RevisedSubscription__c"


@dataclass
class Discovery:
    contract_id: str
    contract: dict | None = None
    quotes: list[dict] = field(default_factory=list)            # original + master-contract quotes
    excluded_quotes: list[dict] = field(default_factory=list)   # renewal quotes (never migrated)
    original_orders: list[dict] = field(default_factory=list)   # R1 (exactly one expected)
    amendment_orders: list[dict] = field(default_factory=list)  # R2
    lines: list[dict] = field(default_factory=list)             # R5
    subscriptions: list[dict] = field(default_factory=list)     # R6
    primary_contact: str | None = None

    @property
    def original_order(self) -> dict | None:
        return self.original_orders[0] if len(self.original_orders) == 1 else None

    def lines_of(self, order_id: str) -> list[dict]:
        return [line for line in self.lines if line["OrderId"] == order_id]

    def summary(self) -> dict:
        return {"contract": self.contract and self.contract.get("ContractNumber"),
                "originalOrders": [o["OrderNumber"] for o in self.original_orders],
                "amendmentOrders": [o["OrderNumber"] for o in self.amendment_orders],
                "excludedQuotes": [q["Name"] for q in self.excluded_quotes],
                "lines": len(self.lines), "subscriptions": len(self.subscriptions)}


def _with(fields: str, extra: list[str] | None) -> str:
    """Phase 36: the custom-mapping source fields added to a field list (no duplicates)."""
    names = [f.strip() for f in fields.split(",")]
    return ", ".join(dict.fromkeys(names + list(extra or [])))


def discover(sf: SalesforceClient, contract_id: str, extra: dict[str, list[str]] | None = None) -> Discovery:
    """extra (Phase 36): custom-mapping source fields per object (Contract, Order, OrderItem)."""
    extra = extra or {}
    contract_fields = _with(CONTRACT_FIELDS, extra.get("Contract"))
    order_fields = _with(ORDER_FIELDS, extra.get("Order"))
    line_fields = _with(LINE_FIELDS, extra.get("OrderItem"))
    d = Discovery(contract_id)
    rows = rest.query(sf, f"SELECT {contract_fields} FROM Contract WHERE Id = '{lit(contract_id)}'")
    if not rows:
        return d
    c = d.contract = rows[0]
    if not c.get("SBQQ__Quote__c"):
        return d
    quotes = rest.query(sf, f"SELECT {QUOTE_FIELDS} FROM SBQQ__Quote__c WHERE Id = '{lit(c['SBQQ__Quote__c'])}' "
                            f"OR SBQQ__MasterContract__c = '{lit(contract_id)}'")
    original_quote = c["SBQQ__Quote__c"]
    d.quotes = [q for q in quotes if q["Id"] == original_quote or q.get("SBQQ__Type__c") != "Renewal"]
    d.excluded_quotes = [q for q in quotes if q not in d.quotes]
    d.excluded_quotes += rest.query(sf, f"SELECT {QUOTE_FIELDS} FROM SBQQ__Quote__c WHERE "
                                        f"SBQQ__Opportunity2__r.SBQQ__RenewedContract__c = '{lit(contract_id)}'")
    d.primary_contact = next((q.get("SBQQ__PrimaryContact__c") for q in quotes if q["Id"] == original_quote), None)
    orders = query_in(sf, f"SELECT {order_fields} FROM Order WHERE SBQQ__Quote__c IN {{ids}} ORDER BY EffectiveDate, CreatedDate",
                      [q["Id"] for q in d.quotes])
    d.original_orders = [o for o in orders if o["SBQQ__Quote__c"] == original_quote]
    d.amendment_orders = [o for o in orders if o["SBQQ__Quote__c"] != original_quote]
    order_ids = [o["Id"] for o in orders]
    lines = query_in(sf, f"SELECT {line_fields} FROM OrderItem WHERE OrderId IN {{ids}}", order_ids)
    known = {line["Id"] for line in lines}
    lines += [line for line in rest.query(sf, f"SELECT {line_fields} FROM OrderItem WHERE SBQQ__Contract__c = '{lit(contract_id)}'")
              if line["Id"] not in known]
    d.lines = lines
    d.subscriptions = rest.query(sf, f"SELECT {SUB_FIELDS} FROM SBQQ__Subscription__c WHERE SBQQ__Contract__c = '{lit(contract_id)}'")
    return d
