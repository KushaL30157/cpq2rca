/** Phase 17: Reprice Selected (MigrationConsoleController.startReprice + MigrationRepriceQueueable) and the new filters. */
@IsTest
private class MigrationRepriceTest {

    @TestSetup
    static void setup() {
        Account acc = new Account(Name = 'REPTEST Account');
        insert acc;
        SBQQ.TriggerControl.disable();
        try {
            insert new List<SBQQ__Quote__c>{
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id)
            };
        } finally {
            SBQQ.TriggerControl.enable();
        }
        // the first two quotes are migrated (Succeeded job + RCA quote) in migration batch "MIG"
        List<SBQQ__Quote__c> cpq = [SELECT Id FROM SBQQ__Quote__c ORDER BY Id];
        Migration_Batch__c mig = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'Completed', Service_Request_Id__c = 'MIG');
        insert mig;
        List<Quote> rca = new List<Quote>();
        for (Integer i = 0; i < 2; i++) {
            rca.add(new Quote(Name = 'REPTEST RCA ' + i, Pricebook2Id = Test.getStandardPricebookId(),
                Legacy_Quote__c = String.valueOf(cpq[i].Id), IsMigrated__c = true));
        }
        insert rca;
        insert new List<Migration_Job__c>{
            new Migration_Job__c(Migration_Batch__c = mig.Id, CPQ_Quote__c = cpq[0].Id, Idempotency_Key__c = String.valueOf(cpq[0].Id),
                Status__c = 'Succeeded', RCA_Quote__c = rca[0].Id, Reprice_Status__c = 'Succeeded'),
            new Migration_Job__c(Migration_Batch__c = mig.Id, CPQ_Quote__c = cpq[1].Id, Idempotency_Key__c = String.valueOf(cpq[1].Id),
                Status__c = 'Succeeded', RCA_Quote__c = rca[1].Id, Reprice_Status__c = 'Failed', Reprice_Error__c = 'old error')
        };
    }

    static List<Id> cpqIds() {
        return new List<Id>(new Map<Id, SBQQ__Quote__c>([SELECT Id FROM SBQQ__Quote__c ORDER BY Id]).keySet());
    }

    static List<Id> migratedIds() {
        List<Id> ids = new List<Id>();
        for (Migration_Job__c j : [SELECT CPQ_Quote__c FROM Migration_Job__c WHERE Status__c = 'Succeeded']) { ids.add(j.CPQ_Quote__c); }
        return ids;
    }

    static void mock(Integer status, String body) {
        Test.setMock(HttpCalloutMock.class, new MigrationDispatchQueueableTest.MockService(status, body));
    }

    @IsTest
    static void repricesAllSelectedAsARepriceBatch() {
        mock(202, '{"requestId":"rep-1","accepted":"batch"}');
        Test.startTest();
        Id batchId = MigrationConsoleController.startReprice(migratedIds());   // one priced (Succeeded) + one Failed: both accepted
        Test.stopTest();

        Migration_Batch__c b = [SELECT Type__c, Status__c, Reprice_Status__c, Service_Request_Id__c, Submitted_At__c, Total_Jobs__c
                                FROM Migration_Batch__c WHERE Id = :batchId];
        Assert.areEqual('Reprice', b.Type__c);
        Assert.areEqual('Completed', b.Status__c, 'no migration work in a Reprice batch');
        Assert.areEqual('Not Started', b.Reprice_Status__c, 'the service sets In Progress / Completed');
        Assert.areEqual('rep-1', b.Service_Request_Id__c);
        Assert.isNotNull(b.Submitted_At__c);
        Assert.areEqual(2, b.Total_Jobs__c, 'jobs moved into the Reprice batch');
        for (Migration_Job__c j : [SELECT Status__c, Reprice_Status__c, Reprice_Error__c FROM Migration_Job__c WHERE Migration_Batch__c = :batchId]) {
            Assert.areEqual('Succeeded', j.Status__c, 'migration status untouched');
            Assert.areEqual('Queued', j.Reprice_Status__c);
            Assert.isNull(j.Reprice_Error__c);
        }
        Assert.areEqual(0, [SELECT COUNT() FROM Migration_Job__c WHERE Migration_Batch__r.Service_Request_Id__c = 'MIG']);
    }

    @IsTest
    static void oneUnmigratedQuoteRejectsTheWholeSelection() {
        try {
            MigrationConsoleController.startReprice(cpqIds());   // 2 migrated + 1 never migrated
            Assert.fail('must be rejected');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('1 of 3 selected quotes cannot be repriced'), e.getMessage());
            Assert.isTrue(e.getMessage().contains('not migrated'), e.getMessage());
        }
        Assert.areEqual(0, [SELECT COUNT() FROM Migration_Batch__c WHERE Type__c = 'Reprice'], 'nothing created');
        Assert.areEqual(0, [SELECT COUNT() FROM Migration_Job__c WHERE Reprice_Status__c = 'Queued'], 'nothing queued');
    }

    @IsTest
    static void runningMigrationOrRepriceIsRejected() {
        List<Id> selection = migratedIds();   // captured before the job states change below
        Migration_Job__c j = [SELECT Id FROM Migration_Job__c WHERE Reprice_Status__c = 'Failed'];
        update new Migration_Job__c(Id = j.Id, Reprice_Status__c = 'In Progress');
        try {
            MigrationConsoleController.startReprice(selection);
            Assert.fail('a running reprice must block');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('reprice in progress'), e.getMessage());
        }
        update new Migration_Job__c(Id = j.Id, Reprice_Status__c = 'Failed', Status__c = 'Loading');
        try {
            MigrationConsoleController.startReprice(selection);
            Assert.fail('a running migration must block');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('migration in progress'), e.getMessage());
        }
    }

    @IsTest
    static void stuckRepriceDoesNotBlock() {
        Migration_Job__c j = [SELECT Id FROM Migration_Job__c WHERE Reprice_Status__c = 'Failed'];
        update new Migration_Job__c(Id = j.Id, Reprice_Status__c = 'Queued');
        MigrationConsoleController.repriceStuckMinutes = -5;   // treat it as older than the stuck limit
        mock(202, '{"requestId":"rep-2"}');
        Test.startTest();
        Id batchId = MigrationConsoleController.startReprice(migratedIds());
        Test.stopTest();
        Assert.areEqual(2, [SELECT COUNT() FROM Migration_Job__c WHERE Migration_Batch__c = :batchId]);
    }

    @IsTest
    static void dispatchFailureFailsTheReprice() {
        mock(500, 'boom');
        Test.startTest();
        Id batchId = MigrationConsoleController.startReprice(migratedIds());
        Test.stopTest();
        Migration_Batch__c b = [SELECT Status__c, Reprice_Status__c, Reprice_Completed_At__c, Dispatch_Response__c FROM Migration_Batch__c WHERE Id = :batchId];
        Assert.areEqual('Completed With Errors', b.Reprice_Status__c);
        Assert.areEqual('Completed', b.Status__c);
        Assert.isNotNull(b.Reprice_Completed_At__c);
        Assert.isTrue(b.Dispatch_Response__c.startsWith('500'), b.Dispatch_Response__c);
        for (Migration_Job__c j : [SELECT Status__c, Reprice_Status__c, Reprice_Error__c FROM Migration_Job__c WHERE Migration_Batch__c = :batchId]) {
            Assert.areEqual('Succeeded', j.Status__c);
            Assert.areEqual('Failed', j.Reprice_Status__c);
            Assert.isTrue(j.Reprice_Error__c.startsWith('DISPATCH_FAILED: 500'), j.Reprice_Error__c);
        }
    }

    @IsTest
    static void calloutExceptionFailsTheReprice() {
        mock(null, null);
        Test.startTest();
        Id batchId = MigrationConsoleController.startReprice(migratedIds());
        Test.stopTest();
        Assert.areEqual('Completed With Errors', [SELECT Reprice_Status__c FROM Migration_Batch__c WHERE Id = :batchId].Reprice_Status__c);
        Assert.isTrue([SELECT Reprice_Error__c FROM Migration_Job__c WHERE Migration_Batch__c = :batchId LIMIT 1].Reprice_Error__c.contains('CalloutException'));
    }

    @IsTest
    static void emptySelectionIsRejected() {
        try {
            MigrationConsoleController.startReprice(new List<Id>());
            Assert.fail('must be rejected');
        } catch (AuraHandledException e) {
            Assert.areEqual('Select at least one quote.', e.getMessage());
        }
    }

    @IsTest
    static void filters() {
        Id accId = [SELECT Id FROM Account WHERE Name = 'REPTEST Account'].Id;
        Assert.areEqual(3, MigrationConsoleController.getQuotes(null, accId, 'All', 'All', false).size());
        Assert.areEqual(3, MigrationConsoleController.getQuotes(null, accId, null, null, false).size());
        Assert.areEqual(2, MigrationConsoleController.getQuotes(null, accId, 'Succeeded', null, false).size());
        Assert.areEqual(1, MigrationConsoleController.getQuotes(null, accId, 'None', null, false).size(), 'never migrated');
        Assert.areEqual(1, MigrationConsoleController.getQuotes(null, accId, null, 'Succeeded', false).size());
        Assert.areEqual(1, MigrationConsoleController.getQuotes(null, accId, null, 'Failed', false).size());
        Assert.areEqual(1, MigrationConsoleController.getQuotes(null, accId, null, 'None', false).size(), 'no reprice status');
        Assert.areEqual(1, MigrationConsoleController.getQuotes(null, accId, 'Succeeded', 'Failed', false).size());
        Assert.areEqual(0, MigrationConsoleController.getQuotes(null, accId, 'Failed', null, false).size());
        update new Migration_Job__c(Id = [SELECT Id FROM Migration_Job__c WHERE Reprice_Status__c = 'Failed'].Id, Status__c = 'Failed');
        Assert.areEqual(1, MigrationConsoleController.getQuotes(null, accId, 'Failed', null, false).size());
    }

    @IsTest
    static void filterOptionsComeFromThePicklists() {
        MigrationConsoleController.FilterOptions o = MigrationConsoleController.getFilterOptions();
        Assert.areEqual(new List<String>{ 'All', 'None', 'Queued', 'Extracting', 'Validating', 'Transforming', 'Loading', 'Succeeded', 'Failed' },
            o.migration);
        Assert.areEqual(new List<String>{ 'All', 'None', 'Queued', 'In Progress', 'Succeeded', 'Failed', 'Skipped' }, o.reprice);
    }
}
