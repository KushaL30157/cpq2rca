/**
 * Phase 44d (D-215): records the outcome of a scope deploy that AutomationSettingsController.saveScope enqueued.
 * Salesforce calls handleResult in its own transaction when the metadata deploy finishes. A deploy error is visible to
 * Apex only here (DeployRequest is a Tooling object), so the console reads it from Automation_Scope_Change__c.
 * Without sharing: the callback may not run as the user who saved, and it only updates the change record it was given.
 */
public without sharing class AutomationScopeDeployCallback implements Metadata.DeployCallback {

    private final Id changeId;

    public AutomationScopeDeployCallback(Id changeId) {
        this.changeId = changeId;
    }

    public void handleResult(Metadata.DeployResult result, Metadata.DeployCallbackContext context) {
        Boolean ok = result != null && result.status == Metadata.DeployStatus.Succeeded;
        Automation_Scope_Change__c change = new Automation_Scope_Change__c(
            Id = changeId, Status__c = ok ? 'Succeeded' : 'Failed', Completed_At__c = System.now(),
            Error__c = ok ? null : describe(result).left(32768));
        if (result != null && String.isNotBlank(result.id)) { change.Deploy_Id__c = result.id; }
        update as system change;          // users have read only on the change record
    }

    @TestVisible
    private static String describe(Metadata.DeployResult result) {
        if (result == null) { return 'The deploy returned no result.'; }
        List<String> parts = new List<String>();
        if (result.details != null && result.details.componentFailures != null) {
            for (Metadata.DeployMessage m : result.details.componentFailures) {
                parts.add(m.fullName + ': ' + m.problem);
            }
        }
        if (String.isNotBlank(result.errorMessage)) { parts.add(result.errorMessage); }
        if (parts.isEmpty()) { parts.add('The deploy ended ' + result.status + '.'); }
        return String.join(parts, '\n');
    }
}
