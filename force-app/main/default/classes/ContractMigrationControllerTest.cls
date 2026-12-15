@IsTest
private class ContractMigrationControllerTest {

    @TestSetup
    static void setup() {
        Account acc = new Account(Name = 'CTRTEST Account');
        insert acc;
        SBQQ.TriggerControl.disable();   // plain CPQ test records; no CPQ automation needed
        try {
            List<SBQQ__Quote__c> quotes = new List<SBQQ__Quote__c>{
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id),
                new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id)
            };
            insert quotes;
            insert new List<Contract>{
                new Contract(AccountId = acc.Id, StartDate = Date.newInstance(2026, 1, 1), ContractTerm = 12, SBQQ__Quote__c = quotes[0].Id),
                new Contract(AccountId = acc.Id, StartDate = Date.newInstance(2026, 1, 1), ContractTerm = 12, SBQQ__Quote__c = quotes[1].Id),
                // an RCA contract made by the migration: never listed
                new Contract(AccountId = acc.Id, StartDate = Date.newInstance(2026, 1, 1), ContractTerm = 12, Legacy_CPQ_Contract__c = '800000000000001AAA')
            };
        } finally {
            SBQQ.TriggerControl.enable();
        }
    }

    static List<Id> cpqContractIds() {
        return new List<Id>(new Map<Id, Contract>([SELECT Id FROM Contract WHERE SBQQ__Quote__c != null]).keySet());
    }

    static void accept() {
        Test.setMock(HttpCalloutMock.class, new MigrationDispatchQueueableTest.MockService(202, '{"requestId":"req-c","accepted":2}'));
    }

    @IsTest
    static void getContractsListsOnlyCpqContractsAndFilters() {
        Id accId = [SELECT Id FROM Account WHERE Name = 'CTRTEST Account'].Id;
        Assert.areEqual(2, ContractMigrationController.getContracts(accId, 'All', false).size(), 'RCA target contracts are excluded');
        Id c = cpqContractIds()[0];
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Contract Migration', Status__c = 'Completed');
        insert b;
        insert new Migration_Job__c(Migration_Batch__c = b.Id, Source_Type__c = 'Contract', CPQ_Contract__c = c,
            Idempotency_Key__c = String.valueOf(c), Status__c = 'Failed', Stage__c = 'Validation', Error_Code__c = 'HAS_AMENDMENTS');
        List<ContractMigrationController.ContractRow> failed = ContractMigrationController.getContracts(accId, 'Failed', false);
        Assert.areEqual(1, failed.size());
        Assert.areEqual('HAS_AMENDMENTS', failed[0].errorCode);
        Assert.areEqual(1, ContractMigrationController.getContracts(accId, 'None', false).size());
    }

    @IsTest
    static void getContractsListsOnlyTestCases() {
        Id accId = [SELECT Id FROM Account WHERE Name = 'CTRTEST Account'].Id;
        Contract c = new Contract(Id = cpqContractIds()[0], Migration_Test_Case__c = 'TC-01 Initial sale only');
        update c;
        List<ContractMigrationController.ContractRow> rows = ContractMigrationController.getContracts(accId, 'All', true);
        Assert.areEqual(1, rows.size(), 'Only contracts with a test case');
        Assert.areEqual('TC-01 Initial sale only', rows[0].testCase);
    }

    static Order order(Id accId, Id quoteId, Date effective) {
        return new Order(AccountId = accId, SBQQ__Quote__c = quoteId, EffectiveDate = effective, Status = 'Draft',
                         Pricebook2Id = Test.getStandardPricebookId());
    }

    @IsTest
    static void familyListsOriginalThenAmendmentsByOrderDateThenQuotesWithoutOrder() {
        Contract c = [SELECT Id, AccountId, SBQQ__Quote__c FROM Contract WHERE Id = :cpqContractIds()[0]];
        Id rcaContract = [SELECT Id FROM Contract WHERE Legacy_CPQ_Contract__c != null].Id;
        Opportunity opp = new Opportunity(Name = 'CTRTEST Opp', StageName = 'Prospecting', CloseDate = Date.newInstance(2026, 1, 1), AccountId = c.AccountId);
        insert opp;
        SBQQ.TriggerControl.disable();
        SBQQ__Quote__c amendA, amendB, noOrder, draft, renewal;
        Order original, rcaOrder;
        try {
            update new SBQQ__Quote__c(Id = c.SBQQ__Quote__c, SBQQ__Opportunity2__c = opp.Id);
            amendA = new SBQQ__Quote__c(SBQQ__Type__c = 'Amendment', SBQQ__Ordered__c = true, SBQQ__MasterContract__c = c.Id, SBQQ__Account__c = c.AccountId);
            amendB = new SBQQ__Quote__c(SBQQ__Type__c = 'Amendment', SBQQ__Ordered__c = true, SBQQ__MasterContract__c = c.Id, SBQQ__Account__c = c.AccountId);
            noOrder = new SBQQ__Quote__c(SBQQ__Type__c = 'Amendment', SBQQ__Ordered__c = true, SBQQ__MasterContract__c = c.Id, SBQQ__Account__c = c.AccountId);
            draft = new SBQQ__Quote__c(SBQQ__Type__c = 'Amendment', SBQQ__Ordered__c = false, SBQQ__MasterContract__c = c.Id, SBQQ__Account__c = c.AccountId);
            renewal = new SBQQ__Quote__c(SBQQ__Type__c = 'Renewal', SBQQ__Ordered__c = true, SBQQ__MasterContract__c = c.Id, SBQQ__Account__c = c.AccountId);
            insert new List<SBQQ__Quote__c>{ amendA, amendB, noOrder, draft, renewal };
            original = order(c.AccountId, c.SBQQ__Quote__c, Date.newInstance(2026, 1, 1));
            List<Order> orders = new List<Order>{
                original,
                order(c.AccountId, amendA.Id, Date.newInstance(2026, 7, 1)),   // created first, dated later: Amend 2
                order(c.AccountId, amendA.Id, Date.newInstance(2026, 7, 1)),   // an order split: a second Amend 2
                order(c.AccountId, amendB.Id, Date.newInstance(2026, 4, 1)),   // Amend 1
                order(c.AccountId, renewal.Id, Date.newInstance(2027, 1, 1))   // renewals are hidden
            };
            insert orders;
            Product2 p = new Product2(Name = 'CTRTEST Product', ProductCode = 'CTR-SUB', IsActive = true);
            insert p;
            PricebookEntry pbe = new PricebookEntry(Pricebook2Id = Test.getStandardPricebookId(), Product2Id = p.Id, UnitPrice = 100, IsActive = true);
            insert pbe;
            insert new OrderItem(OrderId = original.Id, PricebookEntryId = pbe.Id, Product2Id = p.Id, Quantity = 10, UnitPrice = 100);
            rcaOrder = new Order(AccountId = c.AccountId, EffectiveDate = Date.newInstance(2026, 1, 1), Status = 'Draft',
                                 Legacy_CPQ_Order__c = String.valueOf(original.Id));
            insert rcaOrder;
        } finally {
            SBQQ.TriggerControl.enable();
        }
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Contract Migration', Status__c = 'Completed');
        insert b;
        insert new List<Migration_Job__c>{
            new Migration_Job__c(Migration_Batch__c = b.Id, Source_Type__c = 'Contract', CPQ_Contract__c = c.Id,
                Idempotency_Key__c = String.valueOf(c.Id), Status__c = 'Succeeded', RCA_Contract__c = rcaContract),
            new Migration_Job__c(Migration_Batch__c = b.Id, Source_Type__c = 'Quote', CPQ_Quote__c = draft.Id,
                Idempotency_Key__c = String.valueOf(draft.Id), Status__c = 'Failed', Error_Code__c = 'CONTRACT_NOT_MIGRATED')
        };

        ContractMigrationController.ContractFamily f = ContractMigrationController.getContractFamily(c.Id);
        List<String> labels = new List<String>();
        for (ContractMigrationController.FamilyMember m : f.members) { labels.add(m.label); }
        Assert.areEqual('Original sale,Amend 1,Amend 2,Amend 2,Amendment (no order),Draft amendment', String.join(labels, ','));
        Assert.areEqual(c.AccountId, f.accountId);
        Assert.areEqual('Succeeded', f.contract.migrationStatus);
        Assert.isNotNull(f.rcaContractNumber);

        ContractMigrationController.FamilyMember o = f.members[0];
        Assert.areEqual(original.Id, o.orderId);
        Assert.areEqual('CTR-SUB x10', o.products);
        Assert.areEqual('CTRTEST Opp', o.opportunityName);
        Assert.areEqual('Prospecting', o.opportunityStage);
        Assert.areEqual('Succeeded', o.migrationStatus);
        Assert.areEqual(rcaOrder.Id, o.rcaRecordId);
        Assert.areEqual(amendB.Id, f.members[1].quoteId);
        Assert.areEqual('No RCA order', f.members[1].migrationStatus, 'contract migrated, but no RCA order for this CPQ order');
        Assert.areEqual(amendA.Id, f.members[2].quoteId);
        Assert.areEqual(amendA.Id, f.members[3].quoteId);
        Assert.areNotEqual(f.members[2].orderId, f.members[3].orderId);
        Assert.areEqual(noOrder.Id, f.members[4].quoteId);
        Assert.isNull(f.members[4].orderId);
        ContractMigrationController.FamilyMember d = f.members[5];
        Assert.areEqual(draft.Id, d.quoteId);
        Assert.areEqual('Draft', d.kind);
        Assert.areEqual('Failed', d.migrationStatus);
        Assert.areEqual('CONTRACT_NOT_MIGRATED', d.errorCode);
        for (ContractMigrationController.FamilyMember m : f.members) {
            Assert.areNotEqual(renewal.Id, m.quoteId, 'renewals are hidden');
        }
    }

    @IsTest
    static void familyOfContractWithoutOrdersAndOfNonCpqContract() {
        ContractMigrationController.ContractFamily f = ContractMigrationController.getContractFamily(cpqContractIds()[0]);
        Assert.areEqual(1, f.members.size());
        Assert.areEqual('Original sale', f.members[0].label);
        Assert.isNull(f.members[0].orderId);
        Assert.areEqual('Not migrated', f.members[0].migrationStatus);
        Assert.isNull(f.contract.migrationStatus);
        Id rca = [SELECT Id FROM Contract WHERE Legacy_CPQ_Contract__c != null].Id;
        try {
            ContractMigrationController.getContractFamily(rca);
            Assert.fail('expected a rejection');
        } catch (AuraHandledException e) {
            Assert.areEqual('This is not a CPQ contract.', e.getMessage());
        }
    }

    @IsTest
    static void startCreatesContractBatchAndDispatches() {
        accept();
        Test.startTest();
        Id batchId = ContractMigrationController.startContractMigration(cpqContractIds());
        Test.stopTest();
        Migration_Batch__c b = [SELECT Type__c, Status__c, Service_Request_Id__c FROM Migration_Batch__c WHERE Id = :batchId];
        Assert.areEqual('Contract Migration', b.Type__c);
        Assert.areEqual('Submitted', b.Status__c);
        Assert.areEqual('req-c', b.Service_Request_Id__c);
        for (Migration_Job__c j : [SELECT Source_Type__c, CPQ_Contract__c, Idempotency_Key__c, Status__c, Attempt__c
                                   FROM Migration_Job__c WHERE Migration_Batch__c = :batchId]) {
            Assert.areEqual('Contract', j.Source_Type__c);
            Assert.areEqual(String.valueOf(j.CPQ_Contract__c), j.Idempotency_Key__c);
            Assert.areEqual('Queued', j.Status__c);
            Assert.areEqual(1, j.Attempt__c);
        }
    }

    @IsTest
    static void startRejectsSucceededRunningAndNonCpqContracts() {
        Id c = cpqContractIds()[0];
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Contract Migration', Status__c = 'Completed');
        insert b;
        Migration_Job__c j = new Migration_Job__c(Migration_Batch__c = b.Id, Source_Type__c = 'Contract', CPQ_Contract__c = c,
            Idempotency_Key__c = String.valueOf(c), Status__c = 'Succeeded');
        insert j;
        Id rca = [SELECT Id FROM Contract WHERE Legacy_CPQ_Contract__c != null].Id;
        for (List<Id> selection : new List<List<Id>>{ new List<Id>{ c }, new List<Id>{ rca } }) {
            try {
                ContractMigrationController.startContractMigration(selection);
                Assert.fail('expected a rejection');
            } catch (AuraHandledException e) {
                Assert.isTrue(e.getMessage().startsWith('Nothing was started.'), e.getMessage());
            }
        }
        j.Status__c = 'Loading';
        update j;
        try {
            ContractMigrationController.startContractMigration(new List<Id>{ c });
            Assert.fail('expected a rejection');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('migration in progress'), e.getMessage());
        }
        try {
            ContractMigrationController.startContractMigration(new List<Id>());
            Assert.fail('expected a rejection');
        } catch (AuraHandledException e) {
            Assert.areEqual('Select at least one contract.', e.getMessage());
        }
    }

    @IsTest
    static void startRejectsAContractMigratedInPlace() {
        // Phase 39 (D-158): the RCA_Managed__c marker blocks a second run even without a job record
        Contract c = [SELECT Id, ContractNumber FROM Contract WHERE SBQQ__Quote__c != null LIMIT 1];
        SBQQ.TriggerControl.disable();
        try {
            update new Contract(Id = c.Id, RCA_Managed__c = true);
        } finally {
            SBQQ.TriggerControl.enable();
        }
        try {
            ContractMigrationController.startContractMigration(new List<Id>{ c.Id });
            Assert.fail('expected a rejection');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('#' + c.ContractNumber + ': already migrated (in place)'), e.getMessage());
        }
        Assert.areEqual(0, [SELECT COUNT() FROM Migration_Batch__c]);
    }

    @IsTest
    static void failedJobIsRequeuedAndRetried() {
        accept();
        Id c = cpqContractIds()[0];
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Contract Migration', Status__c = 'Completed');
        insert b;
        Migration_Job__c j = new Migration_Job__c(Migration_Batch__c = b.Id, Source_Type__c = 'Contract', CPQ_Contract__c = c,
            Idempotency_Key__c = String.valueOf(c), Status__c = 'Failed', Attempt__c = 1, Error_Code__c = 'X', Stage__c = 'Order');
        insert j;
        Test.startTest();
        Id retry = ContractMigrationController.retryContractFailed(b.Id);
        Test.stopTest();
        Migration_Job__c after = [SELECT Migration_Batch__c, Status__c, Attempt__c, Error_Code__c, Stage__c FROM Migration_Job__c WHERE Id = :j.Id];
        Assert.areEqual(retry, after.Migration_Batch__c);
        Assert.areEqual('Queued', after.Status__c);
        Assert.areEqual(2, after.Attempt__c);
        Assert.isNull(after.Error_Code__c);
        Assert.isNull(after.Stage__c);
        ContractMigrationController.BatchStatus s = ContractMigrationController.getContractBatchStatus(retry);
        Assert.areEqual(1, s.jobs.size());
    }

    @IsTest
    static void retryRejectsQuoteBatches() {
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'Completed');
        insert b;
        try {
            ContractMigrationController.retryContractFailed(b.Id);
            Assert.fail('expected a rejection');
        } catch (AuraHandledException e) {
            Assert.areEqual('This is not a contract migration batch.', e.getMessage());
        }
    }

    @IsTest
    static void dispatchPayloadUsesContractKeyAndFailureMarksJobs() {
        Migration_Batch__c b = new Migration_Batch__c(Type__c = 'Contract Migration', Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert b;
        Id c = cpqContractIds()[0];
        insert new Migration_Job__c(Migration_Batch__c = b.Id, Source_Type__c = 'Contract', Idempotency_Key__c = String.valueOf(c),
            Status__c = 'Queued', Attempt__c = 3);
        Map<String, Object> payload = (Map<String, Object>) JSON.deserializeUntyped(ContractDispatchQueueable.buildPayload(
            b, [SELECT Id, Idempotency_Key__c, Attempt__c FROM Migration_Job__c WHERE Migration_Batch__c = :b.Id]));
        Map<String, Object> job = (Map<String, Object>) ((List<Object>) payload.get('jobs'))[0];
        Assert.areEqual(String.valueOf(c), job.get('cpqContractId'));
        Assert.areEqual(3, job.get('attempt'));
        Assert.areEqual(b.Id, payload.get('batchId'));

        Test.setMock(HttpCalloutMock.class, new MigrationDispatchQueueableTest.MockService(500, 'boom'));
        Test.startTest();
        System.enqueueJob(new ContractDispatchQueueable(b.Id));
        Test.stopTest();
        Assert.areEqual('Dispatch Failed', [SELECT Status__c FROM Migration_Batch__c WHERE Id = :b.Id].Status__c);
        Assert.areEqual('DISPATCH_FAILED', [SELECT Error_Code__c FROM Migration_Job__c WHERE Migration_Batch__c = :b.Id].Error_Code__c);
    }
}
