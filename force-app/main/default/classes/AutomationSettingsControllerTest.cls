@IsTest
private class AutomationSettingsControllerTest {

    // a real 44b DeployRequest Id; a metadata deploy can't run in a test
    static final Id JOB = Id.valueOf('0AfdN00000KxeifSAB');

    private class Mock implements HttpCalloutMock {
        Integer code; String body; HttpRequest seen;
        Mock(Integer code, String body) { this.code = code; this.body = body; }
        public HttpResponse respond(HttpRequest req) {
            seen = req;
            if (code == 0) { throw new CalloutException('down'); }
            HttpResponse r = new HttpResponse();
            r.setStatusCode(code);
            r.setBody(body);
            return r;
        }
    }

    static User newUser(String profileName, Boolean migrationAdmin) {
        Profile p = [SELECT Id FROM Profile WHERE Name = :profileName LIMIT 1];
        String key = String.valueOf(Crypto.getRandomInteger()).replace('-', '');
        User u = new User(Alias = 'as' + key.left(5), Email = 'as' + key + '@example.com', EmailEncodingKey = 'UTF-8',
            LastName = 'Scope', LanguageLocaleKey = 'en_US', LocaleSidKey = 'en_US', ProfileId = p.Id,
            TimeZoneSidKey = 'Europe/London', Username = 'as' + key + '@automation-scope.test');
        insert u;
        if (migrationAdmin) {
            insert new PermissionSetAssignment(AssigneeId = u.Id,
                PermissionSetId = [SELECT Id FROM PermissionSet WHERE Name = 'Migration_Admin'].Id);
        } else {
            // A console user reads the scope through Migration_Console_User's customMetadataTypeAccesses (cpq2rca
            // restricts custom metadata access). That set needs a Revenue Cloud licence a test user can't get, so the
            // test grants only that read, in a test-only permission set.
            PermissionSet ps = new PermissionSet(Name = 'Scope_Read_' + key.left(8), Label = 'Scope read ' + key.left(8));
            insert ps;
            Id mdt = [SELECT DurableId FROM EntityDefinition
                      WHERE QualifiedApiName = 'Automation_Scope_Object__mdt'].DurableId;
            insert new SetupEntityAccess(ParentId = ps.Id, SetupEntityId = mdt);
            insert new List<ObjectPermissions>{   // as Migration_Console_User: read on the window and change records
                new ObjectPermissions(ParentId = ps.Id, SobjectType = 'Automation_Snapshot__c', PermissionsRead = true),
                new ObjectPermissions(ParentId = ps.Id, SobjectType = 'Automation_Scope_Change__c', PermissionsRead = true)
            };
            List<FieldPermissions> fls = new List<FieldPermissions>{
                new FieldPermissions(ParentId = ps.Id, SobjectType = 'Automation_Snapshot__c',
                    Field = 'Automation_Snapshot__c.Status__c', PermissionsRead = true)
            };
            for (String f : new List<String>{ 'Status__c', 'Error__c', 'Deploy_Id__c', 'Requested_At__c',
                                              'Completed_At__c', 'Requested_By__c' }) {
                fls.add(new FieldPermissions(ParentId = ps.Id, SobjectType = 'Automation_Scope_Change__c',
                    Field = 'Automation_Scope_Change__c.' + f, PermissionsRead = true));
            }
            insert fls;
            insert new PermissionSetAssignment(AssigneeId = u.Id, PermissionSetId = ps.Id);
        }
        return u;
    }

    /** The rows as the console sends them: every saved row, as getScope returns it. */
    static List<AutomationSettingsController.ScopeRow> savedRows() {
        return (List<AutomationSettingsController.ScopeRow>) AutomationSettingsController.getScope().get('rows');
    }

    static AutomationSettingsController.ScopeRow row(List<AutomationSettingsController.ScopeRow> rows, String obj) {
        for (AutomationSettingsController.ScopeRow r : rows) {
            if (r.objectName == obj) { return r; }
        }
        return null;
    }

    static String messageOf(Exception e) {
        return e.getMessage();
    }

    static String saveError(List<AutomationSettingsController.ScopeRow> rows) {
        try {
            AutomationSettingsController.saveScope(JSON.serialize(rows));
        } catch (AuraHandledException e) {
            return messageOf(e);
        }
        return null;
    }

    // ---------------- getScope ----------------

    @IsTest
    static void getScopeListsTheSavedObjectsForAnAdmin() {
        System.runAs(newUser('System Administrator', true)) {
            Map<String, Object> scope = AutomationSettingsController.getScope();
            List<AutomationSettingsController.ScopeRow> rows = savedRows();
            Assert.isTrue(rows.size() >= 1, 'the custom metadata records are visible in tests');
            AutomationSettingsController.ScopeRow quote = row(rows, 'Quote');
            Assert.isNotNull(quote, 'Quote is in scope');
            Assert.isTrue(quote.isDefault);
            Assert.isNotNull(quote.objectLabel);
            Assert.isTrue((Boolean) scope.get('canSave'));
            Assert.isNull(scope.get('blockedBy'));
        }
    }

    @IsTest
    static void aPlainUserSeesTheScopeButCannotSave() {
        System.runAs(newUser('Standard User', false)) {
            Assert.isFalse((Boolean) AutomationSettingsController.getScope().get('canSave'));
            String err;
            try {
                AutomationSettingsController.saveScope('[]');
            } catch (AuraHandledException e) {
                err = e.getMessage();
            }
            Assert.isTrue(err.contains('Only Migration Admin'), err);
        }
    }

    @IsTest
    static void anOpenWindowBlocksSaving() {
        insert new Automation_Snapshot__c(Status__c = 'Active Window');
        String name = [SELECT Name FROM Automation_Snapshot__c LIMIT 1].Name;
        System.runAs(newUser('System Administrator', true)) {
            Map<String, Object> blocked = (Map<String, Object>) AutomationSettingsController.getScope().get('blockedBy');
            Assert.areEqual(name, blocked.get('name'));
            String err = saveError(savedRows());
            Assert.isTrue(err.contains(name) && err.contains('switched off'), err);
        }
    }

    // ---------------- saveScope ----------------

    @IsTest
    static void savingRecordsTheChangeAndDeployChangeSendsOnlyThatRecord() {
        AutomationSettingsController.testJobId = JOB;
        System.runAs(newUser('System Administrator', true)) {
            List<AutomationSettingsController.ScopeRow> rows = savedRows();
            AutomationSettingsController.ScopeRow target = row(rows, 'AssetContractRelationship');
            Assert.isNotNull(target, 'AssetContractRelationship is in scope');
            target.active = !target.active;

            Id changeId = AutomationSettingsController.saveScope(JSON.serialize(rows));
            Assert.isNull(AutomationSettingsController.lastContainer, 'saveScope records only; nothing is deployed');

            Automation_Scope_Change__c c = [SELECT Status__c, Deploy_Id__c, Requested_By__c, Requested_Rows__c,
                                            Requested_At__c FROM Automation_Scope_Change__c WHERE Id = :changeId];
            Assert.areEqual('Queued', c.Status__c);
            Assert.isNull(c.Deploy_Id__c, 'the callback fills it in');
            Assert.areEqual(UserInfo.getUserId(), c.Requested_By__c);
            Assert.isNotNull(c.Requested_At__c);
            Assert.isTrue(c.Requested_Rows__c.contains('AssetContractRelationship'));

            Assert.areEqual(String.valueOf(JOB), AutomationSettingsController.deployChange(changeId));
            List<Metadata.Metadata> sent = AutomationSettingsController.lastContainer.getMetadata();
            Assert.areEqual(1, sent.size(), 'unchanged rows are not deployed');
            Metadata.CustomMetadata rec = (Metadata.CustomMetadata) sent[0];
            Assert.areEqual('Automation_Scope_Object.' + target.developerName, rec.fullName);
            Map<String, Object> values = new Map<String, Object>();
            for (Metadata.CustomMetadataValue v : rec.values) { values.put(v.field, v.value); }
            Assert.areEqual(target.active, values.get('Active__c'));
            Assert.areEqual('AssetContractRelationship', values.get('Object_API_Name__c'));

            Map<String, Object> change = AutomationSettingsController.getChange(changeId);
            Assert.areEqual('Queued', change.get('status'));
            Assert.areEqual(changeId, ((Map<String, Object>) AutomationSettingsController.getScope()
                .get('lastChange')).get('id'));
        }
    }

    @IsTest
    static void addingAnObjectCreatesANewRecordWithTheExactApiName() {
        AutomationSettingsController.testJobId = JOB;
        System.runAs(newUser('System Administrator', true)) {
            List<AutomationSettingsController.ScopeRow> rows = savedRows();
            AutomationSettingsController.ScopeRow added = new AutomationSettingsController.ScopeRow();
            added.objectName = ' account ';                  // trimmed, and the exact API name is used
            added.active = true;
            added.reason = 'Test: accounts';
            rows.add(added);
            AutomationSettingsController.deployChange(AutomationSettingsController.saveScope(JSON.serialize(rows)));
            Metadata.CustomMetadata rec = (Metadata.CustomMetadata) AutomationSettingsController.lastContainer
                .getMetadata()[0];
            Assert.areEqual('Automation_Scope_Object.Account', rec.fullName);
            Assert.areEqual('Account', rec.label);
        }
    }

    @IsTest
    static void aFailedEnqueueMarksTheChangeFailed() {
        AutomationSettingsController.testJobId = null;              // as if enqueueDeployment returned nothing
        System.runAs(newUser('System Administrator', true)) {
            List<AutomationSettingsController.ScopeRow> rows = savedRows();
            row(rows, 'Quote').reason = 'Quote migration (changed)';
            Id changeId = AutomationSettingsController.saveScope(JSON.serialize(rows));
            String err;
            try {
                AutomationSettingsController.deployChange(changeId);
            } catch (AuraHandledException e) {
                err = e.getMessage();
            }
            Assert.isTrue(err.contains('could not be sent'), err);
            Automation_Scope_Change__c c = [SELECT Status__c, Error__c, Completed_At__c
                                            FROM Automation_Scope_Change__c WHERE Id = :changeId];
            Assert.areEqual('Failed', c.Status__c);
            Assert.isTrue(c.Error__c.contains('could not be started'), c.Error__c);
            Assert.isNotNull(c.Completed_At__c);
        }
    }

    @IsTest
    static void deployChangeChecksTheChange() {
        AutomationSettingsController.testJobId = JOB;
        User admin = newUser('System Administrator', true);
        User other = newUser('System Administrator', true);
        Id changeId;
        System.runAs(admin) {
            List<AutomationSettingsController.ScopeRow> rows = savedRows();
            row(rows, 'Quote').reason = 'Quote migration (changed)';
            changeId = AutomationSettingsController.saveScope(JSON.serialize(rows));
        }
        System.runAs(other) {
            String err;
            try { AutomationSettingsController.deployChange(changeId); } catch (AuraHandledException e) { err = e.getMessage(); }
            Assert.isTrue(err.contains('Only the user who saved'), err);
        }
        System.runAs(admin) {
            update new Automation_Scope_Change__c(Id = changeId, Status__c = 'Succeeded');
            String err;
            try { AutomationSettingsController.deployChange(changeId); } catch (AuraHandledException e) { err = e.getMessage(); }
            Assert.isTrue(err.contains('already Succeeded'), err);
            Id gone = changeId;
            delete new Automation_Scope_Change__c(Id = changeId);
            err = null;
            try { AutomationSettingsController.deployChange(gone); } catch (AuraHandledException e) { err = e.getMessage(); }
            Assert.isTrue(err.contains('not found'), err);
        }
    }

    @IsTest
    static void invalidRowsAreRefusedBeforeAnythingIsSaved() {
        System.runAs(newUser('System Administrator', true)) {
            List<AutomationSettingsController.ScopeRow> rows = savedRows();

            AutomationSettingsController.ScopeRow bad = new AutomationSettingsController.ScopeRow();
            bad.objectName = 'No_Such_Object__c';
            bad.active = true;
            bad.reason = 'x';
            Assert.isTrue(saveError(new List<AutomationSettingsController.ScopeRow>{ bad }).contains('not an object'));

            AutomationSettingsController.ScopeRow dup = new AutomationSettingsController.ScopeRow();
            dup.objectName = 'QUOTE';
            dup.active = true;
            dup.reason = 'twice';
            List<AutomationSettingsController.ScopeRow> withDup = savedRows();
            withDup.add(dup);
            Assert.isTrue(saveError(withDup).contains('listed twice'));

            List<AutomationSettingsController.ScopeRow> noReason = savedRows();
            row(noReason, 'Quote').reason = '  ';
            Assert.isTrue(saveError(noReason).contains('Give a reason for Quote'));

            List<AutomationSettingsController.ScopeRow> longReason = savedRows();
            row(longReason, 'Quote').reason = 'x'.repeat(256);
            Assert.isTrue(saveError(longReason).contains('longer than 255'));

            List<AutomationSettingsController.ScopeRow> none = savedRows();
            for (AutomationSettingsController.ScopeRow r : none) { r.active = false; }
            Assert.isTrue(saveError(none).contains('At least one object'));

            Assert.isTrue(saveError(rows).contains('Nothing changed'));
            Assert.isTrue(saveError(null) != null);
            Assert.areEqual(0, [SELECT COUNT() FROM Automation_Scope_Change__c], 'nothing recorded');
        }
    }

    @IsTest
    static void developerNamesAreValidAndUnique() {
        Set<String> taken = new Set<String>{ 'account' };
        Assert.areEqual('Account_2', AutomationSettingsController.newDeveloperName('Account', taken));
        Assert.areEqual('My_Thing_c', AutomationSettingsController.newDeveloperName('My__Thing__c', new Set<String>()));
        Assert.areEqual('O_1x', AutomationSettingsController.newDeveloperName('1x', new Set<String>()));
        String longName = AutomationSettingsController.newDeveloperName('A'.repeat(60), new Set<String>());
        Assert.isTrue(longName.length() <= 40);
    }

    // ---------------- callback ----------------

    static Id queuedChange() {
        Automation_Scope_Change__c c = new Automation_Scope_Change__c(Status__c = 'Queued', Deploy_Id__c = JOB);
        insert c;
        return c.Id;
    }

    @IsTest
    static void theCallbackRecordsSuccess() {
        Id changeId = queuedChange();
        Metadata.DeployResult result = new Metadata.DeployResult();
        result.status = Metadata.DeployStatus.Succeeded;
        result.id = JOB;
        new AutomationScopeDeployCallback(changeId).handleResult(result, new Metadata.DeployCallbackContext());
        Automation_Scope_Change__c c = [SELECT Status__c, Error__c, Completed_At__c FROM Automation_Scope_Change__c];
        Assert.areEqual('Succeeded', c.Status__c);
        Assert.isNull(c.Error__c);
        Assert.isNotNull(c.Completed_At__c);
    }

    @IsTest
    static void theCallbackRecordsTheDeployError() {
        Id changeId = queuedChange();
        Metadata.DeployMessage m = new Metadata.DeployMessage();
        m.fullName = 'Automation_Scope_Object.AssetContractRelationship';
        m.problem = 'Automation_Scope_Object__mdt: could not find fields: Activ__c';
        Metadata.DeployDetails details = new Metadata.DeployDetails();
        details.componentFailures = new List<Metadata.DeployMessage>{ m };
        Metadata.DeployResult result = new Metadata.DeployResult();
        result.status = Metadata.DeployStatus.Failed;
        result.details = details;
        result.errorMessage = 'Deploy failed';
        new AutomationScopeDeployCallback(changeId).handleResult(result, new Metadata.DeployCallbackContext());
        Automation_Scope_Change__c c = [SELECT Status__c, Error__c FROM Automation_Scope_Change__c];
        Assert.areEqual('Failed', c.Status__c);
        Assert.isTrue(c.Error__c.contains('could not find fields: Activ__c'), c.Error__c);
        Assert.isTrue(c.Error__c.contains('Deploy failed'), c.Error__c);

        Assert.areEqual('The deploy returned no result.', AutomationScopeDeployCallback.describe(null));
        Metadata.DeployResult bare = new Metadata.DeployResult();
        bare.status = Metadata.DeployStatus.Canceled;
        Assert.isTrue(AutomationScopeDeployCallback.describe(bare).contains('Canceled'));
    }

    // ---------------- getPreview ----------------

    static String previewError(Integer code, String body) {
        Test.setMock(HttpCalloutMock.class, new Mock(code, body));
        try {
            AutomationSettingsController.getPreview();
        } catch (AuraHandledException e) {
            return e.getMessage();
        }
        return null;
    }

    @IsTest
    static void getPreviewReturnsTheServiceJson() {
        Mock m = new Mock(200, '{"enabled": true, "batchWill": "open"}');
        Test.setMock(HttpCalloutMock.class, m);
        Test.startTest();
        String body = AutomationSettingsController.getPreview();
        Test.stopTest();
        Assert.areEqual('{"enabled": true, "batchWill": "open"}', body);
        Assert.areEqual(AutomationSettingsController.PREVIEW_ENDPOINT, m.seen.getEndpoint());
        Assert.areEqual('GET', m.seen.getMethod());
    }

    @IsTest
    static void getPreviewExplainsEachFailure() {
        Test.startTest();
        Assert.areEqual(AutomationSettingsController.UNREACHABLE, previewError(0, null));
        Assert.isTrue(previewError(401, '').contains('HTTP 401'));
        Assert.isTrue(previewError(404, '').contains('Restart it'));
        Assert.isTrue(previewError(502, '{"detail": "Could not read the org"}').contains('Could not read the org'));
        Assert.isTrue(previewError(500, 'plain text').contains('plain text'));
        String tunnel = previewError(503, '<html><head><title>ERR_DNS_FAIL</title></head></html>');
        Assert.isTrue(tunnel.startsWith(AutomationSettingsController.UNREACHABLE) && tunnel.contains('HTTP 503'), tunnel);
        Test.stopTest();
    }
}
