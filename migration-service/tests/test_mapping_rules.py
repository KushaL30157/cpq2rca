"""Phase 36 (D-152): custom mapping validation, offline (pure functions over field describes)."""
from app.mappings import rules
from app.mappings.rules import Spec


def f(name, type_="string", **kw):
    meta = {"name": name, "label": kw.pop("label", name), "type": type_, "createable": True, "updateable": True}
    meta.update(kw)
    return meta


def pick(*values):
    return [{"value": v, "label": v, "active": True} for v in values]


QUOTE_TARGETS = {m["name"]: m for m in [
    f("Description", "textarea", length=32000),
    f("Short_Note__c", length=20),
    f("Long_Note__c", length=255),
    f("Email", "email", length=80),                                  # built-in
    f("Status", "picklist", picklistValues=pick("Draft")),            # built-in and reserved
    f("Region__c", "picklist", restrictedPicklist=True, picklistValues=pick("EMEA", "APAC")),
    f("Open_Region__c", "picklist", restrictedPicklist=False, picklistValues=pick("EMEA")),
    f("Seats__c", "double", precision=5, scale=0),
    f("Rate__c", "percent", precision=5, scale=2),
    f("Big__c", "currency", precision=18, scale=2),
    f("Go_Live__c", "date"),
    f("Signed_At__c", "datetime"),
    f("Flag__c", "boolean"),
    f("Partner__c", "reference"),
    f("CPQ_Copy__c", length=255),
    f("Read_Only__c", length=255, updateable=False),
    f("Formula__c", length=255, calculated=True),
    f("Ext_Key__c", length=50, externalId=True),
]}
QUOTE_SOURCES = {m["name"]: m for m in [
    f("SBQQ__Notes__c", "textarea", length=32000),
    f("Short_Src__c", length=20),
    f("Mid_Src__c", length=80),
    f("Region_Src__c", "picklist", picklistValues=pick("EMEA", "APAC", "LATAM")),
    f("Region_Ok__c", "picklist", picklistValues=pick("EMEA")),
    f("Seats_Src__c", "double", precision=18, scale=0),
    f("Seats_Small__c", "double", precision=4, scale=0),
    f("Rate_Src__c", "percent", precision=5, scale=3),
    f("Go_Live_Src__c", "date"),
    f("Flag_Src__c", "boolean"),
    f("SBQQ__Account__c", "reference"),
    f("Tags__c", "multipicklist"),
]}


def run(mapping_type="Field Copy", target="Description", source=None, constant=None, pair="quote", active=()):
    spec = Spec(pair=pair, mapping_type=mapping_type, target_field=target, source_field=source, constant_value=constant)
    return rules.check(spec, QUOTE_SOURCES, QUOTE_TARGETS, set(active))


def rules_of(result):
    return {i.rule for i in result.issues}


def test_valid_field_copy_and_its_snapshot():
    r = run(source="SBQQ__Notes__c", target="Description")
    assert r.ok, r.issues
    assert r.resolved["target"]["name"] == "Description" and r.resolved["source"]["type"] == "textarea"


def test_only_supported_pairs():
    assert rules_of(run(source="X", pair="quote_line_group")) == {"PAIR"}
    assert set(rules.PAIRS) == {"quote", "quote_line", "contract", "order", "order_item", "product"}


def test_target_must_exist_and_be_visible():
    assert "TARGET_MISSING" in rules_of(run(source="Short_Src__c", target="Nope__c"))
    spec = Spec(pair="quote", mapping_type="Constant", target_field="Description", constant_value="x")
    assert rules_of(rules.check(spec, {}, None, set())) == {"TARGET_MISSING"}


def test_reserved_targets():
    for target in ("Email", "Status", "Partner__c", "CPQ_Copy__c", "Formula__c", "Ext_Key__c"):
        assert "TARGET_RESERVED" in rules_of(run("Constant", target=target, constant="x")), target


def test_target_must_be_createable_and_updateable():
    assert rules_of(run(source="Short_Src__c", target="Read_Only__c")) == {"TARGET_NOT_WRITABLE"}


def test_one_active_custom_mapping_per_target():
    assert rules_of(run(source="Short_Src__c", target="Long_Note__c", active={"Long_Note__c"})) == {"TARGET_DUPLICATE"}


def test_source_rules():
    assert rules_of(run(source="Missing__c")) == {"SOURCE_MISSING"}
    assert rules_of(run(source="SBQQ__Account__r.Name")) == {"SOURCE_MISSING"}      # no relationship paths
    assert rules_of(run(source="SBQQ__Account__c")) == {"SOURCE_UNSUPPORTED"}       # reference
    assert rules_of(run(source="Tags__c")) == {"SOURCE_UNSUPPORTED"}                # multipicklist
    assert rules_of(run(source=None)) == {"SOURCE_MISSING"}


def test_text_length_must_fit():
    assert run(source="Short_Src__c", target="Short_Note__c").ok
    assert rules_of(run(source="Mid_Src__c", target="Short_Note__c")) == {"TYPE_MISMATCH"}


def test_picklists():
    assert rules_of(run(source="Region_Src__c", target="Region__c")) == {"TYPE_MISMATCH"}   # LATAM missing
    assert run(source="Region_Ok__c", target="Region__c").ok
    assert run(source="Region_Src__c", target="Open_Region__c").ok                         # unrestricted
    assert run(source="Region_Src__c", target="Long_Note__c").ok                           # picklist -> text
    assert rules_of(run(source="Region_Src__c", target="Seats__c")) == {"TYPE_MISMATCH"}


def test_numbers_must_keep_every_digit():
    assert rules_of(run(source="Seats_Src__c", target="Seats__c")) == {"TYPE_MISMATCH"}    # 18 digits into 5
    assert run(source="Seats_Small__c", target="Seats__c").ok
    assert rules_of(run(source="Rate_Src__c", target="Rate__c")) == {"TYPE_MISMATCH"}      # 3 decimals into 2
    assert run(source="Seats_Small__c", target="Big__c").ok


def test_dates_and_booleans_match_exactly():
    assert run(source="Go_Live_Src__c", target="Go_Live__c").ok
    assert rules_of(run(source="Go_Live_Src__c", target="Signed_At__c")) == {"TYPE_MISMATCH"}
    assert run(source="Flag_Src__c", target="Flag__c").ok
    assert rules_of(run(source="Flag_Src__c", target="Long_Note__c")) == {"TYPE_MISMATCH"}


def test_constants_are_stored_canonical():
    cases = [
        ("Seats__c", " 12 ", "12"), ("Big__c", "1250.50", "1250.5"), ("Flag__c", "TRUE", "true"),
        ("Go_Live__c", "2026-01-31", "2026-01-31"), ("Signed_At__c", "2026-01-31T10:00:00+05:30", "2026-01-31T04:30:00.000Z"),
        ("Region__c", "emea", "EMEA"), ("Long_Note__c", "Migrated", "Migrated"),
    ]
    for target, value, canonical in cases:
        r = run("Constant", target=target, constant=value)
        assert r.ok, (target, r.issues)
        assert r.resolved["constantValue"] == canonical, target


def test_invalid_constants():
    for target, value in [("Seats__c", "abc"), ("Seats__c", "123456"), ("Seats__c", "1e40"), ("Rate__c", "1.234"),
                          ("Flag__c", "yes"), ("Go_Live__c", "31/01/2026"), ("Signed_At__c", "2026-01-31T10:00:00"),
                          ("Region__c", "LATAM"), ("Short_Note__c", "x" * 21), ("Long_Note__c", ""), ("Long_Note__c", "x" * 256)]:
        assert rules_of(run("Constant", target=target, constant=value)) == {"CONSTANT_INVALID"}, (target, value)


def test_kind_must_match_its_inputs():
    assert "KIND" in rules_of(run("Constant", target="Long_Note__c", constant="x", source="Short_Src__c"))
    assert "KIND" in rules_of(run("Field Copy", target="Long_Note__c", source="Short_Src__c", constant="x"))
    assert "KIND" in rules_of(run("Formula", target="Long_Note__c"))


def test_every_failing_rule_is_reported():
    r = run(source="SBQQ__Account__c", target="Read_Only__c", active={"Read_Only__c"})
    assert rules_of(r) == {"TARGET_NOT_WRITABLE", "TARGET_DUPLICATE", "SOURCE_UNSUPPORTED"}


def test_candidates_hide_what_cannot_be_mapped():
    pair = rules.PAIRS["quote"]
    names = {c["name"] for c in rules.target_candidates(pair, QUOTE_TARGETS, {"Long_Note__c"})}
    assert names == {"Description", "Short_Note__c", "Region__c", "Open_Region__c", "Seats__c", "Rate__c", "Big__c",
                     "Go_Live__c", "Signed_At__c", "Flag__c"}
    sources = {c["name"] for c in rules.source_candidates(QUOTE_SOURCES)}
    assert "SBQQ__Account__c" not in sources and "Tags__c" not in sources and "SBQQ__Notes__c" in sources


def test_rca_pricing_ramp_and_lifecycle_fields_are_reserved():
    pair = rules.PAIRS["order_item"]
    for name in ("GrossUnitPrice", "AppliedDiscount", "TotalAmountOverride", "RampIdentifier", "SegmentType", "Type",
                 "OrderManagementReferenceIdentifier", "RLM_RampMode__c", "ValidationResult"):
        assert rules.target_reserved_reason(pair, f(name, length=255)), name
    for name in ("Description", "CustomProductName", "UnitCost", "PoNumber"):
        assert rules.target_reserved_reason(pair, f(name, length=255)) is None, name
