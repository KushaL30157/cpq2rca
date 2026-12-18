"""Phase 36 (D-152): the rules a custom mapping must pass. Pure functions over field describes, so they test offline.

A custom mapping adds one RCA field that the built-in mapping (catalog.py) does not write, on one of the 1:1 object
pairs below. It is either a Field Copy (the CPQ source value, unchanged) or a Constant. check() reports every failing
rule, not only the first one, and returns the describes it used (stored on the record as the validation snapshot).
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from app.mappings import catalog

FIELD_COPY, CONSTANT = "Field Copy", "Constant"
KINDS = (FIELD_COPY, CONSTANT)
MAX_CONSTANT = 255
MAX_DESCRIPTION = 255


@dataclass(frozen=True)
class Pair:
    key: str
    picklist: str            # Migration_Field_Mapping__c.Pair__c value
    partition: str           # catalog partition key
    migration: str           # Migration_Field_Mapping__c.Migration__c value
    source_object: str
    target_object: str


PAIRS: dict[str, Pair] = {p.key: p for p in (
    Pair("quote", "SBQQ__Quote__c to Quote", "quote", "Quote", "SBQQ__Quote__c", "Quote"),
    Pair("quote_line", "SBQQ__QuoteLine__c to QuoteLineItem", "quote", "Quote", "SBQQ__QuoteLine__c", "QuoteLineItem"),
    Pair("contract", "Contract to Contract", "contract", "Contract", "Contract", "Contract"),
    Pair("order", "Order to Order", "contract", "Contract", "Order", "Order"),
    Pair("order_item", "OrderItem to OrderItem", "contract", "Contract", "OrderItem", "OrderItem"),
    Pair("product", "Product2 to Product2", "product", "Product", "Product2", "Product2"),
)}
PAIR_BY_PICKLIST = {p.picklist: p for p in PAIRS.values()}

# Field types (describe "type")
TEXT = {"string", "textarea"}
TEXT_LIKE = TEXT | {"email", "phone", "url", "combobox"}
NUMBER = {"double", "currency", "percent", "int", "long"}
INTEGER = {"int", "long"}
TARGET_TYPES = TEXT_LIKE | NUMBER | {"picklist", "date", "datetime", "boolean"}
SOURCE_TYPES = TARGET_TYPES

RESERVED_PREFIXES = ("SBQQ__", "blng__", "Legacy_", "Migrat", "CPQ_", "RLM_")
# Pricing, lifecycle and system fields that RCA pricing, activation or the platform own (common to every target).
RESERVED_FIELDS = {
    "Id", "IsDeleted", "Name", "OwnerId", "CreatedDate", "CreatedById", "LastModifiedDate", "LastModifiedById",
    "SystemModstamp", "LastViewedDate", "LastReferencedDate", "LastActivityDate", "CurrencyIsoCode", "RecordTypeId",
    "Status", "StatusCode", "CalculationStatus", "IsSyncing", "IsMigrated__c",
    "UnitPrice", "ListPrice", "Quantity", "Discount", "DiscountAmount", "TotalPrice", "Subtotal", "GrandTotal",
    "Tax", "TotalTaxAmount", "ShippingHandling", "TotalAmount", "TotalLineAmount", "NetUnitPrice", "NetTotalPrice",
    "TotalAdjustmentAmount", "TotalPriceWithTax", "PartnerDiscountPercent", "StartQuantity", "PricingTermCount",
    "PricingTerm", "PricingTermUnit", "SellingModelType", "BillingFrequency", "BillingFrequency2", "PeriodBoundary",
    "PeriodBoundaryDay", "PeriodBoundaryStartMonth", "StartDate", "EndDate", "ServiceDate", "EffectiveDate",
    "ContractTerm", "SubscriptionTerm", "ActivatedDate", "ActivatedById", "OrderReferenceNumber", "UnitPriceUplift",
    # RCA pricing and adjustments (the pricing procedure owns them)
    "AdjustmentDistributionLogic", "AppliedDiscount", "AppliedDiscountAmount", "TotalPriceOverride",
    "TotalAmountOverride", "GrossUnitPrice", "PartnerUnitPrice", "Margin", "MarginAmount", "PricingSource",
    "TransactionType", "TaxLocaleType", "BillingTerm",
    # RCA ramps and segments, renewal and termination, order lifecycle and fulfillment (DRO, out of scope)
    "RampIdentifier", "SegmentIdentifier", "SegmentType", "IsPrimarySegment", "SortOrder", "RampUpliftType",
    "AggregationStrategy", "HasContractCotermination", "IsRenewalProcessEnabled", "RenewalObjectName",
    "DoesAutomaticallyRenew", "TerminationDateTime", "TerminationReason", "TerminationType", "Type", "OrderedDate",
    "OrderManagementReferenceIdentifier", "EffectiveGrantDate", "ValidationResult", "RevenueCloudPackagingFlag",
}
_API_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,79}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class Spec:
    pair: str
    mapping_type: str
    target_field: str
    source_field: str | None = None
    constant_value: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class Issue:
    rule: str
    message: str


@dataclass
class Result:
    issues: list[Issue] = field(default_factory=list)
    resolved: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.issues

    def as_json(self) -> dict:
        return {"ok": self.ok, "issues": [{"rule": i.rule, "message": i.message} for i in self.issues],
                "resolved": self.resolved}


def snapshot(meta: dict) -> dict:
    """The parts of a field describe the rules use (stored as the validation snapshot)."""
    out = {k: meta.get(k) for k in ("name", "label", "type", "length", "precision", "scale", "digits",
                                    "restrictedPicklist", "createable", "updateable")}
    if meta.get("type") == "picklist":
        out["picklistValues"] = picklist_values(meta)
    return out


def picklist_values(meta: dict) -> list[str]:
    return [v["value"] for v in meta.get("picklistValues") or [] if v.get("active", True)]


def builtin_targets(pair: Pair) -> set[str]:
    return catalog.targets(pair.partition, pair.target_object)


def target_reserved_reason(pair: Pair, meta: dict) -> str | None:
    """Why a target field can never take a custom mapping (None = it can)."""
    name = meta.get("name", "")
    if name in builtin_targets(pair):
        return "the built-in mapping already writes it"
    if pair.key == "product" and not name.endswith("__c"):
        return "only custom Product2 fields can be added"
    if name in RESERVED_FIELDS:
        return "it is a system, pricing or lifecycle field"
    if name.startswith(RESERVED_PREFIXES):
        return f"its name starts with one of {', '.join(RESERVED_PREFIXES)}"
    t = meta.get("type")
    if t not in TARGET_TYPES:
        return f"fields of type {t} are not supported"
    if meta.get("calculated") or meta.get("autoNumber"):
        return "it is a formula, roll-up or auto-number field"
    if meta.get("unique") or meta.get("externalId"):
        return "it is a unique or external Id field"
    if meta.get("encrypted"):
        return "it is an encrypted field"
    return None


def source_unsupported_reason(meta: dict) -> str | None:
    t = meta.get("type")
    if t not in SOURCE_TYPES:
        return f"fields of type {t} can't be copied"
    if meta.get("encrypted"):
        return "it is an encrypted field"
    return None


def _number_shape(meta: dict) -> tuple[int, int]:
    """(integer digits, scale)."""
    if meta.get("type") in INTEGER:
        return int(meta.get("digits") or 18), 0
    precision, scale = int(meta.get("precision") or 18), int(meta.get("scale") or 0)
    return precision - scale, scale


def _text_length(meta: dict) -> int:
    return int(meta.get("length") or 0)


def type_issue(src: dict, tgt: dict) -> str | None:
    """None when every value of the source field fits the target field unchanged."""
    s, t = src.get("type"), tgt.get("type")
    if s in TEXT_LIKE:
        if t in TEXT or (t == s):
            if _text_length(tgt) < _text_length(src):
                return f"the target holds {_text_length(tgt)} characters, the source up to {_text_length(src)}"
            return None
        return f"{s} can't be copied into {t}"
    if s == "picklist":
        values = picklist_values(src)
        if t == "picklist":
            if tgt.get("restrictedPicklist"):
                missing = sorted(set(values) - set(picklist_values(tgt)))
                if missing:
                    return f"the restricted target picklist lacks the source values {', '.join(missing[:10])}"
            return None
        if t in TEXT:
            longest = max((len(v) for v in values), default=0)
            if _text_length(tgt) < longest:
                return f"the target holds {_text_length(tgt)} characters, the longest source value has {longest}"
            return None
        return f"picklist can't be copied into {t}"
    if s in NUMBER:
        if t not in NUMBER:
            return f"{s} can't be copied into {t}"
        (si, ss), (ti, ts) = _number_shape(src), _number_shape(tgt)
        if ti < si:
            return f"the target holds {ti} integer digits, the source up to {si}"
        if ts < ss:
            return f"the target keeps {ts} decimal places, the source {ss}: values would be rounded"
        return None
    if s in ("date", "datetime", "boolean"):
        return None if t == s else f"{s} can't be copied into {t}"
    return f"{s} can't be copied"


def canonical_constant(value: str, tgt: dict) -> tuple[str | None, str | None]:
    """(canonical value, None) or (None, reason)."""
    t = tgt.get("type")
    raw = (value or "").strip()
    if raw == "":
        return None, "a constant needs a value"
    if len(raw) > MAX_CONSTANT:
        return None, f"a constant holds at most {MAX_CONSTANT} characters"
    if t in TEXT_LIKE:
        if len(raw) > _text_length(tgt):
            return None, f"the target holds {_text_length(tgt)} characters"
        if t == "email" and not _EMAIL.match(raw):
            return None, "not an email address"
        return raw, None
    if t == "picklist":
        values = picklist_values(tgt)
        exact = next((v for v in values if v == raw), None) or next((v for v in values if v.lower() == raw.lower()), None)
        if exact is not None:
            return exact, None
        if tgt.get("restrictedPicklist"):
            return None, "not a value of the restricted target picklist"
        return (raw, None) if len(raw) <= 255 else (None, "too long for a picklist value")
    if t in NUMBER:
        try:
            number = Decimal(raw)
        except InvalidOperation:
            return None, "not a number"
        if not number.is_finite():
            return None, "not a number"
        integer_digits, scale = _number_shape(tgt)
        whole = len(str(abs(int(number)))) if int(number) else 0
        if whole > integer_digits:
            return None, f"the target holds {integer_digits} integer digits"
        if number != number.quantize(Decimal(1).scaleb(-scale)):
            return None, f"the target keeps {scale} decimal places"
        text = format(number.normalize(), "f")
        return (str(int(number)) if t in INTEGER else text), None
    if t == "boolean":
        if raw.lower() in ("true", "false"):
            return raw.lower(), None
        return None, "use true or false"
    if t == "date":
        try:
            if not _DATE.match(raw):
                raise ValueError
            return date.fromisoformat(raw).isoformat(), None
        except ValueError:
            return None, "use the date format YYYY-MM-DD"
    if t == "datetime":
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is None or parsed.tzinfo is None:
            return None, "use an ISO 8601 date and time with a time zone, e.g. 2026-01-31T09:00:00Z"
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"), None
    return None, f"fields of type {t} are not supported"


def check(spec: Spec, source_fields: dict[str, dict] | None, target_fields: dict[str, dict] | None,
          active_custom_targets: set[str]) -> Result:
    """Every rule of D-152. source_fields / target_fields: the integration user's describe of the two objects
    (name -> field describe); None when the object itself is not visible. active_custom_targets: target fields of the
    pair's target object that another active custom mapping already writes."""
    result = Result()
    add = lambda rule, message: result.issues.append(Issue(rule, message))   # noqa: E731

    pair = PAIRS.get(spec.pair)
    if pair is None:
        add("PAIR", f"Custom mappings are allowed only on {', '.join(p.picklist for p in PAIRS.values())}.")
        return result
    if spec.mapping_type not in KINDS:
        add("KIND", f"The mapping type must be {' or '.join(KINDS)}.")
    if spec.description and len(spec.description) > MAX_DESCRIPTION:
        add("DESCRIPTION", f"The description holds at most {MAX_DESCRIPTION} characters.")
    result.resolved = {"pair": pair.key, "sourceObject": pair.source_object, "targetObject": pair.target_object}

    # target
    tgt = None
    name = (spec.target_field or "").strip()
    if not _API_NAME.match(name):
        add("TARGET_MISSING", "Choose an RCA target field.")
    elif target_fields is None:
        add("TARGET_MISSING", f"The integration user can't see the RCA object {pair.target_object}.")
    elif name not in target_fields:
        add("TARGET_MISSING", f"{pair.target_object}.{name} doesn't exist, or the integration user can't see it.")
    else:
        tgt = target_fields[name]
        reason = target_reserved_reason(pair, tgt)
        if reason:
            add("TARGET_RESERVED", f"{pair.target_object}.{name} can't take a custom mapping: {reason}.")
        if not (tgt.get("createable") and tgt.get("updateable")):
            add("TARGET_NOT_WRITABLE", f"The integration user can't both create and edit {pair.target_object}.{name}: "
                                       "grant it edit access to the field.")
        if name in active_custom_targets:
            add("TARGET_DUPLICATE", f"Another active custom mapping already writes {pair.target_object}.{name}.")
        result.resolved["target"] = snapshot(tgt)

    # source / constant
    if spec.mapping_type == FIELD_COPY:
        src_name = (spec.source_field or "").strip()
        if not _API_NAME.match(src_name):
            add("SOURCE_MISSING", "Choose a CPQ source field (a field of the object itself, no relationship path).")
        elif source_fields is None:
            add("SOURCE_MISSING", f"The integration user can't see the CPQ object {pair.source_object}.")
        elif src_name not in source_fields:
            add("SOURCE_MISSING", f"{pair.source_object}.{src_name} doesn't exist, or the integration user can't read it.")
        else:
            src = source_fields[src_name]
            reason = source_unsupported_reason(src)
            if reason:
                add("SOURCE_UNSUPPORTED", f"{pair.source_object}.{src_name}: {reason}.")
            elif tgt is not None and not any(i.rule == "TARGET_RESERVED" for i in result.issues):
                mismatch = type_issue(src, tgt)
                if mismatch:
                    add("TYPE_MISMATCH", f"{pair.source_object}.{src_name} → {pair.target_object}.{name}: {mismatch}.")
            result.resolved["source"] = snapshot(src)
        if spec.constant_value not in (None, ""):
            add("KIND", "A field copy takes no constant value.")
    elif spec.mapping_type == CONSTANT:
        if spec.source_field not in (None, ""):
            add("KIND", "A constant takes no source field.")
        if tgt is not None and not any(i.rule == "TARGET_RESERVED" for i in result.issues):
            value, reason = canonical_constant(spec.constant_value or "", tgt)
            if reason:
                add("CONSTANT_INVALID", f"Constant for {pair.target_object}.{name}: {reason}.")
            else:
                result.resolved["constantValue"] = value
    return result


def source_candidates(fields: dict[str, dict]) -> list[dict]:
    return sorted((_candidate(m) for m in fields.values() if source_unsupported_reason(m) is None),
                  key=lambda c: c["label"].lower())


def target_candidates(pair: Pair, fields: dict[str, dict], active_custom_targets: set[str]) -> list[dict]:
    out = [_candidate(m) for m in fields.values()
           if target_reserved_reason(pair, m) is None and m.get("createable") and m.get("updateable")
           and m.get("name") not in active_custom_targets]
    return sorted(out, key=lambda c: c["label"].lower())


def _candidate(meta: dict) -> dict:
    c = {"name": meta["name"], "label": meta.get("label") or meta["name"], "type": meta.get("type")}
    t = meta.get("type")
    if t in TEXT_LIKE:
        c["length"] = meta.get("length")
    elif t in NUMBER:
        c["integerDigits"], c["scale"] = _number_shape(meta)
    elif t == "picklist":
        c["picklistValues"] = picklist_values(meta)
        c["restricted"] = bool(meta.get("restrictedPicklist"))
    return c
