"""Phase 34: a CPQ Draft amendment quote -> a native RCA amendment quote of the migrated RCA contract (user decision
2026-12-07, switch QUOTE_AMENDMENT_ENABLED). Quotes of type 'Quote' never come here: their path is unchanged.

Like RCA's own Amend (Quote 0Q0dN000003OjyLSAS) and the contract replay (app/contracts/load.py):
  Quote.ContractId = the RCA contract migrated from SBQQ__MasterContract__c
  one QuoteAction per changed asset: Amend (quantity change) or Cancel (new quantity 0), SourceAssetId = the RCA asset of
  the entitlement the CPQ line upgrades; one QuoteAction Add for every new product
  QuoteLineItem.Quantity = the CPQ change (SBQQ__EffectiveQuantity__c), StartQuantity = SBQQ__PriorQuantity__c
CPQ lines with no change (effective quantity 0) are left out, as RCA does. Every line carries CPQ_Net_Total__c = the CPQ
net total: the org pricing procedure V2 (Phase 33) sets the line total to it during the reprice, and the reprice checks
every line and the quote subtotal against CPQ (price baseline in Mapping_Snapshot__c, as Phase 19 does).

First release holds (STRUCTURE_NOT_SUPPORTED): bundles, MDQ segments, changes to one-time assets. The CPQ contract must be
migrated first (CONTRACT_NOT_MIGRATED), and the RCA asset must still hold the CPQ prior quantity.
"""
import json
import logging
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.contracts.load import LoadError, _create_many, _errors, _patch
from app.contracts.plan import pin_fields
from app.migration import codes, status
from app.migration.catalog import Catalog
from app.migration.extract import soql_in
from app.migration.quote_plan import SNAPSHOT_VERSION, PriceBaseline
from app.migration.transform import quote_name, transform_quote
from app.migration.validate import QuoteCheck, QuoteError, _default_selling_model, _match_product
from app.migration.values import boolean, number, text
from app.sf import rest
from app.sf.auth import SalesforceClient

log = logging.getLogger("migration.amendment_quote")

CENT = Decimal("0.01")
QUOTE_FIELDS = ["Id", "Name", "SBQQ__Type__c", "SBQQ__Ordered__c", "SBQQ__Uncalculated__c", "SBQQ__NetAmount__c",
                "SBQQ__MasterContract__c", "SBQQ__StartDate__c", "SBQQ__EndDate__c", "CurrencyIsoCode"]
LINE_FIELDS = ["Id", "SBQQ__Quote__c", "SBQQ__Product__c", "SBQQ__Product__r.Name", "SBQQ__Quantity__c", "SBQQ__PriorQuantity__c",
               "SBQQ__EffectiveQuantity__c", "SBQQ__NetPrice__c", "SBQQ__NetTotal__c", "SBQQ__ProrateMultiplier__c",
               "SBQQ__StartDate__c", "SBQQ__EndDate__c", "SBQQ__EffectiveStartDate__c", "SBQQ__EffectiveEndDate__c",
               "SBQQ__UpgradedSubscription__c", "SBQQ__UpgradedAsset__c", "SBQQ__RequiredBy__c", "SBQQ__Bundle__c",
               "SBQQ__SegmentIndex__c", "SBQQ__SegmentKey__c", "SBQQ__SubscriptionPricing__c"]


@dataclass
class Lineage:
    """What one amendment quote needs from Salesforce (discover). Keys are CPQ ids."""
    rca_contract: str | None = None
    sub_root: dict[str, str] = field(default_factory=dict)       # CPQ subscription -> entitlement root CPQ order line
    rca_line: dict[str, dict] = field(default_factory=dict)      # root CPQ order line -> migrated RCA OrderItem
    asset: dict[str, dict] = field(default_factory=dict)         # root CPQ order line -> RCA Asset


@dataclass
class AmendmentQuotePlan:
    header: dict
    lines: list[dict]          # {"source", "action" (Amend|Cancel|Add), "asset", "code", "record"}
    baseline: PriceBaseline
    rca_contract: str
    custom: dict | None = None      # Phase 36: {"mappings": [...], "skipped": [...]}, None when none (never read back)

    def snapshot(self) -> str:
        # "version" first: a basic-mode retry only treats snapshots starting with {"price" as Phase 19 journals.
        payload = {
            "version": SNAPSHOT_VERSION,
            "source": {"id": self.header["Legacy_Quote__c"], "type": "Amendment", "ordered": False},
            "shape": "amendment-quote",
            "amendment": {"contract": self.rca_contract,
                          "lines": [{k: ln[k] for k in ("source", "action", "asset", "code")} for ln in self.lines]},
            "price": self.baseline.as_dict(),
        }
        if self.custom:
            payload["customMappings"] = self.custom["mappings"]
            if self.custom.get("skipped"):
                payload["customMappingsSkipped"] = self.custom["skipped"]
        return json.dumps(payload, indent=1)


def get(row: dict, path: str):
    """Value of a REST row by a dotted path (SBQQ__Product__r.Name)."""
    for part in path.split("."):
        row = row.get(part) if isinstance(row, dict) else None
    return row


def dec(v) -> Decimal | None:
    return None if v is None else number(str(v))


# ---------------------------------------------------------------- Salesforce reads

def fetch(sf: SalesforceClient, quote_ids: list[str], extra_line_fields: list[str] | None = None
          ) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    quotes = {q["Id"]: q for q in rest.query(sf, f"SELECT {', '.join(QUOTE_FIELDS)} FROM SBQQ__Quote__c WHERE Id IN {soql_in(quote_ids)}")}
    lines: dict[str, list[dict]] = {qid: [] for qid in quotes}
    line_fields = list(dict.fromkeys(LINE_FIELDS + list(extra_line_fields or [])))   # Phase 36: custom source fields
    for ln in rest.query(sf, f"SELECT {', '.join(line_fields)} FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c IN {soql_in(quote_ids)} "
                             "ORDER BY SBQQ__Number__c"):
        lines[ln["SBQQ__Quote__c"]].append(ln)
    return quotes, lines


def discover(sf: SalesforceClient, quote: dict, lines: list[dict]) -> Lineage:
    """CPQ subscription -> its order line -> the root of the SBQQ__RevisedOrderProduct__c chain (the line that started the
    entitlement) -> the RCA order line migrated from it (Legacy_CPQ_Order_Item__c, on the RCA contract) -> its RCA asset."""
    out = Lineage()
    master = text(quote.get("SBQQ__MasterContract__c"))
    if not master:
        return out
    # the separate RCA contract made from the master (D-112), or the master itself when migrated in place (Phase 39, D-158)
    contracts = rest.query(sf, f"SELECT Id FROM Contract WHERE Legacy_CPQ_Contract__c IN {soql_in([master])} "
                               f"OR (Id IN {soql_in([master])} AND RCA_Managed__c = true)")
    if len(contracts) != 1:
        return out
    out.rca_contract = contracts[0]["Id"]
    subs = {text(ln.get("SBQQ__UpgradedSubscription__c")) for ln in lines} - {None}
    if not subs:
        return out
    order_line = {s["Id"]: s.get("SBQQ__OrderProduct__c") for s in rest.query(
        sf, f"SELECT Id, SBQQ__OrderProduct__c FROM SBQQ__Subscription__c WHERE Id IN {soql_in(subs)}")}
    revised: dict[str, str | None] = {}
    pending = {v for v in order_line.values() if v}
    for _ in range(25):                                   # chain length = number of amendments
        if not pending:
            break
        rows = rest.query(sf, f"SELECT Id, SBQQ__RevisedOrderProduct__c FROM OrderItem WHERE Id IN {soql_in(pending)}")
        pending = set()
        for r in rows:
            revised[r["Id"]] = r.get("SBQQ__RevisedOrderProduct__c")
            if r.get("SBQQ__RevisedOrderProduct__c") and r["SBQQ__RevisedOrderProduct__c"] not in revised:
                pending.add(r["SBQQ__RevisedOrderProduct__c"])

    def root(line_id: str | None) -> str | None:
        seen = set()
        while line_id and revised.get(line_id) and line_id not in seen:
            seen.add(line_id)
            line_id = revised[line_id]
        return line_id if line_id in revised else None

    out.sub_root = {sub: r for sub, ol in order_line.items() if (r := root(ol))}
    if not out.sub_root:
        return out
    items = rest.query(sf, "SELECT Id, Legacy_CPQ_Order_Item__c, Product2Id, PricebookEntryId, UnitPrice, BillingFrequency2, "
                           f"PeriodBoundary, Order.Pricebook2Id FROM OrderItem WHERE Order.ContractId = '{out.rca_contract}' "
                           f"AND Legacy_CPQ_Order_Item__c IN {soql_in(set(out.sub_root.values()))}")
    out.rca_line = {i["Legacy_CPQ_Order_Item__c"]: i for i in items}
    if not items:
        return out
    by_item = {}
    for s in rest.query(sf, "SELECT ReferenceEntityItemId, AssetAction.AssetId FROM AssetActionSource "
                            f"WHERE ReferenceEntityItemId IN {soql_in([i['Id'] for i in items])}"):
        by_item.setdefault(s["ReferenceEntityItemId"], set()).add(get(s, "AssetAction.AssetId"))
    asset_ids = {a for ids in by_item.values() for a in ids if a}
    assets = {a["Id"]: a for a in rest.query(
        sf, f"SELECT Id, Product2Id, CurrentQuantity, LifecycleEndDate FROM Asset WHERE Id IN {soql_in(asset_ids)}")} if asset_ids else {}
    for cpq_root, item in out.rca_line.items():
        found = by_item.get(item["Id"], set())
        if len(found) == 1 and next(iter(found)) in assets:
            out.asset[cpq_root] = assets[next(iter(found))]
    return out


# ---------------------------------------------------------------- pure planning

def build(quote: dict, lines: list[dict], extracted_quote: dict, lineage: Lineage, catalog: Catalog,
          job_id: str, mappings=None) -> tuple[AmendmentQuotePlan | None, list[QuoteError]]:
    """quote / lines: REST rows (fetch). extracted_quote: the basic Bulk extract row, for the header (transform_quote)."""
    errors: list[QuoteError] = []
    err = lambda code, msg, line=None: errors.append(QuoteError(code, msg, line))  # noqa: E731
    qid = quote["Id"]
    if boolean(quote.get("SBQQ__Ordered__c")):
        err(codes.ALREADY_ORDERED, "The amendment quote is ordered: it is migrated with its contract")
    if boolean(quote.get("SBQQ__Uncalculated__c")):
        err(codes.QUOTE_DATA_NOT_RECONCILABLE, "Run the CPQ calculator before migrating")
    if catalog.migrated.get(qid):
        err(codes.ALREADY_MIGRATED, "An RCA quote with IsMigrated__c = true already exists")
    if not lines:
        err(codes.NO_LINES, "Quote has no lines")
    if not text(quote.get("SBQQ__MasterContract__c")):
        err(codes.STRUCTURE_NOT_SUPPORTED, "Amendment quote has no master contract")
    elif not lineage.rca_contract:
        err(codes.CONTRACT_NOT_MIGRATED, f"Migrate CPQ contract {quote['SBQQ__MasterContract__c']} first (Contracts tab)")
    subtotal = dec(quote.get("SBQQ__NetAmount__c"))
    if subtotal is None:
        err(codes.QUOTE_DATA_NOT_RECONCILABLE, "CPQ net amount is missing")
    if errors:
        return None, errors

    currency = text(quote.get("CurrencyIsoCode")) or "USD"
    planned, totals = [], {}
    pricebook = None
    on_quote = {ln.get("SBQQ__Product__c") for ln in lines}
    for ln in lines:
        lid = ln["Id"]
        name = get(ln, "SBQQ__Product__r.Name") or ln.get("SBQQ__Product__c")
        qty, prior = dec(ln.get("SBQQ__Quantity__c")), dec(ln.get("SBQQ__PriorQuantity__c")) or Decimal(0)
        delta, total = dec(ln.get("SBQQ__EffectiveQuantity__c")), dec(ln.get("SBQQ__NetTotal__c"))
        if qty is None or delta is None or total is None or delta != qty - prior:
            err(codes.QUOTE_DATA_NOT_RECONCILABLE, f"'{name}': quantity, prior quantity, change or net total cannot be read", lid)
            continue
        if text(ln.get("SBQQ__RequiredBy__c")) or boolean(ln.get("SBQQ__Bundle__c")):
            err(codes.STRUCTURE_NOT_SUPPORTED, f"'{name}': bundle lines on amendment quotes are not supported yet", lid)
            continue
        if text(ln.get("SBQQ__SegmentKey__c")) or (dec(ln.get("SBQQ__SegmentIndex__c")) or 0) > 1:
            err(codes.STRUCTURE_NOT_SUPPORTED, f"'{name}': MDQ segments on amendment quotes are not supported yet", lid)
            continue
        if text(ln.get("SBQQ__UpgradedAsset__c")):
            err(codes.STRUCTURE_NOT_SUPPORTED, f"'{name}': changes to one-time (asset) products are not supported", lid)
            continue
        if delta == 0:
            if total.quantize(CENT) != 0:
                err(codes.QUOTE_DATA_NOT_RECONCILABLE, f"'{name}': unchanged line with net total {total}", lid)
            continue                                       # RCA amendment quotes carry only changed lines
        start = text(ln.get("SBQQ__EffectiveStartDate__c") or ln.get("SBQQ__StartDate__c") or quote.get("SBQQ__StartDate__c"))
        end = text(ln.get("SBQQ__EffectiveEndDate__c") or ln.get("SBQQ__EndDate__c") or quote.get("SBQQ__EndDate__c"))
        pin = float(total.quantize(CENT, ROUND_HALF_UP))
        sub = text(ln.get("SBQQ__UpgradedSubscription__c"))
        if sub:
            cpq_root = lineage.sub_root.get(sub)
            rca, asset = lineage.rca_line.get(cpq_root or ""), lineage.asset.get(cpq_root or "")
            if not rca or not asset:
                err(codes.ASSET_NOT_FOUND, f"'{name}': no migrated RCA asset for CPQ subscription {sub}", lid)
                continue
            if dec(asset.get("CurrentQuantity")) != prior:
                err(codes.QUOTE_DATA_NOT_RECONCILABLE, f"'{name}': RCA asset {asset['Id']} has quantity "
                    f"{asset.get('CurrentQuantity')}, CPQ prior quantity is {prior}", lid)
                continue
            asset_end = text(asset.get("LifecycleEndDate"))
            if end and asset_end and asset_end[:10] != end[:10]:
                err(codes.QUOTE_DATA_NOT_RECONCILABLE, f"'{name}': CPQ end date {end} differs from the RCA asset end {asset_end[:10]}", lid)
                continue
            pricebook = pricebook or get(rca, "Order.Pricebook2Id")
            action = "Cancel" if qty == 0 else "Amend"
            record = {"Product2Id": rca["Product2Id"], "PricebookEntryId": rca["PricebookEntryId"], "Quantity": float(delta),
                      "StartQuantity": float(prior), "UnitPrice": rca.get("UnitPrice"), "StartDate": start,
                      "EndDate": (end or asset_end or "")[:10] or None,
                      "BillingFrequency": rca.get("BillingFrequency2") or "Annual",
                      "PeriodBoundary": rca.get("PeriodBoundary") or "Anniversary"}
            planned.append({"source": lid, "action": action, "asset": asset["Id"], "code": name, "record": record, "pin": pin})
        else:
            if delta < 0:
                err(codes.QUOTE_DATA_NOT_RECONCILABLE, f"'{name}': new line with a negative quantity", lid)
                continue
            product, problem = _match_product(ln.get("SBQQ__Product__c"), name, on_quote, catalog)
            if problem:
                err(codes.PRODUCT_NOT_MAPPED, f"Product '{name}': {problem}", lid)
                continue
            psm, model_type, problem = _default_selling_model(product, catalog)
            if problem:
                err(codes.PBE_NOT_FOUND, f"Product '{name}': {problem}", lid)
                continue
            recurring = model_type not in (None, "OneTime")
            if recurring != bool(text(ln.get("SBQQ__SubscriptionPricing__c"))):
                err(codes.STRUCTURE_NOT_SUPPORTED, f"'{name}': CPQ and RCA disagree on recurring vs one-time", lid)
                continue
            planned.append({"source": lid, "action": "Add", "asset": None, "code": name, "pin": pin, "product": product,
                            "psm": psm, "record": {"Product2Id": product, "Quantity": float(delta), "StartDate": start,
                                                   "UnitPrice": float(_start_unit_price(ln, recurring)), **(
                                                       {"EndDate": end, "BillingFrequency": "Annual", "PeriodBoundary": "Anniversary"}
                                                       if recurring else {})}})
        totals[lid] = total
    if not errors and not planned:
        err(codes.NO_LINES, "The amendment quote changes nothing")
    if errors:
        return None, errors

    pricebook = pricebook or text(extracted_quote.get("SBQQ__PricebookId__c")) or catalog.std_pricebook_id
    for p in planned:
        if p["action"] == "Add":
            pbe = catalog.pbe.get((p["product"], pricebook, currency, p["psm"])) or catalog.pbe.get(
                (p["product"], catalog.std_pricebook_id, currency, p["psm"]))
            if not pbe:
                err(codes.PBE_NOT_FOUND, f"Product '{p['code']}': no active {currency} price book entry for its selling model", p["source"])
            p["record"]["PricebookEntryId"] = pbe
    scale = catalog.currency_scales.get(currency, 2)
    quantum = Decimal(1).scaleb(-scale)
    lines_sum = sum(totals.values(), Decimal(0)).quantize(quantum, ROUND_HALF_UP)
    if lines_sum != subtotal.quantize(quantum, ROUND_HALF_UP):
        err(codes.QUOTE_DATA_NOT_RECONCILABLE, f"CPQ net amount {subtotal} is not the sum of the changed lines ({lines_sum})")
    if errors:
        return None, errors

    header, _ = transform_quote(extracted_quote, QuoteCheck(pricebook_id=pricebook), job_id)
    header.pop("Adjustment__c", None)
    header.update(ContractId=lineage.rca_contract, IsMigrated__c=False, Name=quote_name(extracted_quote))
    header = {k: v for k, v in header.items() if v is not None}
    skipped: list[str] = []
    if mappings:                                          # Phase 36: custom values (header from the Bulk extract row)
        header.update(mappings.values("quote", extracted_quote, skipped=skipped))
    by_id = {ln["Id"]: ln for ln in lines}
    out = []
    for p in planned:
        final = (Decimal(str(p["pin"])) / Decimal(str(p["record"]["Quantity"]))).quantize(CENT, ROUND_HALF_UP)
        record = {**{k: v for k, v in p["record"].items() if v is not None}, "Legacy_Quote_Line__c": p["source"],
                  **pin_fields(p["pin"], p["record"]["Quantity"]), "CPQ_Final_Price__c": float(final)}
        if mappings:                                      # every planned line, Cancel lines included
            record.update(mappings.values("quote_line", by_id.get(p["source"], {}), skipped=skipped))
        out.append({"source": p["source"], "action": p["action"], "asset": p["asset"], "code": p["code"], "record": record})
    custom = mappings.summary(("quote", "quote_line"), skipped) if mappings else None
    return AmendmentQuotePlan(header, out, PriceBaseline(currency, scale, subtotal, totals), lineage.rca_contract,
                              custom), []


def _start_unit_price(ln: dict, recurring: bool) -> Decimal:
    """Only a starting value: the pricing procedure sets the line total from CPQ_Net_Total__c. CPQ's per-term unit price is
    the net price before proration (net price / prorate multiplier)."""
    price = dec(ln.get("SBQQ__NetPrice__c")) or Decimal(0)
    prorate = dec(ln.get("SBQQ__ProrateMultiplier__c"))
    if recurring and prorate:
        price = price / prorate
    return price.quantize(CENT, ROUND_HALF_UP)


# ---------------------------------------------------------------- write

def load(sf: SalesforceClient, plan: AmendmentQuotePlan) -> tuple[str, int]:
    """Quote (IsMigrated__c false) -> QuoteActions -> QuoteLineItems -> IsMigrated__c true. A leftover unfinished RCA quote
    of an earlier attempt is deleted first; on any failure the new quote is deleted again (like load stage C)."""
    legacy = plan.header["Legacy_Quote__c"]
    for old in rest.query(sf, f"SELECT Id, IsMigrated__c FROM Quote WHERE Legacy_Quote__c IN {soql_in([legacy])}"):
        if old.get("IsMigrated__c"):
            raise LoadError(codes.ALREADY_MIGRATED, f"RCA quote {old['Id']} already exists")
        _delete(sf, old["Id"])
    quote_id = _create_many(sf, "Quote", [plan.header])[0]
    try:
        keys = list(dict.fromkeys((ln["action"], ln["asset"]) for ln in plan.lines))
        action_ids = dict(zip(keys, _create_many(sf, "QuoteAction", [
            {"QuoteId": quote_id, "Type": action, **({"SourceAssetId": asset} if asset else {})} for action, asset in keys])))
        rows = [{**ln["record"], "QuoteId": quote_id, "QuoteActionId": action_ids[(ln["action"], ln["asset"])]} for ln in plan.lines]
        for start in range(0, len(rows), rest.BATCH):
            _create_many(sf, "QuoteLineItem", rows[start:start + rest.BATCH])
        _patch(sf, "Quote", quote_id, {"IsMigrated__c": True}, codes.SF_LOAD_ERROR)
    except Exception:
        try:
            _delete(sf, quote_id)
        except Exception:  # noqa: BLE001
            log.exception("amendment quote %s: compensation delete of %s failed", legacy, quote_id)
        raise
    return quote_id, len(rows)


def _delete(sf: SalesforceClient, record_id: str) -> None:
    r = sf.request("DELETE", f"sobjects/Quote/{record_id}")
    if r.status_code >= 300 and r.status_code != 404:
        raise LoadError(codes.COMPENSATION_FAILED, f"Quote {record_id} delete failed: {_errors(r.json() if r.content else r.text)}")


# ---------------------------------------------------------------- worker step

def migrate(sf: SalesforceClient, job_by_quote: dict[str, str], extracted_quotes: dict[str, dict], catalog: Catalog,
            finalize, mappings=None) -> None:
    """Validate, plan and load the chunk's CPQ amendment quotes; writes every job's final status through finalize.
    mappings (Phase 36): the batch's custom mappings, applied to the header and every line."""
    quotes, lines = fetch(sf, list(job_by_quote), mappings.source_fields("SBQQ__QuoteLine__c") if mappings else None)
    for qid, job_id in job_by_quote.items():
        result = {"Id": job_id, "Status__c": "Failed", "Migrated_Line_Count__c": 0,
                  "Source_Line_Count__c": len(lines.get(qid, []))}
        try:
            if qid not in quotes or qid not in extracted_quotes:
                result.update(Error_Code__c=codes.UNEXPECTED, Error_Message__c=f"CPQ quote {qid} not found")
            else:
                status.set_stage(sf, [job_id], "Transforming")
                plan, errors = build(quotes[qid], lines[qid], extracted_quotes[qid], discover(sf, quotes[qid], lines[qid]),
                                     catalog, job_id, mappings)
                if errors:
                    check = QuoteCheck(errors=errors)
                    result.update(Error_Code__c=check.error_code, Error_Message__c=check.error_message())
                else:
                    status.set_stage(sf, [job_id], "Loading")
                    rca_quote, count = load(sf, plan)
                    result.update(Status__c="Succeeded", RCA_Quote__c=rca_quote, Migrated_Line_Count__c=count,
                                  Mapping_Snapshot__c=plan.snapshot(), Error_Code__c=None, Error_Message__c=None)
                    log.info("amendment quote %s -> RCA quote %s (%d lines) on contract %s", qid, rca_quote, count, plan.rca_contract)
        except LoadError as e:
            result.update(Error_Code__c=e.code, Error_Message__c=str(e))
        except (ValueError, ArithmeticError) as e:
            result.update(Error_Code__c=codes.QUOTE_DATA_NOT_RECONCILABLE, Error_Message__c=f"{type(e).__name__}: {e}")
        result["Completed_At__c"] = status.now()
        finalize([result])
