"""Discovery (Phase 41 section 5): every active automation on the scope objects, tagged with what a window does to it.

Scope objects come from Automation_Scope_Object__mdt and exclusions from Automation_Exclusion__mdt (D-174).
  Managed     a packaged automation (namespace): never touched, reported only
  ReportOnly  a scheduled or platform-event flow: does not run on the migration's writes; reported only
  Excluded    on the exclusion list: stays on
  Deactivate  everything else in scope
"""
from dataclasses import dataclass, field

from app.automation.handlers import HANDLERS, OrgReader
from app.automation.models import (DEACTIVATE, EXCLUDED, MANAGED, PLATFORM_EVENT, PROCESS_BUILDER, FLOW, REPORT_ONLY,
                                   SCHEDULED, Component)


@dataclass
class Discovery:
    scope: list[str]
    exclusions: dict[tuple[str, str], str]
    components: list[Component]
    unmatched_exclusions: list[str] = field(default_factory=list)

    def by_action(self, action: str) -> list[Component]:
        return [c for c in self.components if c.action == action]

    def report(self) -> dict:
        counts = {a: len(self.by_action(a)) for a in (DEACTIVATE, EXCLUDED, MANAGED, REPORT_ONLY)}
        return {
            "scope_objects": self.scope,
            "counts": counts,
            "unmatched_exclusions": self.unmatched_exclusions,
            "components": [{"action": c.action, "type": c.type, "full_name": c.full_name, "object": c.object,
                            "namespace": c.namespace, "trigger_kind": c.trigger_kind, "active_version": c.active_version,
                            "versions": len(c.versions), "reason": c.exclusion_reason} for c in self.components],
        }


def load_config(org: OrgReader) -> tuple[set[str], dict[tuple[str, str], str]]:
    scope = {r["Object_API_Name__c"] for r in org.query(
        "SELECT Object_API_Name__c FROM Automation_Scope_Object__mdt WHERE Active__c = true")}
    exclusions = {(r["Type__c"], r["Full_Name__c"]): r["Reason__c"] for r in org.query(
        "SELECT Type__c, Full_Name__c, Reason__c FROM Automation_Exclusion__mdt WHERE Active__c = true")}
    return scope, exclusions


def _excluded(c: Component, exclusions: dict[tuple[str, str], str]) -> tuple[str, str] | None:
    keys = [(c.type, c.full_name)]
    if c.type == PROCESS_BUILDER:      # a Process Builder is a flow; either type on the list matches
        keys.append((FLOW, c.full_name))
    return next((k for k in keys if k in exclusions), None)


def classify(components: list[Component], exclusions: dict[tuple[str, str], str]) -> list[str]:
    """Sets each component's action; returns the exclusions that matched nothing (shown in the report)."""
    used = set()
    for c in components:
        key = _excluded(c, exclusions)
        if c.namespace:
            c.action = MANAGED
        elif c.trigger_kind in (SCHEDULED, PLATFORM_EVENT):
            c.action = REPORT_ONLY
        elif key:
            c.action, c.exclusion_reason = EXCLUDED, exclusions[key]
        else:
            c.action = DEACTIVATE
        if key:
            used.add(key)
            if c.action != EXCLUDED:
                c.exclusion_reason = exclusions[key]
    return sorted(f"{t}:{n}" for t, n in exclusions if (t, n) not in used)


ORDER = {DEACTIVATE: 0, EXCLUDED: 1, MANAGED: 2, REPORT_ONLY: 3}


def discover(org: OrgReader) -> Discovery:
    scope, exclusions = load_config(org)
    if not scope:
        raise RuntimeError("Automation_Scope_Object__mdt has no active object: nothing would be in scope")
    comps = [c for h in HANDLERS for c in h.discover(org, scope)]
    unmatched = classify(comps, exclusions)
    comps.sort(key=lambda c: (ORDER[c.action], c.type, c.full_name))
    return Discovery(sorted(scope), exclusions, comps, unmatched)
