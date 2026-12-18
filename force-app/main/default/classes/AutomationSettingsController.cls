/**
 * Phase 44d: the automation settings of the Migration Console (D-207..D-216).
 *
 * getScope()           the scope objects (Automation_Scope_Object__mdt, active and inactive), whether this user may
 *                      save, the window that blocks saving, and the latest scope change.
 * Saving takes two calls (D-218): a metadata deploy can't be enqueued in a transaction that also writes a normal
 * record, in either order ("DML operation on setup object is not permitted after you have updated a non-setup object",
 * seen live in 44d).
 * saveScope(rowsJson)     Migration_Admin only (D-209), refused while a window is open or waiting (D-210). Validates
 *                         the rows and records the changed ones in an Automation_Scope_Change__c, Status Queued (D-215).
 *                         Returns the change Id. Nothing is deployed yet.
 * deployChange(changeId)  the same checks again, then ONE metadata deploy of the rows stored on that change (D-208),
 *                         with no other write in the transaction. The callback sets Succeeded or Failed, the deploy Id
 *                         and the error. If the enqueue itself fails, nothing was enqueued and the change is set Failed.
 *                         Records are never deleted: removing an object sets Active__c = false.
 * getChange(changeId)     the change record; the modal polls it until the deploy callback sets Succeeded or Failed.
 * getPreview()         GET /v1/automation/preview on the migration service (D-212, D-216), returned as its JSON text.
 *
 * The engine is unchanged: the service reads Automation_Scope_Object__mdt again at every window.
 */
public with sharing class AutomationSettingsController {

    public static final String PREVIEW_ENDPOINT = 'callout:Migration_Service/v1/automation/preview';
    public static final String CMDT_TYPE = 'Automation_Scope_Object';
    /** Today's scope (Phase 41, D-174). Unticking one of these is warned about in the console (D-214). */
    public static final Set<String> DEFAULT_OBJECTS = new Set<String>{
        'AppUsageAssignment', 'Asset', 'AssetContractRelationship', 'AssetRelationship', 'Contract', 'Order',
        'OrderAction', 'OrderItem', 'OrderItemRelationship', 'Quote', 'QuoteAction', 'QuoteLineGroup', 'QuoteLineItem',
        'QuoteLineItemAttribute', 'QuoteLineRelationship'
    };
    private static final Integer PREVIEW_TIMEOUT_MS = 120000;
    private static final Integer REASON_MAX = 255;
    @TestVisible
    private static final String UNREACHABLE = 'The migration service is not reachable, so the automation preview '
        + 'cannot be shown. Start the service and try again.';
    /** A metadata deploy can't run in an Apex test: the tests set this Id instead. */
    @TestVisible
    private static Id testJobId;
    @TestVisible
    private static Metadata.DeployContainer lastContainer;

    public class ScopeRow {
        @AuraEnabled public String developerName;
        @AuraEnabled public String objectName;
        @AuraEnabled public String objectLabel;
        @AuraEnabled public Boolean active;
        @AuraEnabled public String reason;
        @AuraEnabled public Boolean isDefault;
    }

    // ---------------- read ----------------

    @AuraEnabled
    public static Map<String, Object> getScope() {
        Map<String, Schema.SObjectType> types = Schema.getGlobalDescribe();
        List<ScopeRow> rows = new List<ScopeRow>();
        for (Automation_Scope_Object__mdt r : [
                SELECT DeveloperName, Object_API_Name__c, Active__c, Reason__c
                FROM Automation_Scope_Object__mdt ORDER BY Object_API_Name__c]) {
            ScopeRow row = new ScopeRow();
            row.developerName = r.DeveloperName;
            row.objectName = r.Object_API_Name__c;
            Schema.SObjectType t = types.get(r.Object_API_Name__c == null ? '' : r.Object_API_Name__c.toLowerCase());
            row.objectLabel = t == null ? null : t.getDescribe().getLabel();
            row.active = r.Active__c;
            row.reason = r.Reason__c;
            row.isDefault = DEFAULT_OBJECTS.contains(r.Object_API_Name__c);
            rows.add(row);
        }
        Automation_Snapshot__c blocking = blockingWindow();
        return new Map<String, Object>{
            'rows' => rows,
            'canSave' => isAdmin(),
            'blockedBy' => blocking == null ? null
                : new Map<String, Object>{ 'name' => blocking.Name, 'status' => blocking.Status__c },
            'lastChange' => latestChange()
        };
    }

    @AuraEnabled
    public static Map<String, Object> getChange(Id changeId) {
        List<Automation_Scope_Change__c> rows = [
            SELECT Id, Name, Status__c, Error__c, Deploy_Id__c, Requested_At__c, Completed_At__c, Requested_By__r.Name
            FROM Automation_Scope_Change__c WHERE Id = :changeId];
        return rows.isEmpty() ? null : toMap(rows[0]);
    }

    // ---------------- save ----------------

    @AuraEnabled
    public static Id saveScope(String rowsJson) {
        checkCanSave();
        List<ScopeRow> changed = changedRows(parse(rowsJson));
        if (changed.isEmpty()) { throw error('Nothing changed: the scope is already as shown.'); }
        Automation_Scope_Change__c change = new Automation_Scope_Change__c(
            Status__c = 'Queued', Requested_By__c = UserInfo.getUserId(), Requested_At__c = System.now(),
            Requested_Rows__c = JSON.serializePretty(changed));
        insert as system change;          // an audit record: users have read only (D-215)
        return change.Id;
    }

    /** Returns the deploy Id. Writes nothing to normal records unless the enqueue fails (mixed DML, D-218). */
    @AuraEnabled
    public static String deployChange(Id changeId) {
        checkCanSave();
        List<Automation_Scope_Change__c> rows = [
            SELECT Id, Status__c, Requested_By__c, Requested_Rows__c, Completed_At__c
            FROM Automation_Scope_Change__c WHERE Id = :changeId WITH SYSTEM_MODE];
        if (rows.isEmpty()) { throw error('Scope change ' + changeId + ' was not found.'); }
        Automation_Scope_Change__c change = rows[0];
        if (change.Requested_By__c != UserInfo.getUserId()) { throw error('Only the user who saved a change can send it.'); }
        if (change.Status__c != 'Queued' || change.Completed_At__c != null) {
            throw error('This change is already ' + change.Status__c + '.');
        }
        Metadata.DeployContainer container = new Metadata.DeployContainer();
        for (ScopeRow r : (List<ScopeRow>) JSON.deserialize(change.Requested_Rows__c, List<ScopeRow>.class)) {
            container.addMetadata(record(r));
        }
        lastContainer = container;
        try {
            Id jobId = Test.isRunningTest()
                ? testJobId
                : Metadata.Operations.enqueueDeployment(container, new AutomationScopeDeployCallback(change.Id));
            if (jobId == null) { throw new CalloutException('no deploy Id was returned'); }
            return String.valueOf(jobId);
        } catch (Exception e) {            // nothing was enqueued, so a normal write is allowed here
            update as system new Automation_Scope_Change__c(Id = change.Id, Status__c = 'Failed',
                Completed_At__c = System.now(), Error__c = ('The deploy could not be started: ' + e.getMessage()).left(32768));
            throw error('The scope change could not be sent: ' + e.getMessage());
        }
    }

    private static void checkCanSave() {
        if (!isAdmin()) { throw error('Only Migration Admin users can change the automation scope.'); }
        Automation_Snapshot__c blocking = blockingWindow();
        if (blocking != null) {
            throw error('Org automation is switched off right now (' + blocking.Name + ', ' + blocking.Status__c
                + '). The scope can be changed once that window is restored.');
        }
    }

    /** Validates and normalises the rows the console sends (every row it shows, ticked or not). */
    @TestVisible
    private static List<ScopeRow> parse(String rowsJson) {
        List<ScopeRow> rows;
        try {
            rows = (List<ScopeRow>) JSON.deserialize(String.isBlank(rowsJson) ? '[]' : rowsJson, List<ScopeRow>.class);
        } catch (Exception e) {
            throw error('The scope could not be read: ' + e.getMessage());
        }
        if (rows == null) { rows = new List<ScopeRow>(); }
        Map<String, Schema.SObjectType> types = Schema.getGlobalDescribe();
        Set<String> seen = new Set<String>();
        Integer active = 0;
        for (ScopeRow r : rows) {
            String name = r.objectName == null ? '' : r.objectName.trim();
            Schema.SObjectType t = types.get(name.toLowerCase());
            if (t == null) { throw error('"' + name + '" is not an object in this org.'); }
            r.objectName = t.getDescribe().getName();          // the exact API name
            if (!seen.add(r.objectName.toLowerCase())) { throw error(r.objectName + ' is listed twice.'); }
            r.reason = r.reason == null ? '' : r.reason.trim();
            if (String.isBlank(r.reason)) { throw error('Give a reason for ' + r.objectName + '.'); }
            if (r.reason.length() > REASON_MAX) {
                throw error('The reason for ' + r.objectName + ' is longer than ' + REASON_MAX + ' characters.');
            }
            r.active = r.active == true;
            if (r.active) { active++; }
        }
        if (active == 0) {
            throw error('At least one object must stay in scope: with none, no migration batch can start.');
        }
        return rows;
    }

    /** The rows that differ from the saved records, with the DeveloperName to write (existing, or a new unique one). */
    @TestVisible
    private static List<ScopeRow> changedRows(List<ScopeRow> requested) {
        Map<String, Automation_Scope_Object__mdt> byObject = new Map<String, Automation_Scope_Object__mdt>();
        Set<String> developerNames = new Set<String>();
        for (Automation_Scope_Object__mdt r : [
                SELECT DeveloperName, Object_API_Name__c, Active__c, Reason__c FROM Automation_Scope_Object__mdt]) {
            developerNames.add(r.DeveloperName.toLowerCase());
            if (r.Object_API_Name__c != null) { byObject.put(r.Object_API_Name__c.toLowerCase(), r); }
        }
        List<ScopeRow> changed = new List<ScopeRow>();
        for (ScopeRow r : requested) {
            Automation_Scope_Object__mdt saved = byObject.get(r.objectName.toLowerCase());
            if (saved != null) {
                if (saved.Active__c == r.active && saved.Reason__c == r.reason) { continue; }
                r.developerName = saved.DeveloperName;
            } else {
                r.developerName = newDeveloperName(r.objectName, developerNames);
                developerNames.add(r.developerName.toLowerCase());
            }
            changed.add(r);
        }
        return changed;
    }

    /** A DeveloperName: letters, digits and single underscores, starting with a letter, at most 40 characters. */
    @TestVisible
    private static String newDeveloperName(String objectName, Set<String> taken) {
        String base = objectName.replaceAll('[^A-Za-z0-9_]', '_').replaceAll('_+', '_');
        if (!Pattern.matches('[A-Za-z].*', base)) { base = 'O_' + base; }
        base = base.left(36).removeEnd('_');
        String name = base;
        Integer n = 2;
        while (taken.contains(name.toLowerCase())) { name = base + '_' + n++; }
        return name;
    }

    private static Metadata.CustomMetadata record(ScopeRow r) {
        Metadata.CustomMetadata rec = new Metadata.CustomMetadata();
        rec.fullName = CMDT_TYPE + '.' + r.developerName;
        rec.label = r.objectName.left(40);
        rec.protected_x = false;
        rec.values.add(value('Object_API_Name__c', r.objectName));
        rec.values.add(value('Active__c', r.active));
        rec.values.add(value('Reason__c', r.reason));
        return rec;
    }

    private static Metadata.CustomMetadataValue value(String field, Object v) {
        Metadata.CustomMetadataValue cv = new Metadata.CustomMetadataValue();
        cv.field = field;
        cv.value = v;
        return cv;
    }

    // ---------------- preview ----------------

    @AuraEnabled
    public static String getPreview() {
        HttpRequest req = new HttpRequest();
        req.setEndpoint(PREVIEW_ENDPOINT);
        req.setMethod('GET');
        req.setHeader('Accept', 'application/json');
        req.setTimeout(PREVIEW_TIMEOUT_MS);
        HttpResponse res;
        try {
            res = new Http().send(req);
        } catch (CalloutException e) {
            throw error(UNREACHABLE);
        }
        Integer code = res.getStatusCode();
        if (code == 200) { return res.getBody(); }
        if (code == 401) {
            throw error('The migration service refused the request (HTTP 401). Check the Migration_Service credential.');
        }
        if (code == 404) {
            throw error('The migration service has no automation preview (HTTP 404). Restart it with the Phase 44 code.');
        }
        // An HTML error page from the tunnel, not the service (seen live in 44d: 503 ERR_DNS_FAIL)
        if (code >= 502 && String.isNotBlank(res.getBody()) && res.getBody().trim().startsWith('<')) {
            throw error(UNREACHABLE + ' (HTTP ' + code + ' from the tunnel: check the service is running, then run '
                + 'Set-ServiceEndpoint.)');
        }
        throw error('The automation preview failed (HTTP ' + code + '): ' + detail(res.getBody()));
    }

    // ---------------- helpers ----------------

    /** The open or waiting window (D-210): the same statuses the console panel shows. */
    private static Automation_Snapshot__c blockingWindow() {
        List<Automation_Snapshot__c> rows = [
            SELECT Name, Status__c FROM Automation_Snapshot__c
            WHERE Status__c IN :AutomationWindowController.SHOWN ORDER BY CreatedDate DESC LIMIT 1];
        return rows.isEmpty() ? null : rows[0];
    }

    private static Map<String, Object> latestChange() {
        List<Automation_Scope_Change__c> rows = [
            SELECT Id, Name, Status__c, Error__c, Deploy_Id__c, Requested_At__c, Completed_At__c, Requested_By__r.Name
            FROM Automation_Scope_Change__c ORDER BY CreatedDate DESC LIMIT 1];
        return rows.isEmpty() ? null : toMap(rows[0]);
    }

    private static Map<String, Object> toMap(Automation_Scope_Change__c c) {
        return new Map<String, Object>{
            'id' => c.Id, 'name' => c.Name, 'status' => c.Status__c, 'error' => c.Error__c,
            'deployId' => c.Deploy_Id__c, 'requestedAt' => c.Requested_At__c, 'completedAt' => c.Completed_At__c,
            'requestedBy' => c.Requested_By__r == null ? null : c.Requested_By__r.Name
        };
    }

    /** Same rule as AutomationWindowController: holders of the Migration_Admin permission set. */
    @TestVisible
    private static Boolean isAdmin() {
        return [SELECT COUNT() FROM PermissionSetAssignment
                WHERE AssigneeId = :UserInfo.getUserId() AND PermissionSet.Name = 'Migration_Admin'] > 0;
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
