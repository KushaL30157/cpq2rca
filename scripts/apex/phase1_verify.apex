// Phase 1 verification. Run with:
//   sf apex run --file scripts/apex/phase1_verify.apex --target-org cpq2rca
// Everything runs inside a savepoint and is rolled back, so no data is left behind.
// Each check writes "PASS ..." to the debug log. Any failure throws and the run fails.
Savepoint sp = Database.setSavepoint();
try {
    Id stdPb = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;

    // T1-4: external-id uniqueness on Quote.Legacy_Quote__c
    Quote q1 = new Quote(Name = 'P1-VERIFY-1', Pricebook2Id = stdPb, Legacy_Quote__c = 'P1VERIFYDUP0000001');
    insert q1;
    System.assertEquals(false, [SELECT IsMigrated__c FROM Quote WHERE Id = :q1.Id].IsMigrated__c, 'IsMigrated__c must default to false');
    System.debug(LoggingLevel.ERROR, 'PASS T1-5 IsMigrated__c defaults to false');

    Quote q2 = new Quote(Name = 'P1-VERIFY-2', Pricebook2Id = stdPb, Legacy_Quote__c = 'p1verifydup0000001'); // differs only in case
    Database.SaveResult sr = Database.insert(q2, false);
    System.assert(!sr.isSuccess(), 'Second quote with same Legacy_Quote__c (different case) must fail');
    System.assertEquals(StatusCode.DUPLICATE_VALUE, sr.getErrors()[0].getStatusCode());
    System.debug(LoggingLevel.ERROR, 'PASS T1-4 Quote duplicate Legacy_Quote__c rejected (case-insensitive): ' + sr.getErrors()[0].getMessage());

    // T1-6: the other Quote fields accept values
    q1.Payment_Term__c = 'Due on receipt';
    q1.Adjustment__c = -125.50;
    q1.IsMigrated__c = true;
    update q1;
    Quote q1r = [SELECT Payment_Term__c, Adjustment__c, IsMigrated__c FROM Quote WHERE Id = :q1.Id];
    System.assertEquals('Due on receipt', q1r.Payment_Term__c);
    System.assertEquals(-125.50, q1r.Adjustment__c);
    System.assertEquals(true, q1r.IsMigrated__c);
    System.debug(LoggingLevel.ERROR, 'PASS T1-6 Payment_Term__c / Adjustment__c / IsMigrated__c writable');

    // T1-7: Product2 self-lookup
    Product2 cpqP = new Product2(Name = 'P1-VERIFY-CPQ');
    insert cpqP;
    Product2 rcaP = new Product2(Name = 'P1-VERIFY-RCA', Legacy_CPQ_Product__c = cpqP.Id);
    insert rcaP;
    System.assertEquals(1, [SELECT COUNT() FROM Product2 WHERE Legacy_CPQ_Product__c = :cpqP.Id]);
    System.debug(LoggingLevel.ERROR, 'PASS T1-7 Product2.Legacy_CPQ_Product__c self-lookup works');

    System.debug(LoggingLevel.ERROR, 'PHASE 1 VERIFY: ALL PASS');
} finally {
    Database.rollback(sp);
}
