// Phase 44d live check: save the scope through AutomationSettingsController, as the console would.
// Placeholder __ACTIVE__ (true/false) is the value set on AssetContractRelationship; every other row is sent unchanged.
List<AutomationSettingsController.ScopeRow> rows =
    (List<AutomationSettingsController.ScopeRow>) AutomationSettingsController.getScope().get('rows');
for (AutomationSettingsController.ScopeRow r : rows) {
    if (r.objectName == 'AssetContractRelationship') { r.active = __ACTIVE__; }
}
Id changeId = AutomationSettingsController.saveScope(JSON.serialize(rows));
System.debug(LoggingLevel.ERROR, 'LIVE_CHANGE_ID=' + changeId);
