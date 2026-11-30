"""Per-quote validation (spec section 2 rules + section 6.1 mapping). Pure: rows in -> errors + resolved lines out.
Collects ALL errors (spec rule 5: no silent skips). Basic version (D-50)."""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from app.core.config import Settings
from app.migration import codes
from app.migration.catalog import Catalog
from app.migration.extract import CONFIG_FIELDS, GROUP_FIELDS, ExtractedChunk
from app.migration.quote_plan import BundlePeriod, PriceBaseline, Ramp
from app.migration.values import add_months_minus_day, boolean, day, number, text

PRICEBOOK_ID = re.compile(r"^01s[0-9A-Za-z]{12}([0-9A-Za-z]{3})?$")   # D-8
CPQ_ATTRIBUTE_FIELDS = {"Discount (%)": "SBQQ__Discount__c", "Discount (Amt)": "SBQQ__AdditionalDiscountAmount__c"}
CPQ_BILLING_FREQUENCIES = {"Monthly": "Monthly", "Quarterly": "Quarterly", "Semiannual": "Semi-Annual", "Annual": "Annual"}
PRICING_INTERVAL_MONTHS = {"months": 1, "quarterly": 3, "semi-annual": 6, "annual": 12}


@dataclass
class QuoteError:
    code: str
    message: str
    line_id: str | None = None


@dataclass
class ResolvedLine:
    line: dict
    rca_product_id: str
    pbe_id: str
    selling_model_type: str | None   # None = product has no selling model


@dataclass
class PartialTerm:
    start: date
    end: date
    months: int | None
    unit_price: Decimal
    periods: Decimal


@dataclass
class QuoteCheck:
    errors: list[QuoteError] = field(default_factory=list)
    pricebook_id: str | None = None
    lines: list[ResolvedLine] = field(default_factory=list)
    shape: str = ""
    baseline: PriceBaseline | None = None
    groups: dict[str, dict] = field(default_factory=dict)
    relationships: dict[str, dict] = field(default_factory=dict)
    attributes: dict[str, list[dict]] = field(default_factory=dict)
    ramps: list[Ramp] = field(default_factory=list)
    unit_prices: dict[str, Decimal] = field(default_factory=dict)
    bundle_periods: list[BundlePeriod] = field(default_factory=list)
    partial_terms: dict[str, PartialTerm] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def error_code(self) -> str | None:
        return self.errors[0].code if self.errors else None

    def error_message(self) -> str:
        return "\n".join(f"{e.code}: {e.message}" + (f" [line {e.line_id}]" if e.line_id else "") for e in self.errors)


def resolve_pricebook(quote: dict, catalog: Catalog) -> str:
    pb = text(quote.get("SBQQ__PricebookId__c"))
    if pb and PRICEBOOK_ID.match(pb):
        return pb
    return text(quote.get("SBQQ__Opportunity2__r.Pricebook2Id")) or catalog.std_pricebook_id


def validate_quote(quote: dict, lines: list[dict], catalog: Catalog) -> QuoteCheck:
    check = QuoteCheck()
    err = check.errors.append

    # ---- section 2 eligibility (D-39: the console does not check these yet, so the worker must) ----
    if text(quote.get("SBQQ__Type__c")) != "Quote":
        err(QuoteError(codes.NOT_ELIGIBLE_TYPE, f"Quote type is '{quote.get('SBQQ__Type__c')}', only 'Quote' is migrated"))
    if boolean(quote.get("SBQQ__Ordered__c")):
        err(QuoteError(codes.ALREADY_ORDERED, "Quote is already ordered"))
    if not lines:
        err(QuoteError(codes.NO_LINES, "Quote has no lines"))
    if catalog.migrated.get(quote["Id"]):
        err(QuoteError(codes.ALREADY_MIGRATED, "An RCA quote with IsMigrated__c = true already exists"))
    for ln in lines:
        seg = number(ln.get("SBQQ__SegmentIndex__c"))
        if seg is not None and seg > 1:
            err(QuoteError(codes.MULTI_YEAR, f"Segment index {seg} (multi-year)", ln["Id"]))
        if text(ln.get("SBQQ__RequiredBy__c")) or boolean(ln.get("SBQQ__Bundle__c")):
            err(QuoteError(codes.HAS_BUNDLE, "Bundle or bundle component", ln["Id"]))

    # ---- section 6.1 mapping ----
    pricebook = resolve_pricebook(quote, catalog)
    check.pricebook_id = pricebook
    currency = text(quote.get("CurrencyIsoCode")) or "USD"
    cpq_products_on_quote = {ln.get("SBQQ__Product__c") for ln in lines}

    for ln in lines:
        cpq_pid = ln.get("SBQQ__Product__c")
        name = ln.get("SBQQ__Product__r.Name") or cpq_pid
        rca_pid, problem = _match_product(cpq_pid, name, cpq_products_on_quote, catalog)
        if problem:
            err(QuoteError(codes.PRODUCT_NOT_MAPPED, f"Product '{name}': {problem}", ln["Id"]))
            continue
        psm, sm_type, problem = _default_selling_model(rca_pid, catalog)
        if problem:
            err(QuoteError(codes.PBE_NOT_FOUND, f"Product '{name}': {problem}", ln["Id"]))
            continue
        pbe = catalog.pbe.get((rca_pid, pricebook, currency, psm)) or catalog.pbe.get((rca_pid, catalog.std_pricebook_id, currency, psm))
        if not pbe:
            err(QuoteError(codes.PBE_NOT_FOUND, f"Product '{name}': no active {currency} price book entry for its selling model", ln["Id"]))
            continue
        check.lines.append(ResolvedLine(line=ln, rca_product_id=rca_pid, pbe_id=pbe, selling_model_type=sm_type))
    return check


def _match_product(cpq_pid: str, name: str, on_quote: set, catalog: Catalog) -> tuple[str | None, str | None]:
    by_legacy = catalog.rca_by_legacy.get(cpq_pid, [])
    if len(by_legacy) == 1:
        return by_legacy[0], None
    if len(by_legacy) > 1:
        return None, f"{len(by_legacy)} RCA products point to it via Legacy_CPQ_Product__c"
    by_name = [p for p in catalog.products_by_name.get(name, []) if p not in on_quote]
    if len(by_name) == 1:
        return by_name[0], None
    if len(by_name) > 1:
        return None, f"ambiguous name ({len(by_name)} matches)"    # D-7
    return None, "no RCA product (no Legacy_CPQ_Product__c link and no product with the same name)"


def _default_selling_model(rca_pid: str, catalog: Catalog) -> tuple[str | None, str | None, str | None]:
    options = catalog.psmo_by_product.get(rca_pid, [])
    if not options:
        return None, None, None                      # no selling model -> PBE without PSM
    defaults = [o for o in options if o[2]]
    if len(defaults) != 1:
        return None, None, "no single default selling model option (D-2)"
    return defaults[0][0], defaults[0][1], None


def validate_phase19(quote: dict, lines: list[dict], extracted: ExtractedChunk, settings: Settings,
                     job_id: str | None = None) -> QuoteCheck:
    check = QuoteCheck()
    catalog, caps = extracted.catalog, extracted.capabilities

    def error(code: str, message: str, line_id: str | None = None) -> None:
        check.errors.append(QuoteError(code, message, line_id))

    owner = catalog.existing_quotes.get(quote["Id"], {}).get("Migration_Job__c")
    if catalog.migrated.get(quote["Id"]) and (not job_id or owner != job_id):
        error(codes.ALREADY_MIGRATED, "A completed RCA quote already exists")
    if not lines:
        error(codes.NO_LINES, "Quote has no lines")
        return check
    for key in ("SBQQ__Uncalculated__c", "SBQQ__LineItemsGrouped__c", "SBQQ__NetAmount__c"):
        if key not in quote:
            error(codes.SOURCE_ACCESS_MISSING, f"SBQQ__Quote__c.{key} is required")
    if boolean(quote.get("SBQQ__Uncalculated__c")):
        error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Run the CPQ calculator before migrating")
    currency = text(quote.get("CurrencyIsoCode"))
    subtotal = number(quote.get("SBQQ__NetAmount__c"))
    if currency not in catalog.currency_scales or subtotal is None:
        error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Readable quote net amount and currency precision are required")
    if not caps.readable("Quote", ["Subtotal", "LastPricedDate"]) or not caps.readable(
        "QuoteLineItem", ["Legacy_Quote_Line__c", "TotalPrice"]
    ):
        error(codes.TARGET_ACCESS_MISSING, "Repriced quote subtotal, timestamp, and line totals are required")
    if check.errors:
        return check

    line_by_id = {row["Id"]: row for row in lines}
    if len(line_by_id) != len(lines):
        error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Duplicate source line identity")
        return check
    features: set[str] = set()
    configured: dict[str, list[dict]] = {}
    if boolean(quote["SBQQ__LineItemsGrouped__c"]) or any(text(row.get("SBQQ__Group__c")) for row in lines):
        features.add("group")
        if not caps.readable("SBQQ__QuoteLineGroup__c", GROUP_FIELDS) or not caps.field("SBQQ__QuoteLine__c", "SBQQ__Group__c"):
            error(codes.SOURCE_ACCESS_MISSING, "CPQ groups require SBQQ__QuoteLineGroup__c and SBQQ__QuoteLine__c.SBQQ__Group__c")
        check.groups = {row["Id"]: row for row in extracted.groups.get(quote["Id"], [])}
        if not check.groups or {row.get("SBQQ__Group__c") for row in lines} != set(check.groups):
            error(codes.STRUCTURE_NOT_SUPPORTED, "CPQ group membership is incomplete")
        if any(boolean(row.get(field)) for row in check.groups.values()
               for field in ("SBQQ__Optional__c", "SBQQ__SeparateContract__c")):
            error(codes.STRUCTURE_NOT_SUPPORTED, "Optional or separately contracted groups have no verified quote mapping")

    segment_sets: dict[str, list[dict]] = {}
    roots: dict[str, str] = {}
    totals = {}
    by_source_product = {row.get("SBQQ__Product__c") for row in lines}
    for line in lines:
        lid = line["Id"]
        pid = line.get("SBQQ__Product__c")
        qty = number(line.get("SBQQ__Quantity__c"))
        effective = number(line.get("SBQQ__EffectiveQuantity__c"))
        total = number(line.get("SBQQ__NetTotal__c"))
        if qty is None or qty <= 0 or (effective is not None and effective != qty) or total is None:
            error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Quantity or net amount cannot be represented by a verified sales line", lid)
        elif number(line.get("SBQQ__NetPrice__c")) is None:
            error(codes.QUOTE_DATA_NOT_RECONCILABLE, "CPQ net unit price is missing", lid)
        else:
            totals[lid] = total
        if "SBQQ__Optional__c" not in line:
            error(codes.SOURCE_ACCESS_MISSING, "SBQQ__QuoteLine__c.SBQQ__Optional__c is required", lid)
        elif boolean(line["SBQQ__Optional__c"]):
            error(codes.STRUCTURE_NOT_SUPPORTED, "Optional line inclusion has no verified RCA mapping", lid)
        if (text(line.get("SBQQ__SubscriptionPricing__c")) or "").casefold() == "percent of total":
            error(codes.STRUCTURE_NOT_SUPPORTED, "Percent-of-total pricing requires a verified RCA pricing rule", lid)

        group = check.groups.get(line.get("SBQQ__Group__c"), {})
        term = _term(quote, line, group)
        kind = _source_selling_model(line, term)
        frequency = text(line.get("SBQQ__BillingFrequency__c") or quote.get("SBQQ__BillingFrequency__c"))
        if kind != "OneTime" and frequency and frequency not in CPQ_BILLING_FREQUENCIES:
            error(codes.STRUCTURE_NOT_SUPPORTED, f"CPQ billing frequency {frequency} has no verified RCA mapping", lid)
        if (term and term > 12 and kind == "TermDefined"
                and not text(line.get("SBQQ__SegmentKey__c"))):
            features.add("long-term")
        if any(text(line.get(key)) for key in ("SBQQ__SegmentKey__c", "SBQQ__SegmentIndex__c", "SBQQ__Dimension__c")):
            features.add("ramp")
            key = text(line.get("SBQQ__SegmentKey__c"))
            if key is None:
                error(codes.STRUCTURE_NOT_SUPPORTED, "A segment has no readable CPQ segment key", lid)
            else:
                segment_sets.setdefault(key, []).append(line)

        if boolean(line.get("SBQQ__Bundle__c")) or text(line.get("SBQQ__RequiredBy__c")):
            features.add("bundle")
        if text(line.get("SBQQ__RequiredBy__c")):
            parent, seen = line, {lid}
            while parent_id := text(parent.get("SBQQ__RequiredBy__c")):
                if parent_id in seen or parent_id not in line_by_id:
                    error(codes.STRUCTURE_NOT_SUPPORTED, "Bundle parent is missing or cyclic", lid)
                    break
                seen.add(parent_id)
                parent = line_by_id[parent_id]
            else:
                roots[lid] = parent["Id"]
            if not caps.field("SBQQ__QuoteLine__c", "SBQQ__ProductOption__c") or "SBQQ__Bundled__c" not in line:
                error(codes.SOURCE_ACCESS_MISSING, "CPQ bundle child requires readable SBQQ__ProductOption__c and SBQQ__Bundled__c", lid)
            elif not text(line.get("SBQQ__ProductOption__c")) or text(line.get("SBQQ__DynamicOptionId__c")):
                error(codes.STRUCTURE_NOT_SUPPORTED, "Bundle child has no verified static option mapping", lid)
        definitions = extracted.configurations.get(pid, [])
        product = extracted.source_products.get(pid, {})
        if definitions or boolean(product.get("SBQQ__HasConfigurationAttributes__c")):
            features.add("attribute")
            if not definitions:
                error(codes.SOURCE_ACCESS_MISSING, "CPQ configuration attribute definitions are unavailable", lid)
            configured[lid] = definitions
        elif (pid not in settings.phase19_unconfigured_product_ids
              and str(product.get("SBQQ__HasConfigurationAttributes__c")).lower() != "false"
              and product.get("SBQQ__ConfigurationType__c") != "Disabled"
              and ("SBQQ__ConfigurationAttribute__c" in extracted.unavailable_related
                   or not caps.readable("SBQQ__ConfigurationAttribute__c", CONFIG_FIELDS))):
            error(codes.SOURCE_ACCESS_MISSING, "Existing access cannot verify that the product is unconfigured", lid)
    parents = {text(line.get("SBQQ__RequiredBy__c")) for line in lines}
    if any(boolean(line.get("SBQQ__Bundle__c")) and line["Id"] not in parents for line in lines):
        error(codes.STRUCTURE_NOT_SUPPORTED, "A bundle parent has no saved child relationships")

    bundle_ramp = any(row["Id"] in roots for rows in segment_sets.values() for row in rows)
    if bundle_ramp:
        features.difference_update({"bundle", "ramp", "long-term"})
        features.add("bundle-ramp")
        if "group" in features or "attribute" in features:
            error(codes.STRUCTURE_NOT_SUPPORTED, "Bundle ramps with source groups or configured attributes require a separate verification")
    check.shape = "|".join((str(quote.get("SBQQ__Type__c") or ""), str(boolean(quote.get("SBQQ__Ordered__c"))).lower(),
                           str(quote.get("SBQQ__Status__c") or ""), "+".join(sorted(features)) or "standalone"))
    source_status = text(quote.get("SBQQ__Status__c"))
    statuses = {value["value"] for value in caps.field("Quote", "Status").get("picklistValues", [])
                if value.get("active")}
    if not source_status or (statuses and source_status not in statuses):
        error(codes.STRUCTURE_NOT_SUPPORTED, "CPQ quote status has no active RCA equivalent")
    # "*" enables every shape; the structural holds above still apply.
    if "*" not in settings.phase19_verified_shapes and check.shape not in settings.phase19_verified_shapes:
        error(codes.STRUCTURE_NOT_SUPPORTED, f"Fixture verification is required for {check.shape}")
    if check.errors:
        return check
    check.baseline = PriceBaseline(currency, catalog.currency_scales[currency], subtotal, totals)

    products: dict[str, tuple[str, str | None, str | None]] = {}
    standalone = not features.intersection({"group", "bundle", "ramp", "bundle-ramp", "attribute"})
    for line in lines:
        lid, pid = line["Id"], line.get("SBQQ__Product__c")
        product, problem = _match_product(pid, line.get("SBQQ__Product__r.Name") or pid, by_source_product, catalog)
        if problem:
            error(codes.PRODUCT_NOT_MAPPED, problem, lid)
            continue
        group = check.groups.get(line.get("SBQQ__Group__c"), {})
        term = _term(quote, line, group)
        expected_kind = _source_selling_model(line, term)
        source_type = text(line.get("SBQQ__SubscriptionType__c") or line.get("SBQQ__Product__r.SBQQ__SubscriptionType__c"))
        if standalone and source_type == "Renewable":
            expected_kind = "TermDefined"
        model, kind = None, None
        options = catalog.psmo_by_product.get(product, [])
        if options:
            matches = [row for row in options if row[1] == expected_kind]
            selected = matches if len(matches) == 1 else [row for row in matches if row[2]]
            if len(selected) != 1:
                error(codes.PBE_NOT_FOUND, f"No unique {expected_kind} selling model", lid)
                continue
            model, kind, _ = selected[0]
        if not model and expected_kind != "OneTime":
            error(codes.PBE_NOT_FOUND, f"{expected_kind} lines require a selling model", lid)
            continue
        if kind == "TermDefined":
            if standalone:
                try:
                    partial = _partial_term(quote, line, term, product, model, catalog, settings, check.baseline,
                                            caps.field("QuoteLineItem", "UnitPrice").get("scale"))
                except ValueError as exc:
                    error(codes.QUOTE_DATA_NOT_RECONCILABLE, str(exc), lid)
                    continue
                if partial:
                    check.partial_terms[lid] = partial
                    products[lid] = (product, model, kind)
                    continue
            if not term or term <= 0 or term != int(term):
                error(codes.QUOTE_DATA_NOT_RECONCILABLE, "A fixed term requires a positive whole number of months", lid)
            elif term > 12 and not bundle_ramp:
                count, unit = catalog.selling_terms.get(model, (None, None))
                if (str(unit).casefold(), number(count)) not in (
                    ("annual", Decimal(1)), ("months", Decimal(12))
                ) or term % 12:
                    error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Only verified whole-year annual price normalization is supported", lid)
                else:
                    periods = term / 12
                    qty = number(line["SBQQ__Quantity__c"])
                    precision = caps.field("QuoteLineItem", "UnitPrice").get("scale", catalog.currency_scales[currency])
                    unit = (totals[lid] / qty / periods).quantize(
                        Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
                    quantum = Decimal(1).scaleb(-catalog.currency_scales[currency])
                    expected = totals[lid].quantize(quantum, rounding=ROUND_HALF_UP)
                    if (unit * qty * periods).quantize(
                        quantum, rounding=ROUND_HALF_UP
                    ) != expected:
                        error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Unit-price precision cannot preserve the CPQ line total", lid)
                    else:
                        check.unit_prices[lid] = unit
        products[lid] = (product, model, kind)
    if check.errors:
        return check

    requested = text(quote.get("SBQQ__PricebookId__c"))
    books = [requested if requested and PRICEBOOK_ID.match(requested) else None,
             text(quote.get("SBQQ__Opportunity2__r.Pricebook2Id")), catalog.std_pricebook_id]
    for book in dict.fromkeys(books):
        if book and all((p, book, currency, m) in catalog.pbe and (p, book, currency, m) not in catalog.ambiguous_pbe
                        for p, m, _ in products.values()):
            check.pricebook_id = book
            break
    if not check.pricebook_id:
        error(codes.PBE_NOT_FOUND, f"No single price book supports every line in {currency}")
        return check
    for lid, (product, model, kind) in products.items():
        check.lines.append(ResolvedLine(line_by_id[lid], product, catalog.pbe[product, check.pricebook_id, currency, model], kind))

    for child, root in roots.items():
        line = line_by_id[child]
        parent = line["SBQQ__RequiredBy__c"]
        options = catalog.components.get((products[parent][0], products[child][0]), [])
        if len(options) != 1 or not options[0].get("ProductRelationshipTypeId"):
            error(codes.PRODUCT_NOT_MAPPED, "Bundle component has no unique target catalog match", child)
            continue
        option = options[0]
        scale = option.get("QuantityScaleMethod")
        expected_scale = {"Component": "Proportional", "Accessory": "Constant", "Related Product": "Constant"}.get(
            line.get("SBQQ__OptionType__c"))
        if scale not in ("Constant", "Proportional") or scale != expected_scale:
            error(codes.STRUCTURE_NOT_SUPPORTED, "Bundle quantity scaling differs from the RCA catalog", child)
            continue
        if bundle_ramp:
            if "DoesBundlePriceIncludeChild" not in option or (scale == "Proportional" and number(option.get("Quantity")) is None):
                error(codes.TARGET_ACCESS_MISSING, "Bundle ramp requires readable catalog price inclusion and scaling", child)
                continue
            included = boolean(line["SBQQ__Bundled__c"])
            if (included != boolean(option["DoesBundlePriceIncludeChild"]) or (included and totals[child] != 0)
                    or (scale == "Proportional" and number(line["SBQQ__Quantity__c"])
                        != number(line_by_id[parent]["SBQQ__Quantity__c"]) * number(option["Quantity"]))):
                error(codes.QUOTE_DATA_NOT_RECONCILABLE, "Bundle ramp child price inclusion or quantity differs from its catalog relationship", child)
                continue
        check.relationships[child] = {
            "MainQuoteLineId": parent, "RootQuoteLineId": root, "AssociatedQuantScaleMethod": scale,
            "ProductRelatedComponentId": option["Id"], "ProductRelationshipTypeId": option["ProductRelationshipTypeId"],
            "AssociatedQuoteLinePricing": "IncludedInBundlePrice" if boolean(line["SBQQ__Bundled__c"]) else "NotIncludedInBundlePrice",
        }

    for lid, definitions in configured.items():
        line = line_by_id[lid]
        mappings = settings.phase19_attribute_mappings.get(line.get("SBQQ__Product__c"), {})
        rows = []
        for definition in definitions:
            target_field = definition.get("SBQQ__TargetField__c")
            key = CPQ_ATTRIBUTE_FIELDS.get(target_field, target_field)
            if boolean(definition.get("SBQQ__ApplyToProductOptions__c")):
                error(codes.STRUCTURE_NOT_SUPPORTED, "Configuration inherited by product options requires a verified mapping", lid)
                continue
            if key not in line:
                error(codes.SOURCE_ACCESS_MISSING, f"Configuration value {key} is unavailable", lid)
                continue
            value = text(line[key])
            if value is None:
                continue
            mapping = mappings.get(key)
            target = catalog.attribute_definitions.get(mapping.definition_id) if mapping else None
            if not target:
                error(codes.PRODUCT_NOT_MAPPED, f"No target attribute definition for {key}", lid)
                continue
            row = {"AttributeDefinitionId": mapping.definition_id}
            if target["DataType"].casefold() == "picklist":
                pick = mapping.picklist_values.get(value)
                if (not pick or not target.get("PicklistId")
                        or catalog.attribute_picklists.get(pick, {}).get("PicklistId") != target["PicklistId"]):
                    error(codes.PRODUCT_NOT_MAPPED, f"No verified target picklist value for {key}", lid)
                    continue
                row["AttributePicklistValueId"] = pick
            else:
                row["AttributeValue"] = value
            rows.append(row)
        if len({row["AttributeDefinitionId"] for row in rows}) != len(rows):
            error(codes.STRUCTURE_NOT_SUPPORTED, "Multiple source values map to one target attribute", lid)
        if rows:
            check.attributes[lid] = rows

    if bundle_ramp:
        if not check.errors:
            precision = caps.field("QuoteLineItem", "UnitPrice").get("scale", check.baseline.scale)
            try:
                check.bundle_periods = _bundle_periods(line_by_id, segment_sets, roots, products, catalog, check.baseline, precision)
            except ValueError as exc:
                error(codes.QUOTE_DATA_NOT_RECONCILABLE, str(exc))
        return check

    for rows in segment_sets.values():
        ramp = _annual_ramp(rows)
        if not ramp or any(products[lid][2] != "TermDefined" for lid in ramp.line_ids):
            error(codes.STRUCTURE_NOT_SUPPORTED, "Ramp requires one product and contiguous, numbered annual segments",
                  rows[0]["Id"])
        elif "bundle" in features or "attribute" in features:
            error(codes.STRUCTURE_NOT_SUPPORTED, "Ramps with bundle or attribute changes require a separate verified mapping",
                  rows[0]["Id"])
        elif not ramp.group_ids and not catalog.ramp_eligible.get(products[ramp.line_ids[0]][0]):
            error(codes.STRUCTURE_NOT_SUPPORTED, "Target catalog product must have Product2.CanRamp = true for line ramps",
                  rows[0]["Id"])
        else:
            check.ramps.append(ramp)
    claimed_groups = [group for ramp in check.ramps for group in ramp.group_ids]
    if len(set(claimed_groups)) != len(claimed_groups):
        error(codes.STRUCTURE_NOT_SUPPORTED, "Overlapping group ramp series require a shared schedule mapping")
    return check


def _bundle_periods(lines, segment_sets, roots, products, catalog, baseline, precision) -> list[BundlePeriod]:
    root_ids = set(roots.values())
    if len(root_ids) != 1 or set(lines) != root_ids | set(roots):
        raise ValueError("Bundle ramp requires one bundle and no unrelated lines")
    root_id, = root_ids
    if (not boolean(lines[root_id].get("SBQQ__Bundle__c"))
            or any(text(lines[lid].get("SBQQ__RequiredBy__c")) != root_id or boolean(lines[lid].get("SBQQ__Bundle__c"))
                   for lid in roots)):
        raise ValueError("Bundle ramp requires one flat, static parent and its direct options")
    if any(kind != "TermDefined" or (str(catalog.selling_terms.get(model, (None, None))[1]).casefold(),
                                     number(catalog.selling_terms.get(model, (None, None))[0]))
           not in {("annual", Decimal(1)), ("months", Decimal(12))} for _, model, kind in products.values()):
        raise ValueError("Bundle ramp requires an annual term-defined selling model on every line")
    if any(row.get("SBQQ__BillingFrequency__c") not in (None, "", "Annual") for row in lines.values()):
        raise ValueError("Bundle ramp requires annual billing")

    def bounds(row):
        return (day(row.get("SBQQ__EffectiveStartDate__c") or row.get("SBQQ__StartDate__c")),
                day(row.get("SBQQ__EffectiveEndDate__c") or row.get("SBQQ__EndDate__c")))

    series = {}
    calendar = None
    for members in segment_sets.values():
        ramp = _annual_ramp(members)
        options = {lines[row["Id"]].get("SBQQ__ProductOption__c") for row in members}
        if (ramp is None or len(ramp.line_ids) > 12 or any(lid not in roots for lid in ramp.line_ids)
                or None in options or len(options) != 1 or options & series.keys()):
            raise ValueError("A bundle option requires one contiguous, numbered annual MDQ series")
        current = [bounds(lines[lid]) for lid in ramp.line_ids]
        if calendar is not None and calendar != current:
            raise ValueError("Bundle MDQ children must share the same annual boundaries")
        calendar = current
        series[next(iter(options))] = ramp.line_ids
    segmented = set().union(*map(set, series.values()))
    spanning = sorted(set(lines) - segmented)
    static_options = [lines[lid].get("SBQQ__ProductOption__c") for lid in spanning if lid != root_id]
    if set(static_options) & series.keys() or len(static_options) != len(set(static_options)):
        raise ValueError("A bundle option has ambiguous source line membership")
    if any(bounds(lines[lid]) != (calendar[0][0], calendar[-1][1]) for lid in spanning):
        raise ValueError("Bundle parent and non-MDQ options must have dates covering the complete schedule")
    # Matching by product within a flat segment is only safe with one product per option.
    first = spanning + [ids[0] for ids in series.values()]
    if len({products[lid][0] for lid in first}) != len(first):
        raise ValueError("A bundle schedule has duplicate target products within a segment")
    quantum = Decimal(1).scaleb(-baseline.scale)
    if (sum(baseline.line_totals.values()) != baseline.subtotal
            or any(value.quantize(quantum) != value for value in baseline.line_totals.values())):
        raise ValueError("Source bundle line totals do not reconcile exactly at currency precision")
    periods = []
    for index, (start, end) in enumerate(calendar):
        amounts = {ids[index]: baseline.line_totals[ids[index]] for ids in series.values()}
        for lid in spanning:
            total = baseline.line_totals[lid]
            even = int(total / quantum / len(calendar)) * quantum
            amounts[lid] = total - even * (len(calendar) - 1) if index == len(calendar) - 1 else even
        units = {}
        for lid, amount in amounts.items():
            qty = number(lines[lid]["SBQQ__Quantity__c"])
            unit = (amount / qty).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)
            if (unit * qty).quantize(quantum, rounding=ROUND_HALF_UP) != amount:
                raise ValueError(f"Unit-price precision cannot preserve {lid} in segment {index + 1}")
            units[lid] = unit
        periods.append(BundlePeriod(start.isoformat(), end.isoformat(), amounts, units))
    return periods


def _term(quote: dict, line: dict, group: dict) -> Decimal | None:
    start = day(line.get("SBQQ__EffectiveStartDate__c") or line.get("SBQQ__StartDate__c")
                or group.get("SBQQ__StartDate__c") or quote.get("SBQQ__StartDate__c"))
    end = day(line.get("SBQQ__EffectiveEndDate__c") or line.get("SBQQ__EndDate__c")
              or group.get("SBQQ__EndDate__c") or quote.get("SBQQ__EndDate__c"))
    if start and end and (months := _whole_months(start, end)) is not None:
        return Decimal(months)
    for record, key in ((line, "SBQQ__EffectiveSubscriptionTerm__c"), (line, "SBQQ__SubscriptionTerm__c"),
                        (group, "SBQQ__SubscriptionTerm__c"), (quote, "SBQQ__SubscriptionTerm__c")):
        term = number(record.get(key))
        if term is not None:
            return term
    return None


def _whole_months(start: date, end: date) -> int | None:
    months = (end.year - start.year) * 12 + end.month - start.month
    return next((n for n in (months, months + 1) if n > 0 and add_months_minus_day(start, n) == end), None)


def _anniversary_periods(start: date, end: date, interval: int) -> Decimal:
    completed = ((end.year - start.year) * 12 + end.month - start.month) // interval
    if completed and add_months_minus_day(start, completed * interval) > end:
        completed -= 1
    last_day = add_months_minus_day(start, completed * interval) if completed else start - timedelta(days=1)
    next_end = add_months_minus_day(start, (completed + 1) * interval)
    return Decimal(completed) + Decimal((end - last_day).days) / (next_end - last_day).days


def _partial_term(quote, line, term, product, model, catalog, settings, baseline: PriceBaseline, unit_scale) -> PartialTerm | None:
    start = day(line.get("SBQQ__EffectiveStartDate__c") or line.get("SBQQ__StartDate__c") or quote.get("SBQQ__StartDate__c"))
    end = day(line.get("SBQQ__EffectiveEndDate__c") or line.get("SBQQ__EndDate__c") or quote.get("SBQQ__EndDate__c"))
    if start and end and end < start:
        raise ValueError("Subscription end date precedes its start date")

    if end:
        if not start:
            raise ValueError("A dated subscription requires an effective start date")
        months = _whole_months(start, end)
    else:
        if term is None or term <= 0:
            return None  # The existing term validation reports a missing or invalid term.
        if term != int(term):
            raise ValueError("A5 fractional subscription term requires exact start and end dates")
        months = int(term)

    if months is not None and months % 12 == 0:
        return None  # Keep the existing whole-year path.
    if not start:
        raise ValueError("A4 partial-year subscription requires an effective start date")
    end = end or add_months_minus_day(start, months)
    scenario = "A4" if months is not None else "A5"
    if not settings.phase21_proration_rules:
        raise ValueError(f"{scenario} requires a verified Phase 21 proration rule")

    count, unit = catalog.selling_terms.get(model, (None, None))
    base_months = PRICING_INTERVAL_MONTHS.get((unit or "").casefold())
    count = number(count)
    if base_months is None or count is None or count <= 0 or count != int(count):
        raise ValueError(f"{scenario} requires a readable monthly, quarterly, semiannual, or annual pricing interval")
    interval = base_months * int(count)
    policy_id = catalog.selling_model_policies.get((product, model))
    policy = catalog.proration_policies.get(policy_id, {})
    if policy.get("ProrationPolicyType") != "StandardTimePeriods" or not boolean(policy.get("ArePartialPeriodsAllowed")):
        raise ValueError(f"{scenario} requires a readable StandardTimePeriods policy allowing partial periods")
    frequency = CPQ_BILLING_FREQUENCIES[text(line.get("SBQQ__BillingFrequency__c") or quote.get("SBQQ__BillingFrequency__c")) or "Annual"]
    rule_key = f"{scenario}|{policy_id}|{interval}|{frequency}|Anniversary"
    rule = settings.phase21_proration_rules.get(rule_key)
    if rule is None or (rule == "whole-months" and months is None):
        raise ValueError(f"No verified proration method for {rule_key}")
    periods = Decimal(months) / interval if rule == "whole-months" else _anniversary_periods(start, end, interval)
    if unit_scale is None:
        raise ValueError(f"{scenario} requires readable RCA UnitPrice precision")
    qty = number(line["SBQQ__Quantity__c"])
    total = baseline.line_totals[line["Id"]]
    unit_price = (total / (qty * periods)).quantize(Decimal(1).scaleb(-unit_scale), rounding=ROUND_HALF_UP)
    quantum = Decimal(1).scaleb(-baseline.scale)
    if (unit_price * qty * periods).quantize(quantum, rounding=ROUND_HALF_UP) != total.quantize(quantum, rounding=ROUND_HALF_UP):
        raise ValueError(f"{scenario} unit-price precision cannot preserve the CPQ line total")
    return PartialTerm(start, end, months, unit_price, periods)


def _source_selling_model(line: dict, term: Decimal | None) -> str:
    source_type = (text(line.get("SBQQ__SubscriptionType__c") or line.get("SBQQ__Product__r.SBQQ__SubscriptionType__c")) or "").casefold()
    pricing = text(line.get("SBQQ__SubscriptionPricing__c"))
    if source_type == "evergreen":
        return "Evergreen"
    if source_type == "one-time" or (not pricing and not text(line.get("SBQQ__SubscriptionTerm__c"))):
        return "OneTime"
    return "TermDefined" if pricing or term is not None else "OneTime"


def _annual_ramp(rows: list[dict]) -> Ramp | None:
    if len(rows) < 2 or len({row["SBQQ__Product__c"] for row in rows}) != 1:
        return None
    rows = sorted(rows, key=lambda row: number(row.get("SBQQ__SegmentIndex__c")) or 0)
    groups = [text(row.get("SBQQ__Group__c")) for row in rows]
    if any(groups) and (not all(groups) or len(set(groups)) != len(groups)):
        return None
    last_end = None
    for index, row in enumerate(rows, 1):
        start = day(row.get("SBQQ__EffectiveStartDate__c") or row.get("SBQQ__StartDate__c"))
        end = day(row.get("SBQQ__EffectiveEndDate__c") or row.get("SBQQ__EndDate__c"))
        if not start or not end or number(row.get("SBQQ__SegmentIndex__c")) != index:
            return None
        if add_months_minus_day(start, 12) != end or (last_end and start != last_end + timedelta(days=1)):
            return None
        last_end = end
    return Ramp([row["Id"] for row in rows], groups if all(groups) else [])
