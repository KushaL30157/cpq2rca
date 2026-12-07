r"""Phase 33: build pricing procedure version V2, which pins a replayed CPQ amendment line to its CPQ net total.

    python scripts/phase33/build_pricing_metadata.py      # -> rca-pricing/ (V1 unchanged and active, V2 inactive)
    sf project deploy start --metadata-dir rca-pricing --target-org cpq2rca --wait 30
    python scripts/phase33/switch_version.py v2           # make V2 the active version (v1 = roll back)

Input: the untouched org copy of RLM_DefaultPricingProcedure in scripts/phase33/backup/ (retrieved 2026-12-07).

V2 = V1 plus one group, run right after proration, cost and margin and before "Assign TotalLineAmount to ItemSubtotal...":
    filter: CPQNetTotal__c is not null
    assign: CPQNetTotal__c -> TotalLineAmount, CPQNetTotal__c -> ItemNetTotalPrice
The next (unchanged) step copies them to ItemSubtotal / ItemTotalPrice, and the header sums follow. NetUnitPrice is left as
RCA computes it (the real per-term price), so later RCA amendments and renewals keep the true price. Lines without the
value - every line that is not a replayed CPQ amendment - never enter the group.

Lessons from the org (2026-12-07):
- The context tag CPQNetTotal__c (attribute CPQ_Net_Total__c on SalesTransactionItem, hydrated from
  OrderItem.CPQ_Net_Total__c in OrderEntitiesMapping) was added in Setup > Context Definitions. The same change deployed
  through the Metadata API made every pricing call fail ("couldn't fetch the data for RLM_SalesTransactionContext") and
  was rolled back. Make context changes in the Setup UI.
- With the attribute mapped for OrderItem only, V2 priced orders but every quote failed with the same error: a tag the
  procedure reads must be mapped in QuoteEntitiesMapping too (QuoteLineItem.CPQ_Net_Total__c), like RampMode__c is.
- A deploy that changes the active V1 fails ("LatestVersionSnapshotId not found"), so V1 is shipped unchanged and the
  active version is switched on the ExpressionSetVersion records (switch_version.py).
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BACKUP = HERE / "backup"
ESD = "expressionSetDefinition/RLM_DefaultPricingProcedure.expressionSetDefinition"
TAG = "CPQNetTotal__c"           # context TAG (the procedure reads tags) of attribute CPQ_Net_Total__c
GROUP = "ApplymigratedCPQnettotal"
INSERT_AT = 29     # top-level sequence of "Assign TotalLineAmount to ItemSubtotal and ItemNetTotalPrice to ItemTotalPrice"
PACKAGE = """<?xml version="1.0" encoding="UTF-8"?>
<Package xmlns="http://soap.sforce.com/2006/04/metadata">
    <types>
        <members>RLM_DefaultPricingProcedure</members>
        <name>ExpressionSetDefinition</name>
    </types>
    <version>68.0</version>
</Package>
"""


def one(pattern: str, text: str, flags=re.S) -> re.Match:
    found = list(re.finditer(pattern, text, flags))
    if len(found) != 1:
        raise SystemExit(f"expected exactly one match for {pattern[:80]!r}, found {len(found)}")
    return found[0]


def step(name, label, seq, step_type, parent=None, body=""):
    parent_xml = f"\n            <parentStep>{parent}</parentStep>" if parent else ""
    return f"""<steps>{body}
            <hasNestedExplainability>false</hasNestedExplainability>
            <label>{label}</label>
            <name>{name}</name>{parent_xml}
            <resultIncluded>false</resultIncluded>
            <sequenceNumber>{seq}</sequenceNumber>
            <shouldExposExecPathMsgOnly>true</shouldExposExecPathMsgOnly>
            <shouldExposeConditionDetails>false</shouldExposeConditionDetails>
            <shouldShowExplExternally>false</shouldShowExplExternally>
            <stepType>{step_type}</stepType>
        </steps>
        """


def param(name, value, kind, is_input=True):
    return f"""
                <parameters>
                    <input>{'true' if is_input else 'false'}</input>
                    <name>{name}</name>
                    <output>{'false' if is_input else 'true'}</output>
                    <type>{kind}</type>
                    <value>{value}</value>
                </parameters>"""


def section(i, source, target):
    """Same JSON shape as the org's own assignment steps (e.g. 'Assign InclusivePriceConstant to TotalLineAmount')."""
    return ('{&quot;whereConditions&quot;:[{&quot;field&quot;:{&quot;dataType&quot;:&quot;Currency&quot;,&quot;name&quot;:'
            f'&quot;section-{i}-input1&quot;,&quot;value&quot;:&quot;{source}&quot;,&quot;allowCompatibleDataTypes&quot;:true}},'
            '&quot;value&quot;:{&quot;dataType&quot;:&quot;Currency&quot;,&quot;name&quot;:'
            f'&quot;section-{i}-output&quot;,&quot;value&quot;:&quot;{target}&quot;,&quot;allowCompatibleDataTypes&quot;:true}}}}]}}')


NEW_STEPS = (
    step(GROUP, "Apply migrated CPQ net total", INSERT_AT, "ListGroup")
    + step("FilterlineswithmigratedCPQnettotal", "Filter lines with a migrated CPQ net total", 1, "AdvancedListFilter",
           GROUP, f"""
            <advancedCondition>
                <conditionLogic>1</conditionLogic>
                <criteria>
                    <operator>IsNotNull</operator>
                    <sequenceNumber>1</sequenceNumber>
                    <sourceFieldName>{TAG}</sourceFieldName>
                </criteria>
            </advancedCondition>""")
    + step("AssignmigratedCPQnettotaltoTotalLineAmountandItemNetTotalPrice",
           "Assign migrated CPQ net total to TotalLineAmount and ItemNetTotalPrice", 2, "BusinessKnowledgeModel", GROUP,
           """
            <actionType>AssignmentElement</actionType>
            <customElement>"""
           + param("section-0-input1", TAG, "Parameter")
           + param("section-1-input1", TAG, "Parameter")
           + param("sectionCount", "2", "Literal")
           + param("sectionJsonString1", "{&quot;whereConditions&quot;:[]}", "Literal")
           + param("sectionJsonString2", section(0, TAG, "TotalLineAmount"), "Literal")
           + param("sectionJsonString3", section(1, TAG, "ItemNetTotalPrice"), "Literal")
           + param("section-0-output", "TotalLineAmount", "Parameter", False)
           + param("section-1-output", "ItemNetTotalPrice", "Parameter", False)
           + """
            </customElement>
            <description>Assignment</description>""")
)


def build_procedure(xml: str) -> str:
    """V1 exactly as retrieved (still active) + V2 (inactive) = V1's steps plus the guarded group."""
    v1 = one(r"<versions>.*?</versions>", xml).group(0)
    if "<fullName>RLM_DefaultPricingProcedure_V1</fullName>" not in v1 or "<status>Active</status>" not in v1:
        raise SystemExit("backup V1 is not the active V1")
    v2 = v1.replace("<fullName>RLM_DefaultPricingProcedure_V1</fullName>", "<fullName>RLM_DefaultPricingProcedure_V2</fullName>")
    v2 = v2.replace("<versionNumber>1</versionNumber>", "<versionNumber>2</versionNumber>")
    v2 = v2.replace("<status>Active</status>", "<status>Inactive</status>")
    v2 = v2.replace("<description>Revenue Management Default Pricing Procedure</description>",
                    "<description>Revenue Management Default Pricing Procedure. V2 (Phase 33): pins replayed CPQ amendment lines "
                    "to OrderItem.CPQ_Net_Total__c</description>", 1)

    def shift(m: re.Match) -> str:     # top-level steps from INSERT_AT on move down by one
        s = m.group(0)
        if "<parentStep>" in s:
            return s
        seq = int(re.search(r"<sequenceNumber>(\d+)</sequenceNumber>", s).group(1))
        return s if seq < INSERT_AT else s.replace(f"<sequenceNumber>{seq}</sequenceNumber>",
                                                    f"<sequenceNumber>{seq + 1}</sequenceNumber>")
    v2 = re.sub(r"<steps>.*?</steps>", shift, v2, flags=re.S)
    first_var = v2.index("<variables>")
    v2 = v2[:first_var] + NEW_STEPS + v2[first_var:]
    return xml.replace(v1, v1 + "\n    " + v2)


# ---------- V3 (D-148): pin per unit, so a line RCA splits into details still adds up to the CPQ total ----------
#
#    python scripts/phase33/build_pricing_metadata.py v3   # -> rca-pricing-v3/ (V1 + active V2 unchanged, V3 inactive)
#    sf project deploy start --metadata-dir rca-pricing-v3 --target-org cpq2rca --wait 30
#    python scripts/phase33/switch_version.py v3           # (v2 = back to the per-line pin, v1 = original procedure)
#
# Input: the org copy with V1 (inactive) and V2 (active) in scripts/phase33/backup-v2/ (retrieved 2026-12-07).
# V3 = V1 plus one group at the same place as V2's, reading the tag CPQNetTotalPerUnit__c (attribute
# CPQ_Net_Total_Per_Unit__c, mapped from OrderItem / QuoteLineItem.CPQ_Net_Total_Per_Unit__c):
#    filter:  CPQNetTotalPerUnit__c is not null
#    formula: CPQNetTotalPerUnit__c * LineItemQuantity -> ItemNetTotalPrice   (same shape as the org's own
#             "Calculate item net total price for lines with last-transaction pricing")
#    assign:  ItemNetTotalPrice -> TotalLineAmount
# Why: V2 assigns the whole CPQ line total, but RCA prices a decrease / cancel of an asset that changed more than once
# as one part per earlier asset state (OrderItemDetail), and each part got the whole total (K19: -750 vs CPQ -375).
# Per unit, each part gets its share (-10 x 25 + -5 x 25 = -375). V3 does not read CPQNetTotal__c (kept on the lines
# for the record only).

BACKUP_V2 = HERE / "backup-v2"
V3_TAG = "CPQNetTotalPerUnit__c"
V3_GROUP = "ApplymigratedCPQnettotalperunit"


def formula_step(name, label, seq, parent, formula, output):
    return step(name, label, seq, "BusinessKnowledgeModel", parent, """
            <actionType>FormulaBasedPricing</actionType>
            <customElement>"""
                + param("formula-section-0-input", formula, "Formula")
                + param("formulaSectionCount", "1", "Literal")
                + param("HideWaterfall", "false", "Literal")
                + param("sectionCount", "0", "Literal")
                + param("selectedFunction", "Get", "Literal")
                + param("IsRealTime", "false", "Literal")
                + param("formula-section-0-output", output, "Parameter", False)
                + param("Output Variable", output, "Parameter", False)
                + """
            </customElement>
            <description>Formula Based Pricing</description>""")


V3_STEPS = (
    step(V3_GROUP, "Apply migrated CPQ net total per unit", INSERT_AT, "ListGroup")
    + step("FilterlineswithmigratedCPQnettotalperunit", "Filter lines with a migrated CPQ net total per unit", 1,
           "AdvancedListFilter", V3_GROUP, f"""
            <advancedCondition>
                <conditionLogic>1</conditionLogic>
                <criteria>
                    <operator>IsNotNull</operator>
                    <sequenceNumber>1</sequenceNumber>
                    <sourceFieldName>{V3_TAG}</sourceFieldName>
                </criteria>
            </advancedCondition>""")
    + formula_step("CalculateItemNetTotalPricefrommigratedCPQnettotalperunit",
                   "Calculate item net total price from the migrated CPQ net total per unit", 2, V3_GROUP,
                   f"{V3_TAG} * LineItemQuantity", "ItemNetTotalPrice")
    + step("AssignItemNetTotalPricetoTotalLineAmountformigratedlines",
           "Assign item net total price to TotalLineAmount for migrated lines", 3, "BusinessKnowledgeModel", V3_GROUP,
           """
            <actionType>AssignmentElement</actionType>
            <customElement>"""
           + param("section-0-input1", "ItemNetTotalPrice", "Parameter")
           + param("sectionCount", "1", "Literal")
           + param("sectionJsonString1", "{&quot;whereConditions&quot;:[]}", "Literal")
           + param("sectionJsonString2", section(0, "ItemNetTotalPrice", "TotalLineAmount"), "Literal")
           + param("section-0-output", "TotalLineAmount", "Parameter", False)
           + """
            </customElement>
            <description>Assignment</description>""")
)


def build_v3(xml: str) -> str:
    """Every existing version exactly as retrieved (the active one must not change) + V3 (inactive) = V1 + the group."""
    versions = re.findall(r"<versions>.*?</versions>", xml, re.S)
    if any("<fullName>RLM_DefaultPricingProcedure_V3</fullName>" in v for v in versions):
        raise SystemExit("the org copy already has V3")
    v1 = one(r"<versions>(?:(?!</versions>).)*?<fullName>RLM_DefaultPricingProcedure_V1</fullName>.*?</versions>", xml).group(0)
    v3 = v1.replace("<fullName>RLM_DefaultPricingProcedure_V1</fullName>", "<fullName>RLM_DefaultPricingProcedure_V3</fullName>")
    v3 = v3.replace("<versionNumber>1</versionNumber>", "<versionNumber>3</versionNumber>")
    v3 = v3.replace("<status>Active</status>", "<status>Inactive</status>")
    v3 = v3.replace("<description>Revenue Management Default Pricing Procedure</description>",
                    "<description>Revenue Management Default Pricing Procedure. V3 (Phase 33, D-148): pins replayed CPQ "
                    "amendment lines per unit (CPQ_Net_Total_Per_Unit__c x quantity)</description>", 1)

    def shift(m: re.Match) -> str:
        s = m.group(0)
        if "<parentStep>" in s:
            return s
        seq = int(re.search(r"<sequenceNumber>(\d+)</sequenceNumber>", s).group(1))
        return s if seq < INSERT_AT else s.replace(f"<sequenceNumber>{seq}</sequenceNumber>",
                                                    f"<sequenceNumber>{seq + 1}</sequenceNumber>")
    v3 = re.sub(r"<steps>.*?</steps>", shift, v3, flags=re.S)
    first_var = v3.index("<variables>")
    v3 = v3[:first_var] + V3_STEPS + v3[first_var:]
    last = versions[-1]
    return xml.replace(last, last + "\n    " + v3)


def main():
    v3 = len(sys.argv) > 1 and sys.argv[1] == "v3"
    out = ROOT / ("rca-pricing-v3" if v3 else "rca-pricing")
    esd = ((BACKUP_V2 if v3 else BACKUP) / ESD).read_text(encoding="utf-8")
    (out / ESD).parent.mkdir(parents=True, exist_ok=True)
    (out / ESD).write_text(build_v3(esd) if v3 else build_procedure(esd), encoding="utf-8", newline="\n")   # org copies use LF
    (out / "package.xml").write_text(PACKAGE, encoding="utf-8", newline="\n")
    print("built", out)


if __name__ == "__main__":
    main()
