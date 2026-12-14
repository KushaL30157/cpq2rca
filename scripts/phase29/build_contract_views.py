r"""Generate the CPQ / RCA contract views (Phase 29b): 2 record types, 2 page layouts, 2 Lightning record pages and the
profile assignments. Sources are the org's own layouts / pages, retrieved read-only into a folder given as argument:
  sf project retrieve start --metadata "Layout:Contract-SBQQ__CPQ Contract Layout" "Layout:Contract-RLM Contract Layout"
     "FlexiPage:Contract_Record_Page" "FlexiPage:RLM_Contract_Record_Page" --target-metadata-dir <dir> --unzip
  python scripts/phase29/build_contract_views.py <dir>\unpackaged\unpackaged
"""
import re
import sys
from pathlib import Path

SRC = Path(sys.argv[1])
APP = Path(__file__).resolve().parents[2] / "force-app/main/default"
CPQ_LAYOUT, RCA_LAYOUT = "Contract-CPQ Contract View", "Contract-RCA Contract View"
CPQ_PAGE, RCA_PAGE = "CPQ_Contract_Record_Page", "RCA_Contract_Record_Page"
PROFILES = ["Admin", "RLM Sales Representative"]
# Lightning page assignment by record type must name an app (Salesforce rule). The apps contracts are opened from:
APPS = ["RLM_Revenue_Cloud", "standard__LightningSales", "standard__SalesforceContracts", "standard__OperationsConsole"]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print("wrote", path.relative_to(APP))


# ---------- record types ----------
for name, label, desc in (("CPQ_Contract", "CPQ Contract", "Contract created by Salesforce CPQ (has SBQQ__Quote__c). Shows the CPQ view."),
                          ("RCA_Contract", "RCA Contract", "Revenue Cloud contract, including contracts created by the CPQ to RCA migration. Shows the RCA view.")):
    write(APP / f"objects/Contract/recordTypes/{name}.recordType-meta.xml", f"""<?xml version="1.0" encoding="UTF-8"?>
<RecordType xmlns="http://soap.sforce.com/2006/04/metadata">
    <fullName>{name}</fullName>
    <active>true</active>
    <description>{desc}</description>
    <label>{label}</label>
</RecordType>
""")


# ---------- layouts ----------
def section(label: str, field: str, field2: str | None = None) -> str:
    return f"""    <layoutSections>
        <customLabel>true</customLabel>
        <detailHeading>true</detailHeading>
        <editHeading>true</editHeading>
        <label>{label}</label>
        <layoutColumns>
            <layoutItems>
                <behavior>Readonly</behavior>
                <field>{field}</field>
            </layoutItems>
        </layoutColumns>
{column(field2)}        <style>TwoColumnsTopToBottom</style>
    </layoutSections>
"""


def column(field: str | None) -> str:
    if not field:
        return "        <layoutColumns/>\n"
    return f"""        <layoutColumns>
            <layoutItems>
                <behavior>Readonly</behavior>
                <field>{field}</field>
            </layoutItems>
        </layoutColumns>
"""


def related(name: str, fields=()) -> str:
    return "    <relatedLists>\n" + "".join(f"        <fields>{f}</fields>\n" for f in fields) + \
        f"        <relatedList>{name}</relatedList>\n    </relatedLists>\n"


def add_section(xml: str, block: str) -> str:
    i = xml.rindex("</layoutSections>") + len("</layoutSections>\n")
    return xml[:i] + block + xml[i:]


def add_related_before_history(xml: str, blocks: str) -> str:
    i = xml.index("<relatedList>RelatedEntityHistoryList</relatedList>")
    start = xml.rindex("    <relatedLists>", 0, i)
    return xml[:start] + blocks + xml[start:]


JOB_FIELDS = ("NAME", "Status__c", "Stage__c", "Error_Code__c", "Attempt__c", "Completed_At__c")
cpq = (SRC / "layouts/Contract-SBQQ__CPQ Contract Layout.layout").read_text(encoding="utf-8")
cpq = add_section(cpq, section("Migration to RCA", "Migrated_To_RCA_Contract__c"))
cpq = add_related_before_history(cpq, related("OrderItem.SBQQ__Contract__c")
                                 + related("Opportunity.SBQQ__AmendedContract__c", ("OPPORTUNITY.NAME", "OPPORTUNITY.STAGE_NAME", "OPPORTUNITY.AMOUNT", "OPPORTUNITY.CLOSE_DATE"))
                                 + related("Migration_Job__c.CPQ_Contract__c", JOB_FIELDS + ("RCA_Contract__c",)))
write(APP / f"layouts/{CPQ_LAYOUT}.layout-meta.xml", cpq)

rca = (SRC / "layouts/Contract-RLM Contract Layout.layout").read_text(encoding="utf-8")
rca = re.sub(r"    <relatedLists>(?:(?!</relatedLists>).)*<relatedList>SBQQ__Subscription__c\.SBQQ__Contract__c</relatedList>\s*</relatedLists>\n",
             "", rca, flags=re.S)
# Phase 39 (D-160): no CPQ Amend on the RCA page (a CPQ contract migrated in place gets it too)
rca = rca.replace("    <customButtons>SBQQ__Amend</customButtons>\n", "")
rca = add_section(rca, section("Migrated from CPQ", "Legacy_CPQ_Contract__c", "RCA_Managed__c"))
rca = add_related_before_history(rca, related("Contract.Migrated_To_RCA_Contract__c", ("CONTRACT.CONTRACT_NUMBER", "CONTRACT.STATUS", "CONTRACT.START_DATE"))
                                 + related("Migration_Job__c.RCA_Contract__c", JOB_FIELDS + ("CPQ_Contract__c",)))
write(APP / f"layouts/{RCA_LAYOUT}.layout-meta.xml", rca)


# ---------- Lightning record pages ----------
def regions(xml: str) -> list[str]:
    return re.findall(r"    <flexiPageRegions>.*?</flexiPageRegions>\n", xml, re.S)


def region_name(block: str) -> str:
    return re.findall(r"<name>([^<]*)</name>\s*<type>(?:Region|Facet)</type>", block)[-1]


base = (SRC / "flexipages/Contract_Record_Page.flexipage").read_text(encoding="utf-8")
drop_facets = {"documentTabContent", "obligationTabContent", "assetTabContent", "contractPricingTabContent"}
for block in regions(base):
    if region_name(block) in drop_facets:
        base = base.replace(block, "")
for tab in ("documentTab", "obligationTab", "assetTab", "contractPricingTab"):
    base = re.sub(rf"        <itemInstances>\s*<componentInstance>(?:(?!</itemInstances>).)*<identifier>{tab}</identifier>\s*</componentInstance>\s*</itemInstances>\n",
                  "", base, flags=re.S)
base = base.replace("<masterLabel>Contract Record Page</masterLabel>", "<masterLabel>CPQ Contract Record Page</masterLabel>")
write(APP / f"flexipages/{CPQ_PAGE}.flexipage-meta.xml", base)


def dynamic_related(api: str, label: str, fields: list[str], ident: str) -> str:
    items = "".join(f"""                        <valueListItems>
                            <value>{f}</value>
                        </valueListItems>
""" for f in fields)
    return f"""        <itemInstances>
            <componentInstance>
                <componentInstanceProperties>
                    <name>adminFilters</name>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>maxRecordsToDisplay</name>
                    <value>10</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>parentFieldApiName</name>
                    <value>Contract.Id</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>relatedListApiName</name>
                    <value>{api}</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>relatedListDisplayType</name>
                    <value>ADVGRID</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>relatedListFieldAliases</name>
                    <valueList>
{items}                    </valueList>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>relatedListLabel</name>
                    <value>{label}</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>showActionBar</name>
                    <value>false</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>sortFieldAlias</name>
                    <value>__DEFAULT__</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>sortFieldOrder</name>
                    <value>Default</value>
                </componentInstanceProperties>
                <componentName>lst:dynamicRelatedList</componentName>
                <identifier>{ident}</identifier>
            </componentInstance>
        </itemInstances>
"""


def append_items(xml: str, region: str, items: str) -> str:
    block = next(b for b in regions(xml) if region_name(b) == region)
    cut = block.rindex("</itemInstances>\n") + len("</itemInstances>\n")
    return xml.replace(block, block[:cut] + items + block[cut:])


rlm = (SRC / "flexipages/RLM_Contract_Record_Page.flexipage").read_text(encoding="utf-8")
rlm = append_items(rlm, "maintabs", """        <itemInstances>
            <componentInstance>
                <componentInstanceProperties>
                    <name>body</name>
                    <value>migrationTabContent</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>title</name>
                    <value>Migration &amp; All Related</value>
                </componentInstanceProperties>
                <componentName>flexipage:tab</componentName>
                <identifier>migrationTab</identifier>
            </componentInstance>
        </itemInstances>
""")
rlm = append_items(rlm, "detailTabContent", """        <itemInstances>
            <componentInstance>
                <componentInstanceProperties>
                    <name>columns</name>
                    <value>Facet-migration-columns</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>horizontalAlignment</name>
                    <value>false</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>label</name>
                    <value>Migrated from CPQ</value>
                </componentInstanceProperties>
                <componentName>flexipage:fieldSection</componentName>
                <identifier>flexipage_fieldSection_migration</identifier>
            </componentInstance>
        </itemInstances>
""")
rlm = rlm.replace("    <masterLabel>", """    <flexiPageRegions>
        <itemInstances>
            <componentInstance>
                <componentInstanceProperties>
                    <name>relatedListComponentOverride</name>
                    <value>NONE</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>rowsToDisplay</name>
                    <value>10</value>
                </componentInstanceProperties>
                <componentInstanceProperties>
                    <name>showActionBar</name>
                    <value>true</value>
                </componentInstanceProperties>
                <componentName>force:relatedListContainer</componentName>
                <identifier>force_relatedListContainer_migration</identifier>
            </componentInstance>
        </itemInstances>
        <name>migrationTabContent</name>
        <type>Facet</type>
    </flexiPageRegions>
    <flexiPageRegions>
        <itemInstances>
            <componentInstance>
                <componentInstanceProperties>
                    <name>body</name>
                    <value>Facet-migration-column1</value>
                </componentInstanceProperties>
                <componentName>flexipage:column</componentName>
                <identifier>flexipage_column_migration1</identifier>
            </componentInstance>
        </itemInstances>
        <name>Facet-migration-columns</name>
        <type>Facet</type>
    </flexiPageRegions>
    <flexiPageRegions>
        <itemInstances>
            <fieldInstance>
                <fieldInstanceProperties>
                    <name>uiBehavior</name>
                    <value>readonly</value>
                </fieldInstanceProperties>
                <fieldItem>Record.Legacy_CPQ_Contract__c</fieldItem>
                <identifier>RecordLegacy_CPQ_Contract_cField</identifier>
            </fieldInstance>
        </itemInstances>
        <name>Facet-migration-column1</name>
        <type>Facet</type>
    </flexiPageRegions>
    <masterLabel>""", 1)
rlm = re.sub(r"<masterLabel>[^<]*</masterLabel>", "<masterLabel>RCA Contract Record Page</masterLabel>", rlm)
write(APP / f"flexipages/{RCA_PAGE}.flexipage-meta.xml", rlm)


# ---------- profile assignments (partial profile metadata: only these elements are changed) ----------
for profile in PROFILES:
    write(APP / f"profiles/{profile}.profile-meta.xml", f"""<?xml version="1.0" encoding="UTF-8"?>
<Profile xmlns="http://soap.sforce.com/2006/04/metadata">
    <custom>{'false' if profile == 'Admin' else 'true'}</custom>
    <layoutAssignments>
        <layout>{CPQ_LAYOUT}</layout>
        <recordType>Contract.CPQ_Contract</recordType>
    </layoutAssignments>
    <layoutAssignments>
        <layout>{RCA_LAYOUT}</layout>
        <recordType>Contract.RCA_Contract</recordType>
    </layoutAssignments>
    <recordTypeVisibilities>
        <default>false</default>
        <recordType>Contract.CPQ_Contract</recordType>
        <visible>true</visible>
    </recordTypeVisibilities>
    <recordTypeVisibilities>
        <default>true</default>
        <recordType>Contract.RCA_Contract</recordType>
        <visible>true</visible>
    </recordTypeVisibilities>
</Profile>
""")


# ---------- app-level page assignments (Lightning App Builder stores "app + record type + profile" here) ----------
for app in APPS:
    xml = (SRC / f"applications/{app}.app").read_text(encoding="utf-8")
    xml = re.sub(r"    <profileActionOverrides>(?:(?!</profileActionOverrides>).)*<pageOrSobjectType>Contract</pageOrSobjectType>"
                 r"(?:(?!</profileActionOverrides>).)*</profileActionOverrides>\n", "", xml, flags=re.S)
    blocks = "".join(f"""    <profileActionOverrides>
        <actionName>View</actionName>
        <content>{page}</content>
        <formFactor>Large</formFactor>
        <pageOrSobjectType>Contract</pageOrSobjectType>
        <profile>{profile}</profile>
        <recordType>Contract.{rt}</recordType>
        <type>Flexipage</type>
    </profileActionOverrides>
""" for profile in PROFILES for rt, page in (("CPQ_Contract", CPQ_PAGE), ("RCA_Contract", RCA_PAGE)))
    anchor = re.search(r"^    <(setupExperience|subscriberManagementSettings|tabs|uiType|utilityBar)>", xml, re.M)
    xml = xml[:anchor.start()] + blocks + xml[anchor.start():]
    write(APP / f"applications/{app}.app-meta.xml", xml)
