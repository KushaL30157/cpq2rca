@IsTest
private class AutomationWindowControllerTest {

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
        User u = new User(Alias = 'aw' + key.left(5), Email = 'aw' + key + '@example.com', EmailEncodingKey = 'UTF-8',
            LastName = 'Window', LanguageLocaleKey = 'en_US', LocaleSidKey = 'en_US', ProfileId = p.Id,
            TimeZoneSidKey = 'Europe/London', Username = 'aw' + key + '@automation-window.test');
        insert u;
        if (migrationAdmin) {
            insert new PermissionSetAssignment(AssigneeId = u.Id,
                PermissionSetId = [SELECT Id FROM PermissionSet WHERE Name = 'Migration_Admin'].Id);
        }
        return u;
    }

    @IsTest
    static void nothingShownWhenAutomationIsOn() {
        insert new Automation_Snapshot__c(Status__c = 'Restored');
        Assert.isNull(AutomationWindowController.getWindow());
    }

    @IsTest
    static void showsTheOpenWindowWithItsHoldersAndComponents() {
        User admin = newUser('System Administrator', true);
        System.runAs(admin) {
            Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'In Progress',
                Requested_By__c = UserInfo.getUserId());
            insert b;
            Automation_Snapshot__c s = new Automation_Snapshot__c(Status__c = 'Active Window',
                Lease_Holders__c = JSON.serialize(new List<String>{ b.Id, 'manual:ops' }),
                Lease_Expires_At__c = System.now().addMinutes(-5), Deactivated_At__c = System.now().addMinutes(-40));
            insert s;
            insert new Automation_Component__c(Snapshot__c = s.Id, Type__c = 'ApexTrigger', Full_Name__c = 'T1',
                Action__c = 'Deactivate', State__c = 'Deactivated', Unique_Key__c = s.Id + '|ApexTrigger|T1');
            insert new Automation_Component__c(Snapshot__c = s.Id, Type__c = 'Flow', Full_Name__c = 'F1',
                Action__c = 'Managed', State__c = 'Captured', Unique_Key__c = s.Id + '|Flow|F1');

            Map<String, Object> w = AutomationWindowController.getWindow();
            Assert.areEqual('Active Window', w.get('status'));
            Assert.isTrue((Boolean) w.get('leaseExpired'));
            Assert.isTrue((Boolean) w.get('needsAttention'), 'an expired lease needs attention');
            Assert.isTrue((Boolean) w.get('canRestore'));
            List<String> holders = (List<String>) w.get('holders');
            String batchName = [SELECT Name FROM Migration_Batch__c WHERE Id = :b.Id].Name;
            Assert.areEqual(batchName + ' (Migration, In Progress)', holders[0]);
            Assert.areEqual('manual:ops', holders[1]);
            Assert.areEqual(1, ((List<Map<String, Object>>) w.get('components')).size(), 'only components to switch off');
        }
    }

    @IsTest
    static void restoreNowSendsOrgUserAndForce() {
        User admin = newUser('System Administrator', true);
        System.runAs(admin) {
            Mock m = new Mock(202, '{"accepted": "AS-00007"}');
            Test.setMock(HttpCalloutMock.class, m);
            Test.startTest();
            Assert.areEqual('accepted', AutomationWindowController.restoreNow('AS-00007', true));
            Test.stopTest();
            Map<String, Object> sent = (Map<String, Object>) JSON.deserializeUntyped(m.seen.getBody());
            Assert.areEqual(AutomationWindowController.ENDPOINT, m.seen.getEndpoint());
            Assert.areEqual(UserInfo.getUserId(), sent.get('requestedBy'));
            Assert.areEqual(UserInfo.getOrganizationId(), sent.get('orgId'));
            Assert.areEqual(true, sent.get('force'));
        }
    }

    @IsTest
    static void aHeldWindowAsksForConfirmation() {
        User admin = newUser('System Administrator', true);
        System.runAs(admin) {
            Test.setMock(HttpCalloutMock.class, new Mock(409, '{"detail": "held by running batches"}'));
            Test.startTest();
            Map<String, Object> r = (Map<String, Object>) JSON.deserializeUntyped(
                AutomationWindowController.restoreNow('AS-00007', false));
            Test.stopTest();
            Assert.areEqual(true, r.get('held'));
            Assert.areEqual('held by running batches', r.get('detail'));
        }
    }

    @IsTest
    static void errorsAreReadable() {
        User admin = newUser('System Administrator', true);
        System.runAs(admin) {
            Test.setMock(HttpCalloutMock.class, new Mock(0, ''));
            Test.startTest();
            assertThrows('AS-00007', AutomationWindowController.UNREACHABLE);
            assertThrows('drop table', 'Not a snapshot name');
            Test.setMock(HttpCalloutMock.class, new Mock(500, '{"detail": "boom"}'));
            assertThrows('AS-00007', 'HTTP 500: boom');
            Test.setMock(HttpCalloutMock.class, new Mock(401, ''));
            assertThrows('AS-00007', 'HTTP 401');
            Test.stopTest();
        }
    }

    @IsTest
    static void onlyMigrationAdminsCanRestore() {
        User plain = newUser('Standard User', false);
        System.runAs(plain) {
            Test.startTest();
            assertThrows('AS-00007', 'Only Migration Admin');
            Test.stopTest();
        }
    }

    @IsTest
    static void holdersThatAreNotJsonAreShownAsIs() {
        Assert.areEqual(new List<String>{ 'not json' }, AutomationWindowController.holderNames('not json'));
        Assert.areEqual(new List<String>(), AutomationWindowController.holderNames(null));
    }

    static void assertThrows(String name, String expected) {
        try {
            AutomationWindowController.restoreNow(name, false);
            Assert.fail('expected an error containing: ' + expected);
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains(expected), e.getMessage());
        }
    }
}
