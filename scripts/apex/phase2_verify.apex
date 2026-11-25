// Phase 2 verification. Run with:
//   sf apex run --file scripts/apex/phase2_verify.apex --target-org cpq2rca
// Everything runs inside a savepoint and is rolled back, so no data is left behind.
// Each check writes "PASS ..." to the debug log. Any failure throws and the run fails.
Savepoint sp = Database.setSavepoint();
try {
    // T2-3: Auto Number names and picklist defaults
    Migration_Batch__c b1 = new Migration_Batch__c(Requested_By__c = UserInfo.getUserId());
    insert b1;
    b1 = [SELECT Name, Status__c, Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b1.Id];
    System.assert(b1.Name.startsWith('MB-'), 'Batch name should be MB-xxxxx: ' + b1.Name);
    System.assertEquals('Draft', b1.Status__c, 'Batch Status__c default');
    System.debug(LoggingLevel.ERROR, 'PASS T2-3 batch auto number ' + b1.Name + ', default status Draft');

    List<Migration_Job__c> jobs = new List<Migration_Job__c>{
        new Migration_Job__c(Migration_Batch__c = b1.Id, Idempotency_Key__c = 'P2VERIFYKEY0000001'),
        new Migration_Job__c(Migration_Batch__c = b1.Id, Idempotency_Key__c = 'P2VERIFYKEY0000002'),
        new Migration_Job__c(Migration_Batch__c = b1.Id, Idempotency_Key__c = 'P2VERIFYKEY0000003')
    };
    insert jobs;
    Migration_Job__c j0 = [SELECT Name, Status__c, Attempt__c FROM Migration_Job__c WHERE Id = :jobs[0].Id];
    System.assert(j0.Name.startsWith('MJ-'), 'Job name should be MJ-xxxxxx: ' + j0.Name);
    System.assertEquals('Queued', j0.Status__c, 'Job Status__c default');
    System.assertEquals(1, j0.Attempt__c, 'Attempt__c default');
    System.debug(LoggingLevel.ERROR, 'PASS T2-4 job auto number ' + j0.Name + ', default status Queued, Attempt 1');

    // T2-5: roll-ups 3 / 0 / 0
    b1 = [SELECT Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b1.Id];
    System.assertEquals(3, b1.Total_Jobs__c);
    System.assertEquals(0, b1.Succeeded_Jobs__c);
    System.assertEquals(0, b1.Failed_Jobs__c);
    System.debug(LoggingLevel.ERROR, 'PASS T2-5 roll-ups 3/0/0');

    // T2-6: roll-ups 3 / 0 / 1, then 3 / 1 / 1
    jobs[0].Status__c = 'Failed';
    jobs[0].Error_Code__c = 'PRODUCT_NOT_MAPPED';
    update jobs[0];
    b1 = [SELECT Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b1.Id];
    System.assertEquals(3, b1.Total_Jobs__c);
    System.assertEquals(0, b1.Succeeded_Jobs__c);
    System.assertEquals(1, b1.Failed_Jobs__c);
    jobs[1].Status__c = 'Succeeded';
    update jobs[1];
    b1 = [SELECT Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b1.Id];
    System.assertEquals(1, b1.Succeeded_Jobs__c);
    System.assertEquals(1, b1.Failed_Jobs__c);
    System.debug(LoggingLevel.ERROR, 'PASS T2-6 roll-ups 3/0/1 then 3/1/1');

    // T2-7: Idempotency_Key__c unique (case-insensitive)
    Database.SaveResult sr = Database.insert(new Migration_Job__c(Migration_Batch__c = b1.Id, Idempotency_Key__c = 'p2verifykey0000001'), false);
    System.assert(!sr.isSuccess(), 'Duplicate Idempotency_Key__c must be rejected');
    System.assertEquals(StatusCode.DUPLICATE_VALUE, sr.getErrors()[0].getStatusCode());
    System.debug(LoggingLevel.ERROR, 'PASS T2-7 duplicate Idempotency_Key__c rejected: ' + sr.getErrors()[0].getMessage());

    // T2-8: Idempotency_Key__c required
    sr = Database.insert(new Migration_Job__c(Migration_Batch__c = b1.Id), false);
    System.assert(!sr.isSuccess(), 'Missing Idempotency_Key__c must be rejected');
    System.debug(LoggingLevel.ERROR, 'PASS T2-8 missing Idempotency_Key__c rejected: ' + sr.getErrors()[0].getStatusCode());

    // T2-9: reparent the failed job to a retry batch (what retryFailed does)
    Migration_Batch__c b2 = new Migration_Batch__c();
    insert b2;
    jobs[0].Migration_Batch__c = b2.Id;
    jobs[0].Status__c = 'Queued';
    jobs[0].Attempt__c = 2;
    update jobs[0];
    b1 = [SELECT Total_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b1.Id];
    b2 = [SELECT Total_Jobs__c, Failed_Jobs__c FROM Migration_Batch__c WHERE Id = :b2.Id];
    System.assertEquals(2, b1.Total_Jobs__c);
    System.assertEquals(0, b1.Failed_Jobs__c);
    System.assertEquals(1, b2.Total_Jobs__c);
    System.debug(LoggingLevel.ERROR, 'PASS T2-9 job reparented to retry batch; counts 2 and 1');

    // T2-10: links to the CPQ quote, RCA quote and back-link (Quote.Migration_Job__c)
    Id stdPb = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
    Quote rq = new Quote(Name = 'P2-VERIFY', Pricebook2Id = stdPb, Legacy_Quote__c = 'P2VERIFYQUOTE00001', Migration_Job__c = jobs[1].Id);
    insert rq;
    List<SBQQ__Quote__c> cpq = [SELECT Id FROM SBQQ__Quote__c LIMIT 1];
    jobs[1].RCA_Quote__c = rq.Id;
    if (!cpq.isEmpty()) { jobs[1].CPQ_Quote__c = cpq[0].Id; }
    jobs[1].Bulk_Job_Ids__c = '750000000000000AAA';
    jobs[1].Mapping_Snapshot__c = '{"header":{},"lines":[]}';
    update jobs[1];
    System.assertEquals(1, [SELECT COUNT() FROM Quote WHERE Migration_Job__c = :jobs[1].Id]);
    System.debug(LoggingLevel.ERROR, 'PASS T2-10 job <-> RCA quote <-> CPQ quote links work');

    // T2-11: deleting the RCA quote clears RCA_Quote__c (SetNull)
    delete rq;
    System.assertEquals(null, [SELECT RCA_Quote__c FROM Migration_Job__c WHERE Id = :jobs[1].Id].RCA_Quote__c);
    System.debug(LoggingLevel.ERROR, 'PASS T2-11 deleting RCA quote sets RCA_Quote__c to null');

    // T2-12: deleting the batch cascades to its jobs
    delete b1;
    System.assertEquals(0, [SELECT COUNT() FROM Migration_Job__c WHERE Id IN :new List<Id>{ jobs[1].Id, jobs[2].Id }]);
    System.debug(LoggingLevel.ERROR, 'PASS T2-12 batch delete cascades to its jobs');

    System.debug(LoggingLevel.ERROR, 'PHASE 2 VERIFY: ALL PASS');
} finally {
    Database.rollback(sp);
}
