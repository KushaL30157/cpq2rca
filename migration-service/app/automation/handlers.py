"""One handler per automation type (Phase 41 design, section 4): discover the active ones, fingerprint the part of the
retrieved metadata that belongs to each, and (41e) say which files a component lives in and what its switched-off form
is. Rules and triggers are restored by deploying their retrieved files; flows by reactivating the captured version
number, never by deploying flow XML (that can create a new flow version).

Reads (41b): validation rules, workflow rules and flow versions through the Tooling API; Apex triggers through the
standard REST query (the Tooling API refuses ApexTrigger for the integration user); flow definitions through
FlowDefinitionView.
"""
import hashlib
import re
from typing import Protocol

from app.automation.models import (APEX_TRIGGER, EXCERPT_MAX, FLOW, PLATFORM_EVENT, PROCESS, PROCESS_BUILDER, RECORD,
                                   SCHEDULED, VALIDATION_RULE, WORKFLOW_RULE, Component, Version)

RECORD_TRIGGERS = ("RecordBeforeSave", "RecordAfterSave", "RecordBeforeDelete")


class MissingMetadata(RuntimeError):
    """The retrieved zip lacks the part of a component we must back up."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def excerpt(text: str) -> str:
    return text if len(text) <= EXCERPT_MAX else text[:EXCERPT_MAX - 40] + "\n<!-- cut; full file in backup -->"


def _who(row: dict) -> str | None:
    return (row.get("LastModifiedBy") or {}).get("Name")


def _quote(values) -> str:
    return ",".join("'" + v.replace("'", "\\'") + "'" for v in sorted(values))


class OrgReader(Protocol):
    def query(self, soql: str) -> list[dict]: ...
    def tooling_query(self, soql: str) -> list[dict]: ...


def _block(xml: str, container: str, name: str) -> str:
    m = re.search(rf"<{container}>\s*<fullName>{re.escape(name)}</fullName>.*?</{container}>", xml, re.S)
    if not m:
        raise MissingMetadata(f"<{container}> {name} not in the retrieved file")
    return m.group(0)


def _set_in_block(xml: str, container: str, name: str, old: str, new: str) -> str:
    block = _block(xml, container, name)
    if old not in block:
        raise MissingMetadata(f"<{container}> {name}: {old} not found")
    return xml.replace(block, block.replace(old, new, 1), 1)


def drop_blocks(xml: str, container: str, keep: set[str]) -> str:
    """The file without the <container> blocks whose fullName is not in keep (to deploy only some rules of an object)."""
    def repl(m):
        return m.group(0) if m.group(1) in keep else ""
    out = re.sub(rf"[ \t]*<{container}>\s*<fullName>([^<]+)</fullName>.*?</{container}>\n?", repl, xml, flags=re.S)
    return out


class _RuleHandler:
    """Validation and workflow rules: one block inside a shared per-object file."""
    folder = suffix = container = ""

    def path(self, c: Component) -> str:
        return f"{self.folder}/{c.object}.{self.suffix}"

    def paths(self, c: Component) -> list[str]:
        return [self.path(c)]

    def rule(self, c: Component) -> str:
        return c.full_name.split(".", 1)[1]

    def digest(self, c: Component, files: dict[str, bytes]) -> str:
        path = self.path(c)
        if path not in files:
            raise MissingMetadata(f"{path} not retrieved for {c.full_name}")
        return sha256(_block(files[path].decode("utf-8"), self.container, self.rule(c)).encode("utf-8"))

    def switch_off(self, c: Component, files: dict[str, bytes]) -> dict[str, bytes]:
        path = self.path(c)
        xml = _set_in_block(files[path].decode("utf-8"), self.container, self.rule(c),
                            "<active>true</active>", "<active>false</active>")
        return {**files, path: xml.encode("utf-8")}

    def fingerprint(self, c: Component, files: dict[str, bytes]) -> None:
        c.sha256 = c.versions[0].sha256 = self.digest(c, files)
        c.versions[0].excerpt = excerpt(_block(files[self.path(c)].decode("utf-8"), self.container, self.rule(c)))


class ValidationRuleHandler(_RuleHandler):
    type = VALIDATION_RULE
    folder, suffix, container = "objects", "object", "validationRules"

    def discover(self, org: OrgReader, scope: set[str]) -> list[Component]:
        out = []
        for r in org.tooling_query("SELECT Id, ValidationName, Active, NamespacePrefix, EntityDefinition.QualifiedApiName, "
                                   "LastModifiedDate, LastModifiedBy.Name FROM ValidationRule WHERE Active = true"):
            obj = (r.get("EntityDefinition") or {}).get("QualifiedApiName")
            if obj not in scope:
                continue
            ns = r.get("NamespacePrefix")
            name = f"{ns}__{r['ValidationName']}" if ns else r["ValidationName"]
            out.append(Component(type=self.type, full_name=f"{obj}.{name}", object=obj, namespace=ns,
                                 salesforce_id=r["Id"], last_modified=r.get("LastModifiedDate"),
                                 versions=[Version(salesforce_id=r["Id"], status="Active", is_active=True,
                                                   last_modified=r.get("LastModifiedDate"), last_modified_by=_who(r))]))
        return out



class WorkflowRuleHandler(_RuleHandler):
    type = WORKFLOW_RULE
    folder, suffix, container = "workflows", "workflow", "rules"

    def discover(self, org: OrgReader, scope: set[str]) -> list[Component]:
        out = []
        for r in org.tooling_query("SELECT Id, Name, TableEnumOrId, NamespacePrefix, LastModifiedDate, LastModifiedBy.Name "
                                   "FROM WorkflowRule"):
            if r.get("TableEnumOrId") not in scope:
                continue
            # the active flag is only in Metadata, which the Tooling API returns for one record at a time
            meta = org.tooling_query(f"SELECT Metadata FROM WorkflowRule WHERE Id = '{r['Id']}'")
            if not meta or not (meta[0].get("Metadata") or {}).get("active"):
                continue
            obj, ns = r["TableEnumOrId"], r.get("NamespacePrefix")
            out.append(Component(type=self.type, full_name=f"{obj}.{r['Name']}", object=obj, namespace=ns,
                                 salesforce_id=r["Id"], last_modified=r.get("LastModifiedDate"),
                                 versions=[Version(salesforce_id=r["Id"], status="Active", is_active=True,
                                                   last_modified=r.get("LastModifiedDate"), last_modified_by=_who(r))]))
        return out



class ApexTriggerHandler:
    type = APEX_TRIGGER

    def discover(self, org: OrgReader, scope: set[str]) -> list[Component]:
        out = []
        for r in org.query("SELECT Id, Name, TableEnumOrId, Status, NamespacePrefix, ApiVersion, LastModifiedDate, "
                           "LastModifiedBy.Name, Body FROM ApexTrigger WHERE Status = 'Active'"):
            if r.get("TableEnumOrId") not in scope:
                continue
            ns = r.get("NamespacePrefix")
            body = r.get("Body") or ""
            out.append(Component(type=self.type, full_name=f"{ns}__{r['Name']}" if ns else r["Name"],
                                 object=r["TableEnumOrId"], namespace=ns, salesforce_id=r["Id"],
                                 last_modified=r.get("LastModifiedDate"),
                                 versions=[Version(salesforce_id=r["Id"], status="Active", is_active=True,
                                                   api_version=str(r.get("ApiVersion")), last_modified=r.get("LastModifiedDate"),
                                                   last_modified_by=_who(r),
                                                   sha256=None if ns else sha256(body.encode("utf-8")))]))
        return out

    def paths(self, c: Component) -> list[str]:
        return [f"triggers/{c.full_name}.trigger", f"triggers/{c.full_name}.trigger-meta.xml"]

    def digest(self, c: Component, files: dict[str, bytes]) -> str:
        body, meta = self.paths(c)
        if body not in files or meta not in files:
            raise MissingMetadata(f"{body} or its -meta.xml not retrieved")
        return sha256(files[body] + b"\0" + files[meta])

    def switch_off(self, c: Component, files: dict[str, bytes]) -> dict[str, bytes]:
        meta = self.paths(c)[1]
        xml = files[meta].decode("utf-8")
        if "<status>Active</status>" not in xml:
            raise MissingMetadata(f"{meta}: <status>Active</status> not found")
        return {**files, meta: xml.replace("<status>Active</status>", "<status>Inactive</status>", 1).encode("utf-8")}

    def fingerprint(self, c: Component, files: dict[str, bytes]) -> None:
        c.sha256 = self.digest(c, files)
        body = self.paths(c)[0]
        c.versions[0].sha256 = sha256(files[body])
        c.versions[0].excerpt = excerpt(files[body].decode("utf-8"))


class FlowHandler:
    """Record-triggered flows and Process Builders on scope objects; scheduled and platform-event flows (any object)
    are listed too, for the report only."""
    type = FLOW

    def discover(self, org: OrgReader, scope: set[str]) -> list[Component]:
        out: list[Component] = []
        for d in org.query("SELECT ApiName, DurableId, ProcessType, TriggerType, TriggerObjectOrEventId, ActiveVersionId, "
                           "NamespacePrefix, LastModifiedDate FROM FlowDefinitionView WHERE IsActive = true"):
            kind, obj = None, d.get("TriggerObjectOrEventId")
            if d.get("ProcessType") == "Workflow":
                kind, obj = PROCESS, self._process_object(org, d["ActiveVersionId"])
            elif d.get("TriggerType") in RECORD_TRIGGERS:
                kind = RECORD
            elif d.get("TriggerType") == "Scheduled":
                kind = SCHEDULED
            elif d.get("TriggerType") == "PlatformEvent":
                kind = PLATFORM_EVENT
            if kind is None or (kind in (RECORD, PROCESS) and obj not in scope):
                continue
            ns = d.get("NamespacePrefix")
            out.append(Component(type=PROCESS_BUILDER if kind == PROCESS else FLOW,
                                 full_name=f"{ns}__{d['ApiName']}" if ns else d["ApiName"], object=obj, namespace=ns,
                                 salesforce_id=d["DurableId"], trigger_kind=kind, active_version_id=d["ActiveVersionId"],
                                 last_modified=d.get("LastModifiedDate")))
        self._add_versions(org, out)
        return out

    @staticmethod
    def _process_object(org: OrgReader, version_id: str) -> str | None:
        rows = org.tooling_query(f"SELECT Metadata FROM Flow WHERE Id = '{version_id}'")
        for pmv in ((rows[0].get("Metadata") or {}).get("processMetadataValues") or []) if rows else []:
            if pmv.get("name") == "ObjectType":
                return (pmv.get("value") or {}).get("stringValue")
        return None

    @staticmethod
    def _add_versions(org: OrgReader, comps: list[Component]) -> None:
        # Packaged flows have a DurableId that is a name, not a 300... Id; their versions are not queryable that way.
        # They are Managed (never switched off), so they keep no version rows.
        by_def = {c.salesforce_id: c for c in comps if re.fullmatch(r"300[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?", c.salesforce_id)}
        ids = list(by_def)
        for i in range(0, len(ids), 100):
            for v in org.tooling_query(
                    "SELECT Id, DefinitionId, VersionNumber, Status, ApiVersion, LastModifiedDate, LastModifiedBy.Name "
                    f"FROM Flow WHERE DefinitionId IN ({_quote(ids[i:i + 100])}) ORDER BY VersionNumber"):
                c = by_def.get(v["DefinitionId"])
                if c is None:
                    continue
                active = v["Id"] == c.active_version_id
                c.versions.append(Version(salesforce_id=v["Id"], status=v.get("Status") or "", is_active=active,
                                          number=v.get("VersionNumber"), api_version=str(v.get("ApiVersion")),
                                          last_modified=v.get("LastModifiedDate"), last_modified_by=_who(v)))
                if active:
                    c.active_version = v.get("VersionNumber")

    def paths(self, c: Component) -> list[str]:
        return [f"flows/{c.full_name}.flow"]

    def digest(self, c: Component, files: dict[str, bytes]) -> str:
        path = self.paths(c)[0]
        if path not in files:
            raise MissingMetadata(f"{path} not retrieved")
        return sha256(files[path])

    def fingerprint(self, c: Component, files: dict[str, bytes]) -> None:
        path = self.paths(c)[0]
        c.sha256 = self.digest(c, files)
        for v in c.versions:
            if v.is_active:
                v.sha256, v.excerpt = c.sha256, excerpt(files[path].decode("utf-8"))


HANDLERS = [ValidationRuleHandler(), WorkflowRuleHandler(), ApexTriggerHandler(), FlowHandler()]
FINGERPRINT = {VALIDATION_RULE: HANDLERS[0], WORKFLOW_RULE: HANDLERS[1], APEX_TRIGGER: HANDLERS[2],
               FLOW: HANDLERS[3], PROCESS_BUILDER: HANDLERS[3]}
