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

    // Phase 40 (D-162): a quote shaped like TQ-16 + TQ-20 + TQ-17: two ramp series (Year 1, Year 2), an MDQ option in a
    // bundle, a one-time fee, a nested bundle option and a CPQ group.
    @IsTest
    static void getQuoteLinesReturnsRampAndRegularLines() {
        Id q = draftQuoteIds()[0];
        Product2 sub = new Product2(Name = 'CTRLTEST SUB', ProductCode = 'CTRLTEST-SUB', IsActive = true);
        Product2 one = new Product2(Name = 'CTRLTEST ONE', ProductCode = 'CTRLTEST-ONE', IsActive = true);
        Product2 mdq = new Product2(Name = 'CTRLTEST MDQ', ProductCode = 'CTRLTEST-MDQ', IsActive = true);
        insert new List<Product2>{ sub, one, mdq };
        SBQQ__Dimension__c dim = new SBQQ__Dimension__c(Name = 'CTRLTEST Annual', SBQQ__Product__c = mdq.Id, SBQQ__Type__c = 'Year');
        SBQQ__QuoteLineGroup__c grp = new SBQQ__QuoteLineGroup__c(Name = 'Year 2027', SBQQ__Quote__c = q, SBQQ__Number__c = 1);
        Date y1 = Date.newInstance(2027, 1, 1), y2 = Date.newInstance(2028, 1, 1);
        SBQQ.TriggerControl.disable();
        try {
            insert dim;
            insert grp;
            SBQQ__QuoteLine__c parent = line(q, 3, one, 1, 500, 'One-Time');
            insert parent;
            List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>{
                ramp(line(q, 1, sub, 3, 100, 'Recurring'), 'S0', 2, y2),
                ramp(line(q, 1, sub, 2, 100, 'Recurring'), 'S0', 1, y1),
                ramp(line(q, 2, sub, 1, 100, 'Recurring'), 'S1', 1, y1),
                ramp(line(q, 2, sub, 4, 100, 'Recurring'), 'S1', 2, y2),
                line(q, 5, one, 1, 50, 'One-Time'),
                line(q, 6, sub, 2, 100, 'Recurring')
            };
            SBQQ__QuoteLine__c mdqLine = line(q, 4, mdq, 2, 100, 'Recurring');
            mdqLine.SBQQ__Dimension__c = dim.Id;
            mdqLine.SBQQ__SegmentIndex__c = 1;
            mdqLine.SBQQ__RequiredBy__c = parent.Id;
            lines.add(mdqLine);
            lines[4].SBQQ__RequiredBy__c = parent.Id;
            lines[4].SBQQ__Discount__c = 10;
            lines[5].SBQQ__Group__c = grp.Id;
            insert lines;
        } finally {
            SBQQ.TriggerControl.enable();
        }

        List<MigrationConsoleController.QuoteLineRow> rows = MigrationConsoleController.getQuoteLines(q);
        Assert.areEqual(8, rows.size());
        List<String> order = new List<String>();
        for (MigrationConsoleController.QuoteLineRow r : rows) {
            order.add(r.lineNumber.intValue() + '/' + (r.segmentIndex == null ? '-' : String.valueOf(r.segmentIndex.intValue())));
        }
        Assert.areEqual('1/1,1/2,2/1,2/2,3/-,4/1,5/-,6/-', String.join(order, ','), 'by line number, then year');

        MigrationConsoleController.QuoteLineRow first = rows[0];
        Assert.isTrue(first.isRamp);
        Assert.areEqual('S0', first.segmentKey);
        Assert.areEqual('Year 1', first.segmentLabel);
        Assert.areEqual('CTRLTEST-SUB', first.productCode);
        Assert.areEqual(2, first.quantity);
        Assert.areEqual(100, first.listPrice);
        Assert.areEqual(100, first.netUnitPrice);
        Assert.areEqual('Recurring', first.chargeType);
        Assert.areEqual('Annual', first.billingFrequency);

        MigrationConsoleController.QuoteLineRow parentRow = rows[4], mdqRow = rows[5], option = rows[6], grouped = rows[7];
        Assert.isFalse(parentRow.isRamp, 'a fee is a regular line');
        Assert.isNull(parentRow.requiredById);
        Assert.isTrue(mdqRow.isRamp, 'an MDQ line is a ramp line');
        Assert.areEqual('CTRLTEST Annual', mdqRow.dimensionName);
        Assert.areEqual(parentRow.id, mdqRow.requiredById, 'a ramped bundle option keeps its parent');
        Assert.isFalse(option.isRamp);
        Assert.areEqual(parentRow.id, option.requiredById);
        Assert.areEqual(10, option.discount);
        Assert.isFalse(grouped.isRamp, 'a CPQ group alone does not make a ramp');
        Assert.areEqual('Year 2027', grouped.groupName);
    }

    static SBQQ__QuoteLine__c line(Id quoteId, Integer num, Product2 p, Decimal qty, Decimal price, String chargeType) {
        SBQQ__QuoteLine__c l = new SBQQ__QuoteLine__c(SBQQ__Quote__c = quoteId, SBQQ__Number__c = num, SBQQ__Product__c = p.Id,
            SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = price, SBQQ__NetPrice__c = price, SBQQ__ChargeType__c = chargeType);
        if (chargeType == 'Recurring') {
            l.SBQQ__BillingFrequency__c = 'Annual';
            l.SBQQ__BillingType__c = 'Advance';      // the org's validation rule for recurring lines
        }
        return l;
    }

    static SBQQ__QuoteLine__c ramp(SBQQ__QuoteLine__c l, String key, Integer index, Date start) {
        l.SBQQ__SegmentKey__c = key;
        l.SBQQ__SegmentIndex__c = index;
        l.SBQQ__SegmentLabel__c = 'Year ' + index;
        l.SBQQ__StartDate__c = start;
        l.SBQQ__EndDate__c = start.addYears(1).addDays(-1);
        return l;
    }

    @IsTest
    static void getQuoteLinesHandlesNoLinesAndOtherRecords() {
        Assert.areEqual(0, MigrationConsoleController.getQuoteLines(draftQuoteIds()[0]).size(), 'a quote without lines');
        Id accId = [SELECT Id FROM Account WHERE Name = 'CTRLTEST Account'].Id;
        for (Id bad : new List<Id>{ null, accId }) {
            try {
                MigrationConsoleController.getQuoteLines(bad);
                Assert.fail('must be refused: ' + bad);
            } catch (AuraHandledException e) {
                Assert.areEqual('This is not a CPQ quote.', messageOf(e));
            }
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
