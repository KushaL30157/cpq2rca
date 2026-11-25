// Phase 4: (re)create the CPQ test quotes Q1-Q5 (spec section 10; DECISIONS D-27, D-28).
// CPQ triggers stay ON, so the CPQ calculator prices the lines asynchronously after this transaction.
// Run phase4_post_calc.apex once the quotes are calculated (SBQQ__Uncalculated__c = false).
//   sf apex run --file scripts/apex/phase4_seed_quotes.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');

Account acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Account' LIMIT 1];
Opportunity opp = [SELECT Id FROM Opportunity WHERE AccountId = :acc.Id ORDER BY CreatedDate LIMIT 1];
Contact con = [SELECT Id FROM Contact WHERE AccountId = :acc.Id AND LastName = 'MIGTEST Contact' LIMIT 1];
Id stdPb = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Map<String, Product2> p = new Map<String, Product2>();
for (Product2 x : [SELECT Id, ProductCode, SBQQ__SubscriptionTerm__c FROM Product2 WHERE ProductCode IN ('P-CPQ-SUB','P-CPQ-ONE','P-CPQ-UNMAPPED')]) { p.put(x.ProductCode, x); }
Map<Id, PricebookEntry> pbe = new Map<Id, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :stdPb AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND Product2Id IN :new List<Id>{ p.get('P-CPQ-SUB').Id, p.get('P-CPQ-ONE').Id, p.get('P-CPQ-UNMAPPED').Id }]) { pbe.put(e.Product2Id, e); }

// ---------- Reset: remove earlier MIGTEST quotes, plus any RCA quotes and jobs created from them ----------
List<SBQQ__Quote__c> old = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc.Id];
if (!old.isEmpty()) {
    Set<String> keys = new Set<String>();
    for (SBQQ__Quote__c q : old) { keys.add(String.valueOf(q.Id)); }
    delete [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :keys];
    delete [SELECT Id FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys];
    SBQQ.TriggerControl.disable();   // removing test quotes must not run CPQ side effects
    try { delete old; } finally { SBQQ.TriggerControl.enable(); }
}

// ---------- Quotes ----------
SBQQ__Quote__c base = new SBQQ__Quote__c(
    SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = false,
    SBQQ__Account__c = acc.Id, SBQQ__Opportunity2__c = opp.Id, SBQQ__PrimaryContact__c = con.Id,
    SBQQ__PricebookId__c = stdPb, SBQQ__PriceBook__c = stdPb, CurrencyIsoCode = 'USD',
    SBQQ__StartDate__c = Date.newInstance(2026, 12, 1), SBQQ__SubscriptionTerm__c = 12,
    SBQQ__ExpirationDate__c = Date.newInstance(2026, 12, 31), SBQQ__PaymentTerms__c = 'Net 30',
    SBQQ__BillingStreet__c = '1 Migration Way', SBQQ__BillingCity__c = 'Pune', SBQQ__BillingState__c = 'Maharashtra', SBQQ__BillingPostalCode__c = '411001', SBQQ__BillingCountry__c = 'India',
    SBQQ__ShippingName__c = 'MIGTEST Shipping', SBQQ__ShippingStreet__c = '2 Shipping Lane', SBQQ__ShippingCity__c = 'Mumbai', SBQQ__ShippingState__c = 'Maharashtra', SBQQ__ShippingPostalCode__c = '400001', SBQQ__ShippingCountry__c = 'India');
Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String label : new List<String>{ 'Q1', 'Q2', 'Q3', 'Q4', 'Q5' }) {
    SBQQ__Quote__c q = base.clone(false, true);
    q.SBQQ__BillingName__c = 'MIGTEST ' + label;   // D-28 marker; survives into RCA Quote.BillingName
    quotes.put(label, q);
}
insert quotes.values();

// ---------- Lines ----------
List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
// newSub(quote, product, pbes, qty, discount, segmentIndex, segmentLabel, start, end, lineNumber)

// Q1: valid. Subscription qty 5 at 10 % discount, plus one-time qty 1
lines.add(newSub(quotes.get('Q1').Id, p.get('P-CPQ-SUB'), pbe, 5, 10, null, null, null, null, 1));
lines.add(newOne(quotes.get('Q1').Id, p.get('P-CPQ-ONE'), pbe, 1, 2));
// Q2: one mappable line, plus the unmapped product
lines.add(newSub(quotes.get('Q2').Id, p.get('P-CPQ-SUB'), pbe, 1, null, null, null, null, null, 1));
lines.add(newOne(quotes.get('Q2').Id, p.get('P-CPQ-UNMAPPED'), pbe, 2, 2));
// Q3: one-time line; Ordered = true is set after calculation (post-calc)
lines.add(newOne(quotes.get('Q3').Id, p.get('P-CPQ-ONE'), pbe, 1, 1));
// Q4: multi-segment (MDQ-style) subscription
lines.add(newSub(quotes.get('Q4').Id, p.get('P-CPQ-SUB'), pbe, 1, null, 1, 'Year 1', Date.newInstance(2026, 12, 1), Date.newInstance(2027, 11, 30), 1));
lines.add(newSub(quotes.get('Q4').Id, p.get('P-CPQ-SUB'), pbe, 1, null, 2, 'Year 2', Date.newInstance(2027, 12, 1), Date.newInstance(2028, 11, 30), 2));
// Q5: valid in CPQ; qty 13 trips MIGTEST_Reject_Qty_13 during the RCA load (compensation test)
lines.add(newSub(quotes.get('Q5').Id, p.get('P-CPQ-SUB'), pbe, 13, null, null, null, null, null, 1));
lines.add(newOne(quotes.get('Q5').Id, p.get('P-CPQ-ONE'), pbe, 1, 2));
insert lines;

for (String k : quotes.keySet()) { System.debug(LoggingLevel.ERROR, 'SEED ' + k + ' = ' + quotes.get(k).Id); }
System.debug(LoggingLevel.ERROR, 'SEED lines inserted = ' + lines.size());
System.debug(LoggingLevel.ERROR, 'PHASE 4 QUOTE SEED: DONE (CPQ calculation runs asynchronously)');

SBQQ__QuoteLine__c newSub(Id quoteId, Product2 prod, Map<Id, PricebookEntry> pbes, Decimal qty, Decimal disc,
                          Integer segIdx, String segLabel, Date startD, Date endD, Integer num) {
    PricebookEntry e = pbes.get(prod.Id);
    SBQQ__QuoteLine__c x = new SBQQ__QuoteLine__c(
        SBQQ__Quote__c = quoteId, SBQQ__Product__c = prod.Id, SBQQ__PricebookEntryId__c = e.Id, SBQQ__Number__c = num,
        SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice, SBQQ__Discount__c = disc,
        SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance', SBQQ__BillingFrequency__c = 'Annual',
        SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List',
        SBQQ__DefaultSubscriptionTerm__c = 12, SBQQ__SubscriptionTerm__c = 12, SBQQ__PricingMethod__c = 'List');
    if (segIdx != null) {
        x.SBQQ__SegmentIndex__c = segIdx; x.SBQQ__SegmentLabel__c = segLabel; x.SBQQ__SegmentKey__c = 'MIGTEST-Q4-SEG';
        x.SBQQ__StartDate__c = startD; x.SBQQ__EndDate__c = endD;
    }
    return x;
}
SBQQ__QuoteLine__c newOne(Id quoteId, Product2 prod, Map<Id, PricebookEntry> pbes, Decimal qty, Integer num) {
    PricebookEntry e = pbes.get(prod.Id);
    return new SBQQ__QuoteLine__c(
        SBQQ__Quote__c = quoteId, SBQQ__Product__c = prod.Id, SBQQ__PricebookEntryId__c = e.Id, SBQQ__Number__c = num,
        SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__ChargeType__c = 'One-Time', SBQQ__PricingMethod__c = 'List');
}
