"""Phase 41 data shapes: one captured automation (Component) and its versions."""
from dataclasses import asdict, dataclass, field

# Automation_Component__c.Type__c / Automation_Exclusion__mdt.Type__c
VALIDATION_RULE = "ValidationRule"
WORKFLOW_RULE = "WorkflowRule"
APEX_TRIGGER = "ApexTrigger"
FLOW = "Flow"
PROCESS_BUILDER = "ProcessBuilder"

# Automation_Component__c.Action__c
DEACTIVATE = "Deactivate"
EXCLUDED = "Excluded"
MANAGED = "Managed"
REPORT_ONLY = "ReportOnly"

# How an automation is started; only "record" and "process" ones run on the migration's writes.
RECORD = "record"
PROCESS = "process"
SCHEDULED = "scheduled"
PLATFORM_EVENT = "platform_event"

# Metadata API type used to retrieve / deploy each automation type
METADATA_TYPE = {VALIDATION_RULE: "ValidationRule", WORKFLOW_RULE: "WorkflowRule", APEX_TRIGGER: "ApexTrigger",
                 FLOW: "Flow", PROCESS_BUILDER: "Flow"}

EXCERPT_MAX = 131072  # Automation_Version__c.Metadata_Excerpt__c length


@dataclass
class Version:
    salesforce_id: str
    status: str
    is_active: bool
    number: int | None = None          # flows only
    api_version: str | None = None
    last_modified: str | None = None
    last_modified_by: str | None = None
    sha256: str | None = None
    excerpt: str | None = None
    record_id: str | None = None


@dataclass
class Component:
    type: str
    full_name: str                     # Metadata API full name (validation / workflow rule: Object.RuleName)
    object: str | None
    namespace: str | None
    salesforce_id: str                 # rule / trigger Id, or the flow definition Id (300...)
    trigger_kind: str = RECORD
    original_active: bool = True
    active_version: int | None = None  # flows: the version number active when captured
    active_version_id: str | None = None
    last_modified: str | None = None
    action: str = ""
    exclusion_reason: str | None = None
    state: str = "Captured"
    sha256: str | None = None          # sha256 of this automation's part of the retrieved metadata
    versions: list[Version] = field(default_factory=list)
    record_id: str | None = None

    @property
    def metadata_type(self) -> str:
        return METADATA_TYPE[self.type]

    def unique_key(self, snapshot_id: str) -> str:
        return f"{snapshot_id}|{self.type}|{self.full_name}"

    def to_dict(self) -> dict:
        return asdict(self)
