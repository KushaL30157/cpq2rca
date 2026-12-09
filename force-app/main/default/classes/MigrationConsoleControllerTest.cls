@IsTest
private class MigrationConsoleControllerTest {

    @TestSetup
    static void setup() {
        Account acc = new Account(Name = 'CTRLTEST Account');
        insert acc;
        SBQQ.TriggerControl.disable();   // plain test quotes; no CPQ calculation needed
        try {
            insert new List<SBQQ__Quote__c>{
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Approved', SBQQ__Account__c = acc.Id)
            };
        } finally {
            SBQQ.TriggerControl.enable();
        }
    }

    static List<Id> draftQuoteIds() {
        return new List<Id>(new Map<Id, SBQQ__Quote__c>([SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Status__c = 'Draft']).keySet());
    }

    static void accept() {
        Test.setMock(HttpCalloutMock.class, new MigrationDispatchQueueableTest.MockService(202, '{"requestId":"req-1","accepted":2}'));
    }

    static String messageOf(Exception e) { return e.getMessage(); }

    @IsTest
    static void getQuotesReturnsRowsAndFilters() {
        Id accId = [SELECT Id FROM Account WHERE Name = 'CTRLTEST Account'].Id;
        List<MigrationConsoleController.QuoteRow> all = MigrationConsoleController.getQuotes(null, accId, 'All', null, false);
        Assert.areEqual(3, all.size());
        Assert.isTrue(all[0].eligible, 'D-39: everything is eligible for now');
        Assert.areEqual('CTRLTEST Account', all[0].accountName);
        Assert.areEqual(2, MigrationConsoleController.getQuotes('Draft', accId, 'All', null, false).size());

        // Mark one quote as migrated, then check the Pending / Migrated filters
        Id q = draftQuoteIds()[0];
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Completed');
        insert b;
        insert new Migration_Job__c(Migration_Batch__c = b.Id, CPQ_Quote__c = q, Idempotency_Key__c = String.valueOf(q), Status__c = 'Succeeded',
            Reprice_Status__c = 'Succeeded');
        List<MigrationConsoleController.QuoteRow> migrated = MigrationConsoleController.getQuotes(null, accId, 'Succeeded', null, false);
        Assert.areEqual(1, migrated.size());
        Assert.areEqual('Succeeded', migrated[0].repriceStatus);
        Migration_Batch__c rolled = [SELECT Repriced_Jobs__c, Reprice_Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b.Id];
        Assert.areEqual(1, rolled.Repriced_Jobs__c);
        Assert.areEqual(0, rolled.Reprice_Failed_Jobs__c);
        Assert.areEqual(2, MigrationConsoleController.getQuotes(null, accId, 'None', null, false).size());
    }

    @IsTest
    static void getQuotesListsOnlyUnorderedQuotesAndAmendments() {
        Account acc = new Account(Name = 'CTRLTEST Amend');
        insert acc;
        SBQQ.TriggerControl.disable();
        try {
            insert new List<SBQQ__Quote__c>{
                new SBQQ__Quote__c(SBQQ__Type__c = 'Amendment', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Amendment', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id, SBQQ__Ordered__c = true),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Renewal', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id, SBQQ__Ordered__c = true)
            };
        } finally {
            SBQQ.TriggerControl.enable();
        }
        List<MigrationConsoleController.QuoteRow> rows = MigrationConsoleController.getQuotes(null, acc.Id, 'All', null, false);
        Assert.areEqual(2, rows.size(), 'Phase 37 (D-156): only the unordered Quote and Amendment are listed');
        Set<String> types = new Set<String>();
        for (MigrationConsoleController.QuoteRow r : rows) { types.add(r.type); }
        Assert.areEqual(new Set<String>{ 'Quote', 'Amendment' }, types);
    }

    static Id orderedQuote(String status) {
        Id accId = [SELECT Id FROM Account WHERE Name = 'CTRLTEST Account'].Id;
        SBQQ__Quote__c q = new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = status, SBQQ__Account__c = accId,
            SBQQ__Ordered__c = true);
        SBQQ.TriggerControl.disable();
        try { insert q; } finally { SBQQ.TriggerControl.enable(); }
        return q.Id;
    }

    @IsTest
    static void startMigrationQueuesOrderedQuoteAndKeepsItsRcaQuote() {
        // D-156: no rejection; the ordered quote is queued with the others and the service fails only its job
        // (ALREADY_ORDERED). The RCA quote migrated from it earlier is not deleted for a re-migration (D-108).
        accept();
        Id ordered = orderedQuote('Draft');
        List<Id> ids = draftQuoteIds();             // the two unordered Draft quotes and the ordered one
        Assert.areEqual(3, ids.size());
        Quote rca = new Quote(Name = 'CTRLTEST RCA', Pricebook2Id = Test.getStandardPricebookId(), Legacy_Quote__c = String.valueOf(ordered),
            IsMigrated__c = true);
        insert rca;
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Completed');
        insert b;
        Migration_Job__c j = new Migration_Job__c(Migration_Batch__c = b.Id, CPQ_Quote__c = ordered, Idempotency_Key__c = String.valueOf(ordered),
            Status__c = 'Succeeded', Attempt__c = 1, RCA_Quote__c = rca.Id);
        insert j;

        Test.startTest();
        Id batchId = MigrationConsoleController.startMigration(ids);
        Test.stopTest();

        Assert.areEqual(3, [SELECT COUNT() FROM Migration_Job__c WHERE Migration_Batch__c = :batchId], 'every selected quote is queued');
        Migration_Job__c after = [SELECT Status__c, Attempt__c, RCA_Quote__c FROM Migration_Job__c WHERE Id = :j.Id];
        Assert.areEqual('Queued', after.Status__c);
        Assert.areEqual(2, after.Attempt__c);
        Assert.areEqual(rca.Id, after.RCA_Quote__c);
        Assert.areEqual(1, [SELECT COUNT() FROM Quote WHERE Id = :rca.Id], 'the RCA quote migrated earlier is kept');
    }

    @IsTest
    static void getQuotesListsOnlyTestCasesInCaseOrder() {
        Id accId = [SELECT Id FROM Account WHERE Name = 'CTRLTEST Account'].Id;
        List<SBQQ__Quote__c> quotes = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :accId ORDER BY CreatedDate];
        quotes[0].Migration_Test_Case__c = 'TQ-02 Second';
        quotes[1].Migration_Test_Case__c = 'TQ-01 First';
        SBQQ.TriggerControl.disable();
        try { update new List<SBQQ__Quote__c>{ quotes[0], quotes[1] }; } finally { SBQQ.TriggerControl.enable(); }
        List<MigrationConsoleController.QuoteRow> rows = MigrationConsoleController.getQuotes(null, accId, 'All', null, true);
        Assert.areEqual(2, rows.size(), 'Only quotes with a test case');
        Assert.areEqual('TQ-01 First', rows[0].testCase);
        Assert.areEqual('TQ-02 Second', rows[1].testCase);
        Assert.areEqual(3, MigrationConsoleController.getQuotes(null, accId, 'All', null, false).size());
    }

    @IsTest
    static void startMigrationCreatesBatchJobsAndDispatches() {
        accept();
        Test.startTest();
        Id batchId = MigrationConsoleController.startMigration(draftQuoteIds());
        Test.stopTest();

        MigrationConsoleController.BatchStatus s = MigrationConsoleController.getBatchStatus(batchId);
        Assert.areEqual('Submitted', s.batch.Status__c);
        Assert.areEqual('req-1', s.batch.Service_Request_Id__c);
        Assert.areEqual(2, s.jobs.size());
        Assert.areEqual(2, s.batch.Total_Jobs__c);
        for (Migration_Job__c j : s.jobs) {
            Assert.areEqual('Queued', j.Status__c);
            Assert.areEqual(1, j.Attempt__c);
        }
    }

    @IsTest
    static void startMigrationRejectsRunningQuotes() {
        accept();
        List<Id> ids = draftQuoteIds();
        Test.startTest();
        MigrationConsoleController.startMigration(ids);
        try {
            MigrationConsoleController.startMigration(ids);
            Assert.fail('second start must be rejected while the first is queued');
        } catch (AuraHandledException e) {
            Assert.isTrue(messageOf(e).startsWith('Migration or reprice still running'), messageOf(e));
        }
        Test.stopTest();
        Assert.areEqual(1, [SELECT COUNT() FROM Migration_Batch__c]);
    }

    @IsTest
    static void startMigrationRemigratesSucceededQuote() {
        accept();
        Id q = draftQuoteIds()[0];
        Quote rca = new Quote(Name = 'CTRLTEST RCA', Pricebook2Id = Test.getStandardPricebookId(), Legacy_Quote__c = String.valueOf(q), IsMigrated__c = true);
        insert rca;
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Completed');
        insert b;
        Migration_Job__c j = new Migration_Job__c(Migration_Batch__c = b.Id, CPQ_Quote__c = q, Idempotency_Key__c = String.valueOf(q),
            Status__c = 'Succeeded', Attempt__c = 1, RCA_Quote__c = rca.Id, Reprice_Status__c = 'Failed', Reprice_Error__c = 'PRICE_DRIFT');
        insert j;

        Test.startTest();
        Id batchId = MigrationConsoleController.startMigration(new List<Id>{ q });
        Test.stopTest();

        Assert.areEqual(0, [SELECT COUNT() FROM Quote WHERE Id = :rca.Id]);
        Migration_Job__c after = [SELECT Status__c, Attempt__c, RCA_Quote__c, Reprice_Status__c, Migration_Batch__c FROM Migration_Job__c WHERE Id = :j.Id];
        Assert.areEqual('Queued', after.Status__c);
        Assert.areEqual(2, after.Attempt__c);
        Assert.isNull(after.RCA_Quote__c);
        Assert.isNull(after.Reprice_Status__c);
        Assert.areEqual(batchId, after.Migration_Batch__c);
    }

    @IsTest
    static void startMigrationRejectsQuoteWithRunningReprice() {
        Id q = draftQuoteIds()[0];
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Completed');
        insert b;
        insert new Migration_Job__c(Migration_Batch__c = b.Id, CPQ_Quote__c = q, Idempotency_Key__c = String.valueOf(q),
            Status__c = 'Succeeded', Reprice_Status__c = 'In Progress');
        try {
            MigrationConsoleController.startMigration(new List<Id>{ q });
            Assert.fail('a running reprice must block re-migration');
        } catch (AuraHandledException e) {
            Assert.isTrue(messageOf(e).contains('reprice In Progress'), messageOf(e));
        }
    }

    @IsTest
    static void startMigrationValidatesInput() {
        try {
            MigrationConsoleController.startMigration(new List<Id>());
            Assert.fail('empty list must be rejected');
        } catch (AuraHandledException e) {
            Assert.areEqual('Select at least one quote.', messageOf(e));
        }
        List<Id> tooMany = new List<Id>();
        Id q = draftQuoteIds()[0];
        for (Integer i = 0; i <= MigrationConsoleController.MAX_QUOTES; i++) { tooMany.add(q); }
        try {
            MigrationConsoleController.startMigration(tooMany);
            Assert.fail('2001 ids must be rejected');
        } catch (AuraHandledException e) {
            Assert.isTrue(messageOf(e).contains('at most 2000'), messageOf(e));
        }
    }

    @IsTest
    static void startMigrationReusesFailedJob() {
        Id q = draftQuoteIds()[0];
        Migration_Batch__c old = new Migration_Batch__c(Status__c = 'Completed With Errors');
        insert old;
        Migration_Job__c j = new Migration_Job__c(Migration_Batch__c = old.Id, CPQ_Quote__c = q, Idempotency_Key__c = String.valueOf(q),
            Status__c = 'Failed', Error_Code__c = 'PRODUCT_NOT_MAPPED', Attempt__c = 1, Reprice_Status__c = 'Failed', Reprice_Error__c = 'old');
        insert j;

        accept();
        Test.startTest();
        Id batchId = MigrationConsoleController.startMigration(new List<Id>{ q });
        Test.stopTest();

        Migration_Job__c after = [SELECT Migration_Batch__c, Status__c, Attempt__c, Error_Code__c, Reprice_Status__c, Reprice_Error__c FROM Migration_Job__c WHERE Id = :j.Id];
        Assert.areEqual(batchId, after.Migration_Batch__c, 'same job record moved to the new batch');
        Assert.areEqual(2, after.Attempt__c);
        Assert.isNull(after.Error_Code__c);
        Assert.isNull(after.Reprice_Status__c, 'old reprice result is cleared on requeue');
        Assert.isNull(after.Reprice_Error__c);
        Assert.areEqual(1, [SELECT COUNT() FROM Migration_Job__c], 'no duplicate job');
    }

    @IsTest
    static void retryFailedMovesFailedJobsToNewBatch() {
        Id q = draftQuoteIds()[0];
        Migration_Batch__c old = new Migration_Batch__c(Status__c = 'Dispatch Failed');
        insert old;
        insert new Migration_Job__c(Migration_Batch__c = old.Id, CPQ_Quote__c = q, Idempotency_Key__c = String.valueOf(q),
            Status__c = 'Failed', Error_Code__c = 'DISPATCH_FAILED', Attempt__c = 1);

        accept();
        Test.startTest();
        Id newBatch = MigrationConsoleController.retryFailed(old.Id);
        Test.stopTest();

        Assert.areNotEqual(old.Id, newBatch);
        Migration_Job__c j = [SELECT Migration_Batch__c, Status__c, Attempt__c FROM Migration_Job__c];
        Assert.areEqual(newBatch, j.Migration_Batch__c);
        Assert.areEqual(2, j.Attempt__c);
        Assert.areEqual('Submitted', [SELECT Status__c FROM Migration_Batch__c WHERE Id = :newBatch].Status__c);
    }

    @IsTest
    static void retryFailedWithNothingToRetry() {
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Completed');
        insert b;
        try {
            MigrationConsoleController.retryFailed(b.Id);
            Assert.fail('must be rejected');
        } catch (AuraHandledException e) {
            Assert.areEqual('This batch has no failed jobs to retry.', messageOf(e));
        }
    }

    @IsTest
    static void deleteMigratedQuoteResetsJob() {
        Id q = draftQuoteIds()[0];
        Quote rca = new Quote(Name = 'CTRLTEST RCA', Pricebook2Id = Test.getStandardPricebookId(), Legacy_Quote__c = String.valueOf(q), IsMigrated__c = true);
        insert rca;
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Completed');
        insert b;
        Migration_Job__c j = new Migration_Job__c(Migration_Batch__c = b.Id, CPQ_Quote__c = q, Idempotency_Key__c = String.valueOf(q),
            Status__c = 'Succeeded', RCA_Quote__c = rca.Id);
        insert j;

        MigrationConsoleController.deleteMigratedQuote(rca.Id);

        Assert.areEqual(0, [SELECT COUNT() FROM Quote WHERE Id = :rca.Id]);
        Migration_Job__c after = [SELECT Status__c, Error_Code__c, RCA_Quote__c FROM Migration_Job__c WHERE Id = :j.Id];
        Assert.areEqual('Failed', after.Status__c);
        Assert.areEqual('DELETED_BY_USER', after.Error_Code__c);
        Assert.isNull(after.RCA_Quote__c);

        try {
            MigrationConsoleController.deleteMigratedQuote(rca.Id);
            Assert.fail('second delete must be rejected');
        } catch (AuraHandledException e) {
            Assert.isTrue(messageOf(e).startsWith('RCA quote not found'), messageOf(e));
        }
    }
}
