// Phase 4 verification (T4-2 to T4-7). Read-only, except T4-7, which runs inside a savepoint and is rolled back.
//   sf apex run --file scripts/apex/phase4_verify.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');

Map<String, SBQQ__Quote__c> q = new Map<String, SBQQ__Quote__c>();
for (SBQQ__Quote__c x : [SELECT Id, Name, SBQQ__BillingName__c, SBQQ__Type__c, SBQQ__Ordered__c, SBQQ__Uncalculated__c, SBQQ__NetAmount__c, CurrencyIsoCode,
                                (SELECT Id, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c, SBQQ__Discount__c, SBQQ__NetPrice__c, SBQQ__NetTotal__c,
                                        SBQQ__SegmentIndex__c, SBQQ__RequiredBy__c, SBQQ__Bundle__c FROM SBQQ__LineItems__r ORDER BY SBQQ__Number__c, SBQQ__SegmentIndex__c NULLS FIRST)
                         FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Account']) {
    q.put(x.SBQQ__BillingName__c.replace('MIGTEST ', ''), x);
}

// T4-2: shape
System.assertEquals(new Set<String>{ 'Q1', 'Q2', 'Q3', 'Q4', 'Q5' }, q.keySet(), 'Exactly Q1-Q5 expected');
Map<String, Integer> lineCount = new Map<String, Integer>{ 'Q1' => 2, 'Q2' => 2, 'Q3' => 1, 'Q4' => 2, 'Q5' => 2 };
for (String k : q.keySet()) {
    System.assertEquals('Quote', q.get(k).SBQQ__Type__c, k + ' type');
    System.assertEquals(k == 'Q3', q.get(k).SBQQ__Ordered__c, k + ' ordered');
    System.assertEquals(lineCount.get(k), q.get(k).SBQQ__LineItems__r.size(), k + ' line count');
    System.assertEquals('USD', q.get(k).CurrencyIsoCode, k + ' currency');
}
System.assertEquals(1, q.get('Q4').SBQQ__LineItems__r[0].SBQQ__SegmentIndex__c);
System.assertEquals(2, q.get('Q4').SBQQ__LineItems__r[1].SBQQ__SegmentIndex__c);
System.debug(LoggingLevel.ERROR, 'PASS T4-2 Q1-Q5 exist with expected type / ordered / lines / segments');

// T4-3: the CPQ calculator priced every line
for (String k : q.keySet()) {
    System.assert(!q.get(k).SBQQ__Uncalculated__c, k + ' still uncalculated');
    for (SBQQ__QuoteLine__c l : q.get(k).SBQQ__LineItems__r) { System.assertNotEquals(null, l.SBQQ__NetPrice__c, k + ' line without NetPrice'); }
}
SBQQ__QuoteLine__c q1l1 = q.get('Q1').SBQQ__LineItems__r[0], q1l2 = q.get('Q1').SBQQ__LineItems__r[1];
System.assertEquals(5, q1l1.SBQQ__Quantity__c);  System.assertEquals(10, q1l1.SBQQ__Discount__c);
System.assertEquals(90, q1l1.SBQQ__NetPrice__c);  System.assertEquals(450, q1l1.SBQQ__NetTotal__c);
System.assertEquals(500, q1l2.SBQQ__NetTotal__c);
System.assertEquals(950, q.get('Q1').SBQQ__NetAmount__c);
System.assertEquals(13, q.get('Q5').SBQQ__LineItems__r[0].SBQQ__Quantity__c);
System.debug(LoggingLevel.ERROR, 'PASS T4-3 CPQ pricing: Q1 L1 net 90 x5 = 450, L2 500, total 950; all lines priced');

// T4-4: Q3 created no Order
System.assertEquals(0, [SELECT COUNT() FROM Order WHERE SBQQ__Quote__c = :q.get('Q3').Id]);
System.debug(LoggingLevel.ERROR, 'PASS T4-4 Q3 ordered flag set without a real Order');

// T4-5: mapping prerequisites (spec 6.1 + D-2/D-3/D-7)
Map<String, Product2> p = new Map<String, Product2>();
for (Product2 x : [SELECT Id, Name, ProductCode, Legacy_CPQ_Product__c, Legacy_CPQ_Product__r.ProductCode FROM Product2 WHERE ProductCode LIKE 'P-CPQ-%' OR ProductCode LIKE 'P-RCA-%']) { p.put(x.ProductCode, x); }
Id stdPb = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
for (String rca : new List<String>{ 'P-RCA-SUB', 'P-RCA-ONE' }) {
    Product2 r = p.get(rca);
    System.assertEquals(rca.replace('RCA', 'CPQ'), r.Legacy_CPQ_Product__r.ProductCode, rca + ' legacy link');
    List<ProductSellingModelOption> defs = [SELECT ProductSellingModelId, ProductSellingModel.SellingModelType FROM ProductSellingModelOption WHERE Product2Id = :r.Id AND IsDefault = true];
    System.assertEquals(1, defs.size(), rca + ' needs exactly 1 default PSMO');
    System.assertEquals(rca == 'P-RCA-SUB' ? 'TermDefined' : 'OneTime', defs[0].ProductSellingModel.SellingModelType, rca + ' selling model type');
    System.assertEquals(1, [SELECT COUNT() FROM PricebookEntry WHERE Product2Id = :r.Id AND Pricebook2Id = :stdPb AND CurrencyIsoCode = 'USD' AND IsActive = true AND ProductSellingModelId = :defs[0].ProductSellingModelId], rca + ' PBE for default PSM');
}
System.assertEquals(0, [SELECT COUNT() FROM Product2 WHERE Legacy_CPQ_Product__c = :p.get('P-CPQ-UNMAPPED').Id], 'UNMAPPED must have no RCA mapping');
System.assertEquals(1, [SELECT COUNT() FROM Product2 WHERE Name = 'P-CPQ-UNMAPPED'], 'UNMAPPED must have no name twin');
System.debug(LoggingLevel.ERROR, 'PASS T4-5 RCA mapping prerequisites (legacy link, 1 default PSMO, PBE per PSM; UNMAPPED unmatched)');

// T4-6: SF-side eligibility preview (spec section 2)
Map<String, String> expected = new Map<String, String>{ 'Q1' => 'ELIGIBLE', 'Q2' => 'ELIGIBLE', 'Q3' => 'ALREADY_ORDERED', 'Q4' => 'MULTI_YEAR', 'Q5' => 'ELIGIBLE' };
for (String k : q.keySet()) {
    SBQQ__Quote__c x = q.get(k);
    String verdict = 'ELIGIBLE';
    if (x.SBQQ__Type__c != 'Quote') { verdict = 'NOT_ELIGIBLE_TYPE'; }
    else if (x.SBQQ__Ordered__c) { verdict = 'ALREADY_ORDERED'; }
    else if (x.SBQQ__LineItems__r.isEmpty()) { verdict = 'NO_LINES'; }
    else {
        for (SBQQ__QuoteLine__c l : x.SBQQ__LineItems__r) {
            if (l.SBQQ__SegmentIndex__c != null && l.SBQQ__SegmentIndex__c > 1) { verdict = 'MULTI_YEAR'; }
            if (l.SBQQ__RequiredBy__c != null || l.SBQQ__Bundle__c) { verdict = 'HAS_BUNDLE'; }
        }
    }
    System.assertEquals(expected.get(k), verdict, k + ' eligibility');
}
System.debug(LoggingLevel.ERROR, 'PASS T4-6 eligibility preview: Q1/Q2/Q5 eligible, Q3 ALREADY_ORDERED, Q4 MULTI_YEAR');

// T4-7: the scoped Q5 validation rule (savepoint + rollback)
Savepoint sp = Database.setSavepoint();
try {
    Opportunity opp = [SELECT Id FROM Opportunity WHERE Account.Name = 'MIGTEST Account' ORDER BY CreatedDate LIMIT 1];
    Quote rq = new Quote(Name = 'T4-7 VERIFY', OpportunityId = opp.Id, Pricebook2Id = stdPb, Legacy_Quote__c = 'T47VERIFYQUOTE0001');
    insert rq;
    PricebookEntry e = [SELECT Id, Product2Id, UnitPrice FROM PricebookEntry WHERE Product2.ProductCode = 'P-RCA-ONE' AND Pricebook2Id = :stdPb AND CurrencyIsoCode = 'USD' LIMIT 1];
    Database.SaveResult r13 = Database.insert(new QuoteLineItem(QuoteId = rq.Id, PricebookEntryId = e.Id, Product2Id = e.Product2Id, Quantity = 13, UnitPrice = e.UnitPrice, Legacy_Quote_Line__c = 'T47VERIFYLINE00013'), false);
    System.assert(!r13.isSuccess() && r13.getErrors()[0].getMessage().contains('MIGTEST'), 'qty 13 with a legacy key on a MIGTEST quote must be rejected');
    Database.SaveResult r12 = Database.insert(new QuoteLineItem(QuoteId = rq.Id, PricebookEntryId = e.Id, Product2Id = e.Product2Id, Quantity = 12, UnitPrice = e.UnitPrice, Legacy_Quote_Line__c = 'T47VERIFYLINE00012'), false);
    System.assert(r12.isSuccess(), 'qty 12 must be accepted: ' + (r12.isSuccess() ? '' : r12.getErrors()[0].getMessage()));
    Database.SaveResult rNoKey = Database.insert(new QuoteLineItem(QuoteId = rq.Id, PricebookEntryId = e.Id, Product2Id = e.Product2Id, Quantity = 13, UnitPrice = e.UnitPrice), false);
    System.assert(rNoKey.isSuccess(), 'qty 13 WITHOUT a legacy key must be accepted (rule is scoped)');
    System.debug(LoggingLevel.ERROR, 'PASS T4-7 MIGTEST_Reject_Qty_13: rejects qty 13 + legacy key ("' + r13.getErrors()[0].getMessage() + '"), accepts qty 12 and non-migrated lines');
} finally {
    Database.rollback(sp);
}
System.debug(LoggingLevel.ERROR, 'PHASE 4 VERIFY: ALL PASS');
