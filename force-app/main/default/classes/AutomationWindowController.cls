/**
 * Phase 41g: the automation window panel of the Migration Console (above the Quotes and Contracts tabs).
 * getWindow() reads the open or waiting snapshot from Salesforce, so the panel works even when the service is down.
 * restoreNow() asks the migration service to restore it (POST /v1/automation/restore). Only users with the
 * Migration_Admin permission set may do that. A 409 (batches still hold the window) comes back as {held: true, detail}
 * so the panel can ask for confirmation and resend with force. Org and requester are taken from UserInfo here.
 */
public with sharing class AutomationWindowController {

    public static final String ENDPOINT = 'callout:Migration_Service/v1/automation/restore';
    public static final Set<String> SHOWN = new Set<String>{
        'Deactivating', 'Active Window', 'Restoring', 'Restore Failed', 'Drifted'
    };
    public static final Set<String> WAITING = new Set<String>{ 'Restore Failed', 'Drifted' };
    private static final Integer TIMEOUT_MS = 30000;
    @TestVisible
    private static final String UNREACHABLE = 'The migration service is not reachable. Restore with the runbook '
        + '(docs/phases/Phase-41-Restore-Runbook.md) or start the service and retry.';

    /** null when org automation is on (no open or waiting snapshot). */
    @AuraEnabled
    public static Map<String, Object> getWindow() {
        List<Automation_Snapshot__c> snaps = [
            SELECT Id, Name, Status__c, Deactivated_At__c, Lease_Holders__c, Lease_Expires_At__c,
                   Last_Heartbeat_At__c, Deactivated_Count__c, Error__c
            FROM Automation_Snapshot__c WHERE Status__c IN :SHOWN ORDER BY CreatedDate DESC LIMIT 1];
        if (snaps.isEmpty()) { return null; }
        Automation_Snapshot__c s = snaps[0];
        Boolean expired = s.Lease_Expires_At__c != null && s.Lease_Expires_At__c < Datetime.now();

        List<Map<String, Object>> components = new List<Map<String, Object>>();
        for (Automation_Component__c c : [
                SELECT Type__c, Full_Name__c, State__c, Error__c FROM Automation_Component__c
                WHERE Snapshot__c = :s.Id AND Action__c = 'Deactivate' ORDER BY Type__c, Full_Name__c]) {
            components.add(new Map<String, Object>{
                'type' => c.Type__c, 'name' => c.Full_Name__c, 'state' => c.State__c, 'error' => c.Error__c });
        }
        Map<String, Object> out = new Map<String, Object>{
            'id' => s.Id, 'name' => s.Name, 'status' => s.Status__c, 'since' => s.Deactivated_At__c,
            'leaseExpiresAt' => s.Lease_Expires_At__c, 'lastHeartbeatAt' => s.Last_Heartbeat_At__c,
            'leaseExpired' => expired, 'switchedOff' => s.Deactivated_Count__c, 'error' => s.Error__c,
            'needsAttention' => WAITING.contains(s.Status__c) || expired,
            'holders' => holderNames(s.Lease_Holders__c), 'components' => components,
            'canRestore' => isAdmin()
        };
        return out;
    }

    /** 'accepted', or {held: true, detail} as JSON when batches still hold the window and force is false. */
    @AuraEnabled
    public static String restoreNow(String snapshotName, Boolean force) {
        if (!isAdmin()) { throw error('Only Migration Admin users can restore org automation.'); }
        if (snapshotName == null || !Pattern.matches('AS-[0-9]{5,}', snapshotName)) {
            throw error('Not a snapshot name: ' + snapshotName);
        }
        HttpRequest req = new HttpRequest();
        req.setEndpoint(ENDPOINT);
        req.setMethod('POST');
        req.setHeader('Content-Type', 'application/json');
        req.setHeader('Accept', 'application/json');
        req.setTimeout(TIMEOUT_MS);
        req.setBody(JSON.serialize(new Map<String, Object>{
            'orgId' => UserInfo.getOrganizationId(), 'requestedBy' => UserInfo.getUserId(),
            'snapshot' => snapshotName, 'force' => force == true }));
        HttpResponse res;
        try {
            res = new Http().send(req);
        } catch (CalloutException e) {
            throw error(UNREACHABLE);
        }
        Integer code = res.getStatusCode();
        if (code == 202) { return 'accepted'; }
        if (code == 409) {
            return JSON.serialize(new Map<String, Object>{ 'held' => true, 'detail' => detail(res.getBody()) });
        }
        if (code == 401) { throw error('The migration service refused the request (HTTP 401). Check the Migration_Service credential.'); }
        throw error('The migration service returned HTTP ' + code + ': ' + detail(res.getBody()));
    }

    @TestVisible
    private static Boolean isAdmin() {
        return [SELECT COUNT() FROM PermissionSetAssignment
                WHERE AssigneeId = :UserInfo.getUserId() AND PermissionSet.Name = 'Migration_Admin'] > 0;
    }

    /** Lease_Holders__c is a JSON list of batch Ids, or "manual:<who>" for a window opened from the command line. */
    @TestVisible
    private static List<String> holderNames(String holdersJson) {
        List<String> raw = new List<String>();
        try {
            for (Object o : (List<Object>) JSON.deserializeUntyped(String.isBlank(holdersJson) ? '[]' : holdersJson)) {
                raw.add(String.valueOf(o));
            }
        } catch (Exception e) {
            return new List<String>{ holdersJson };
        }
        Set<Id> ids = new Set<Id>();
        for (String h : raw) {
            if (Pattern.matches('[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?', h)) { ids.add((Id) h); }
        }
        Map<String, Migration_Batch__c> byId = new Map<String, Migration_Batch__c>();
        for (Migration_Batch__c b : [SELECT Id, Name, Type__c, Status__c FROM Migration_Batch__c WHERE Id IN :ids]) {
            byId.put(String.valueOf(b.Id), b);
            byId.put(String.valueOf(b.Id).left(15), b);
        }
        List<String> out = new List<String>();
        for (String h : raw) {
            Migration_Batch__c b = byId.get(h);
            out.add(b != null ? b.Name + ' (' + b.Type__c + ', ' + b.Status__c + ')' : h);
        }
        return out;
    }

    private static String detail(String responseBody) {
        try {
            Object parsed = JSON.deserializeUntyped(String.valueOf(responseBody));
            if (parsed instanceof Map<String, Object> && ((Map<String, Object>) parsed).get('detail') instanceof String) {
                return (String) ((Map<String, Object>) parsed).get('detail');
            }
        } catch (Exception e) {
            // not JSON
        }
        return String.valueOf(responseBody).left(500);
    }

    private static AuraHandledException error(String message) {
        AuraHandledException e = new AuraHandledException(message);
        e.setMessage(message);
        return e;
    }
}
