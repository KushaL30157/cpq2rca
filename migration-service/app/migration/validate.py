"""Per-quote validation (spec section 2 rules + section 6.1 mapping). Pure: rows in -> errors + resolved lines out.
Collects ALL errors (spec rule 5: no silent skips). Basic version (D-50)."""
import re
from dataclasses import dataclass, field

from app.migration import codes
from app.migration.catalog import Catalog
from app.migration.values import boolean, number, text

PRICEBOOK_ID = re.compile(r"^01s[0-9A-Za-z]{12}([0-9A-Za-z]{3})?$")   # D-8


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
class QuoteCheck:
    errors: list[QuoteError] = field(default_factory=list)
    pricebook_id: str | None = None
    lines: list[ResolvedLine] = field(default_factory=list)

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
