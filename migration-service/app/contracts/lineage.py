"""Phase 30: amendment lineage. Turns the contract's committed CPQ amendment orders into ordered change events on
entitlements (D-110, D-136). Pure: works on a Discovery only.

An entitlement is identified by its ROOT CPQ line: the original-order line, or the amendment line that added it ('New').
CPQ amendment lines carry deltas and point at the line they change (SBQQ__RevisedOrderProduct__c); the chain is followed
inside the contract only (R11). Bundle parents of new components are not on the amendment order (CPQ puts only changed
lines there), so they are resolved through the quote line: RequiredBy quote line -> the subscription / asset it upgrades
-> that record's order product (Phase 30a finding).
"""
from dataclasses import dataclass, field

from app.contracts import codes
from app.contracts.discover import Discovery
from app.contracts.validate import Blocker

QTY_ACTIONS = {"Quantity Increase", "Quantity Decrease"}
PARENT_PATHS = (("SBQQ__RequiredBy__r", "SBQQ__UpgradedSubscription__r", "SBQQ__OrderProduct__c"),
                ("SBQQ__RequiredBy__r", "SBQQ__UpgradedAsset__r", "SBQQ__OrderProduct__c"))


@dataclass
class Change:
    source: str                 # CPQ amendment order line Id
    kind: str                   # amend | cancel | add
    product: str                # CPQ Product2Id
    code: str
    root: str                   # entitlement root CPQ line (for add: the line itself)
    parent: str | None          # entitlement root of the bundle parent, if any
    delta: float
    start_qty: float            # entitlement quantity before this change (0 for add)
    service: str
    end: str | None
    cpq_unit: float
    cpq_total: float
    one_time: bool


@dataclass
class AmendmentEvent:
    order: dict
    changes: list[Change] = field(default_factory=list)


def build_events(d: Discovery) -> tuple[list[AmendmentEvent], list[Blocker], list[str]]:
    """Returns (events in replay order, blockers, ignored uncommitted amendment order numbers)."""
    by_id = {line["Id"]: line for line in d.lines}
    original = d.original_order
    qty: dict[str, float] = {}
    parent_of: dict[str, str | None] = {}
    one_time: dict[str, bool] = {}
    for line in d.lines_of(original["Id"]):
        qty[line["Id"]] = line["Quantity"]
        one_time[line["Id"]] = not line.get("SBQQ__Subscription__c")
        req = line.get("SBQQ__RequiredBy__c")
        parent_of[line["Id"]] = req if req in by_id else None
    blockers: list[Blocker] = []
    events: list[AmendmentEvent] = []
    ignored = [o["OrderNumber"] for o in d.amendment_orders if o["Status"] != "Activated"]

    def root_of(line_id: str) -> str | None:
        seen = set()
        while line_id in by_id and by_id[line_id].get("SBQQ__RevisedOrderProduct__c") and line_id not in seen:
            seen.add(line_id)
            line_id = by_id[line_id]["SBQQ__RevisedOrderProduct__c"]
        return line_id if line_id in qty else None

    for o in [o for o in d.amendment_orders if o["Status"] == "Activated"]:
        event = AmendmentEvent(o)
        for line in d.lines_of(o["Id"]):
            code = (line.get("Product2") or {}).get("ProductCode")
            action = line.get("SBQQ__ContractAction__c")
            revised = line.get("SBQQ__RevisedOrderProduct__c")
            base = dict(source=line["Id"], product=line["Product2Id"], code=code, delta=line["Quantity"], service=line["ServiceDate"],
                        end=line.get("EndDate"), cpq_unit=line["UnitPrice"], cpq_total=line["TotalPrice"])
            if revised:
                root = root_of(revised)
                if root is None:
                    blockers.append((codes.LINEAGE_CONFLICT, f"{code}: line {line['Id']} revises a line outside this contract"))
                    continue
                if one_time[root]:
                    blockers.append((codes.AMENDMENT_ON_ONE_TIME, f"{code}: quantity change of a one-time product (line {line['Id']})"))
                    continue
                start, after = qty[root], qty[root] + line["Quantity"]
                if action == "Cancel" or after == 0:
                    if after != 0:
                        blockers.append((codes.LINEAGE_CONFLICT, f"{code}: cancel of {line['Quantity']:g} leaves {after:g}"))
                        continue
                    kind = "cancel"
                elif action in QTY_ACTIONS:
                    kind = "amend"
                else:
                    blockers.append((codes.UNSUPPORTED_CONTRACT_ACTION, f"{code}: contract action '{action}' (line {line['Id']})"))
                    continue
                if after < 0:
                    blockers.append((codes.LINEAGE_CONFLICT, f"{code}: quantity would become {after:g}"))
                    continue
                qty[root] = after
                event.changes.append(Change(kind=kind, root=root, parent=parent_of.get(root), start_qty=start,
                                            one_time=False, **base))
            elif action in (None, "New"):
                parent = _bundle_parent(line, by_id, root_of)
                qty[line["Id"]] = line["Quantity"]
                one_time[line["Id"]] = not line.get("SBQQ__Subscription__c")
                parent_of[line["Id"]] = parent
                event.changes.append(Change(kind="add", root=line["Id"], parent=parent, start_qty=0.0,
                                            one_time=one_time[line["Id"]], **base))
            else:
                blockers.append((codes.UNSUPPORTED_CONTRACT_ACTION, f"{code}: contract action '{action}' (line {line['Id']})"))
        events.append(event)
    return events, blockers, ignored


def _bundle_parent(line: dict, by_id: dict, root_of) -> str | None:
    req = line.get("SBQQ__RequiredBy__c")
    if req in by_id:
        return root_of(req)
    quote_line = line.get("SBQQ__QuoteLine__r") or {}
    for path in PARENT_PATHS:
        node = quote_line
        for step in path[:-1]:
            node = (node or {}).get(step) or {}
        order_product = node.get(path[-1]) if node else None
        if order_product:
            return root_of(order_product)
    return None
