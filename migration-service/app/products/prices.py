"""Plan price book mappings and model-aware prices with standard-price prerequisites."""
from collections import defaultdict
import json

from app.migration.values import boolean, fmt, number


def _book_id(value):
    return (value or "")[:15]


def plan_prices(plan):
    books = plan.data.rows("Pricebook2")
    by_id = {_book_id(r["Id"]): r for r in books}
    standards = [r for r in books if boolean(r["IsStandard"])]
    standard = standards[0] if len(standards) == 1 else None
    targets = {}
    created_names = set()
    for mapping in sorted(plan.config.price_books, key=lambda m: m.source_id):
        source_id = _book_id(mapping.source_id)
        source = by_id.get(source_id)
        if not source:
            plan.issue("PRICEBOOK_MISSING", f"Source price book {mapping.source_id} is missing")
            continue
        if boolean(source["IsStandard"]) and mapping.mode != "reuse":
            plan.issue("PRICEBOOK_MISSING", "The Standard Price Book can only be reused")
            continue
        target = source if mapping.mode == "reuse" else by_id.get(_book_id(mapping.target_id))
        values = {}
        if mapping.mode == "create":
            name = mapping.name or source["Name"]
            if name.casefold() in created_names:
                plan.issue("PRICEBOOK_CONFLICT", f"Multiple create mappings use price book name {name!r}")
                continue
            created_names.add(name.casefold())
            candidates = [r for r in books if not boolean(r["IsStandard"]) and r["Name"].casefold() == name.casefold()]
            if any(r["Id"] == source["Id"] for r in candidates) or len(candidates) > 1:
                plan.issue("PRICEBOOK_CONFLICT", f"Choose a distinct, unambiguous price book name for {name!r}")
                continue
            values = {f: source[f] for f in ("Description", "CurrencyIsoCode", "ValidFrom", "ValidTo")
                      if source.get(f) not in (None, "")}
            values.update(Name=name, IsActive=boolean(source["IsActive"]))
            if candidates:
                target = candidates[0]
                if any(target.get(k) != v for k, v in values.items()):
                    plan.issue("PRICEBOOK_CONFLICT", f"Existing price book {name!r} differs from the proposed values")
                    continue
        if (not target and not values) or (target and not boolean(target["IsActive"])):
            plan.issue("PRICEBOOK_MISSING", f"Target for {source['Name']!r} is missing or inactive")
            continue
        if values and not values["IsActive"]:
            plan.issue("PRICEBOOK_MISSING", f"Source price book {source['Name']!r} is inactive")
            continue
        key = f"pricebook:{target['Id']}" if target else f"pricebook:new:{values['Name'].casefold()}"
        if key in plan.changes and plan.changes[key].source_id != source["Id"]:
            key = f"pricebook:{source['Id']}:to:{target['Id']}"
        plan.add(80, key, "Pricebook2", "Pricebook2", source["Id"], "", {} if target else values, existing=target)
        targets[source_id] = (target["Id"] if target else {"ref": key}, target)
        plan.price_book_targets[source["Id"]] = targets[source_id][0]

    if not plan.config.include_price_entries:
        for pid in plan.products:
            plan.pending[pid].add("PRICE_ENTRIES_NOT_SELECTED")
        return
    _Entries(plan, targets, standard).plan_rows()


def entry_values(entry, product, book, model):
    fields = {"Product2Id": product, "Pricebook2Id": book, "ProductSellingModelId": model,
              "UnitPrice": fmt(number(entry.get("UnitPrice"))), "IsActive": boolean(entry.get("IsActive"))}
    currency = entry.get("CurrencyIsoCode")
    if currency:
        fields["CurrencyIsoCode"] = currency
    return fields


def entry_key(product, book, model, currency):
    def identity(value):
        return json.dumps(value, sort_keys=True) if isinstance(value, dict) else value or ""

    return tuple(identity(v) for v in (product, book, model, currency))


class _Entries:
    def __init__(self, plan, targets, standard):
        self.plan, self.targets, self.standard = plan, targets, standard
        self.existing = defaultdict(list)
        self.source_standard = defaultdict(list)
        self.wanted = defaultdict(list)
        for row in plan.data.rows("PricebookEntry"):
            key = entry_key(row["Product2Id"], row["Pricebook2Id"], row.get("ProductSellingModelId"),
                            row.get("CurrencyIsoCode"))
            self.existing[key].append(row)
        for row in plan.data.source_entries:
            key = (row["Product2Id"], row.get("CurrencyIsoCode") or "")
            if standard and row["Pricebook2Id"] == standard["Id"]:
                self.source_standard[key].append(row)

    def plan_rows(self):
        plan = self.plan
        mapped = defaultdict(list)
        for row in sorted(plan.data.source_entries, key=lambda r: r["Id"]):
            pid = row["Product2Id"]
            if pid not in plan.products or _book_id(row["Pricebook2Id"]) not in self.targets:
                continue
            mapped[pid].append(row)
        for pid in sorted(plan.products):
            plan.source_details[pid]["priceEntries"] = mapped[pid]
            plan.source_details[pid]["standardSourcePrices"] = [
                row for (owner, _), rows in self.source_standard.items() if owner == pid for row in rows
            ]
            if not any(boolean(row["IsActive"]) for row in mapped[pid]):
                plan.pending[pid].add("NO_ACTIVE_SOURCE_PRICE")
            for row in mapped[pid]:
                self.collect(pid, row)
        self.prerequisites()
        for key in sorted(self.wanted):
            self.entry(key, self.wanted[key])

    def collect(self, pid, row):
        plan = self.plan
        if number(row["UnitPrice"]) is None:
            plan.issue("PBE_CONFLICT", "Source price is missing or is not numeric", pid, row["Id"])
            return
        model = plan.models.get(pid)
        if not model:
            return
        product = plan.relation(pid, "id")
        book, _ = self.targets[_book_id(row["Pricebook2Id"])]
        key = entry_key(product, book, model["id"], row.get("CurrencyIsoCode"))
        self.wanted[key].append((pid, row, product, book, model["id"], False))

    def prerequisites(self):
        groups = defaultdict(list)
        for rows in list(self.wanted.values()):
            for candidate in rows:
                pid, entry, product, book, model, _ = candidate
                if pid in self.plan.existing:
                    continue
                if not self.standard or not boolean(self.standard["IsActive"]):
                    self.plan.issue("PRICEBOOK_MISSING", "An active Standard Price Book is required", pid, entry["Id"])
                    continue
                if book != self.standard["Id"]:
                    self.plan.add(80, f"pricebook:{self.standard['Id']}", "Pricebook2", "Pricebook2",
                                  self.standard["Id"], "", existing=self.standard)
                    groups[(pid, entry.get("CurrencyIsoCode") or "")].append(candidate)
        for (pid, currency), rows in sorted(groups.items()):
            _, _, product, _, model, _ = rows[0]
            key = entry_key(product, self.standard["Id"], model, currency)
            synthetic = False
            if key in self.existing:
                standards = self.existing[key]
            elif key in self.wanted:
                standards = [r[1] for r in self.wanted[key]]
            else:
                source = self.source_standard.get((pid, currency), [])
                standards = source or [r[1] for r in rows]
                # Distinct custom prices are fine when CPQ supplies a standard
                # price. Without one, different fallback values are ambiguous.
                prices = {number(r["UnitPrice"]) for r in standards}
                if len(prices) != 1 or None in prices:
                    self.plan.issue("PBE_CONFLICT", "No unambiguous standard price for this currency", pid)
                    continue
                entry = dict(min(standards, key=lambda r: r["Id"]), IsActive=True, UseStandardPrice=False)
                self.wanted[key].append((pid, entry, product, self.standard["Id"], model, True))
                synthetic = True
            if not any(boolean(r["IsActive"]) for r in standards) and not synthetic:
                self.plan.issue("PBE_CONFLICT", "The matching standard entry is inactive", pid)
            for _, row, *_ in rows:
                if boolean(row.get("UseStandardPrice")) and any(
                    number(r["UnitPrice"]) != number(row["UnitPrice"]) for r in standards
                ):
                    self.plan.issue("PBE_CONFLICT", "Inherited custom price differs from the standard price", pid, row["Id"])

    def entry(self, key, candidates):
        plan = self.plan
        pid, row, product, book, model, synthetic = candidates[0]
        standard = bool(self.standard and book == self.standard["Id"])
        signatures = {_price_signature(r[1], standard) for r in candidates}
        if len(signatures) != 1:
            plan.issue("PBE_CONFLICT", "Conflicting prices or flags map to the same target entry", pid, row["Id"])
            return
        matches = self.existing.get(key, [])
        if len(matches) > 1:
            plan.issue("PBE_CONFLICT", "Multiple existing prices match the product, price book, currency and model",
                       pid, row["Id"])
            return
        target = matches[0] if matches else None
        fields = entry_values(row, product, book, model)
        for _, source, *_ in candidates:
            suffix = ":standard" if synthetic else ""
            entry_id = f"entry:{source['Id']}{suffix}"
            if target:
                if _price_signature(target, standard) != _price_signature(row, standard):
                    plan.pending[pid].add("EXISTING_PRICE_DIFFERS")
                    plan.issue("EXISTING_PRICE_DIFFERS", "Existing price or flags differ and will be preserved", pid,
                               source["Id"], severity="warning")
                plan.add(81 if standard else 82, entry_id, "PricebookEntry", "PricebookEntry", source["Id"], pid,
                         existing=target)
            elif pid in plan.existing:
                plan.pending[pid].add("EXISTING_PRICE_MISSING")
                plan.issue("EXISTING_PRICE_MISSING", "Reused product has no compatible entry in the mapped book", pid,
                           source["Id"], severity="warning")
                plan.add(82, entry_id, "PricebookEntry", "PricebookEntry", source["Id"], pid, action="skip",
                         reason="Preserve prices on the reused product")
            else:
                # All equivalent source entries share one target write.
                primary = f"entry:{row['Id']}{suffix}"
                if entry_id == primary:
                    plan.add(81 if standard else 82, primary, "PricebookEntry", "PricebookEntry", row["Id"], pid,
                             fields, reason="Required standard price" if synthetic else "No matching price entry")
                    if not standard and boolean(row.get("UseStandardPrice")):
                        # UnitPrice is required for creation and read-only once
                        # the entry inherits its price from the standard book.
                        plan.add(83, f"inherit-price:{row['Id']}", "PricebookEntry", "PricebookEntry", row["Id"], pid,
                                 {"Id": {"ref": primary}, "UseStandardPrice": True}, action="update",
                                 reason="Inherit the matching standard price after creation")
                else:
                    plan.add(84, entry_id, "PricebookEntry", "PricebookEntry", source["Id"], pid,
                             {"Id": {"ref": primary}}, action="reuse", reason="Equivalent entry in this plan")


def _price_signature(row, standard):
    return (number(row.get("UnitPrice")), boolean(row.get("IsActive")),
            False if standard else boolean(row.get("UseStandardPrice")))
