// Phase 33: fresh CPQ contract fixtures for the "pin the CPQ net total" proof. Migrated contracts can't be re-run (D-132),
// so these are new copies of the K07 / K08 / K09 / K10 / K14 shapes, plus a one-month February amendment (K20).
// Same account, prefix and flow as phase23_seed_quotes.apex: phase23_advance.apex orders / activates / contracts them and
// phase33_changes.apex amends them. Idempotent: an existing fixture quote is left alone.
//   sf apex run --file scripts/apex/phase33_seed_quotes.apex --target-org cpq2rca
//   python scripts/phase23/seed_contracts.py --changes phase33_changes.apex
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String PREFIX = 'MIGTEST P23 ';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Database.DMLOptions dml = new Database.DMLOptions();
dml.DuplicateRuleHeader.allowSave = true;
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 23' LIMIT 1].Id;
Id contact = [SELECT Id FROM Contact WHERE AccountId = :acc LIMIT 1].Id;
String openStage;
for (Schema.PicklistEntry e : Opportunity.StageName.getDescribe().getPicklistValues()) {
    if (e.isActive() && openStage == null && !e.getValue().startsWith('Closed')) { openStage = e.getValue(); }
}
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
        AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND IsActive = true AND Product2.ProductCode IN ('P-CPQ-SUB', 'P-CPQ-ONE')]) {
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(2, pbe.size(), 'Missing CPQ price book entries; run phase23_catalog.apex');

// Fixture -> start date (12-month contracts). Changes: see phase33_changes.apex.
Date y26 = Date.newInstance(2026, 1, 1);
Map<String, Date> fixtures = new Map<String, Date>{
    'K15 PIN-UP' => y26, 'K16 PIN-DOWN' => y26, 'K17 PIN-NEW' => y26, 'K18 PIN-CANCEL' => y26, 'K19 PIN-MULTI' => y26,
    'K20 PIN-FEB' => Date.newInstance(2025, 3, 1),    // ended 2026-02-28: CPQ can't amend an ended contract, left un-amended
    'K23 PIN-FEB' => Date.newInstance(2026, 3, 1),    // ends 2027-02-28; amended from 2027-02-01 = one month of 28 days
    // contracts whose amendment quote is left Draft (not ordered) for QUOTE migration testing: "MIGTEST P33 Kxx ... AMEND-Q"
    'K21 QAMEND-UP' => y26, 'K22 QAMEND-MIX' => y26
};
Set<String> done = new Set<String>();
for (SBQQ__Quote__c q : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc AND SBQQ__BillingName__c LIKE 'MIGTEST P23 K%']) {
    done.add(q.SBQQ__BillingName__c.removeStart(PREFIX));
}
Map<String, Opportunity> opps = new Map<String, Opportunity>();
for (String k : fixtures.keySet()) {
    if (done.contains(k)) { continue; }
    opps.put(k, new Opportunity(Name = PREFIX + k, AccountId = acc, StageName = openStage, CloseDate = fixtures.get(k), Pricebook2Id = book));
}
Database.insert(opps.values(), dml);
Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String k : opps.keySet()) {
    Date start = fixtures.get(k);
    quotes.put(k, new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = true,
        SBQQ__Account__c = acc, SBQQ__Opportunity2__c = opps.get(k).Id, SBQQ__PrimaryContact__c = contact,
        SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD',
        SBQQ__StartDate__c = start, SBQQ__SubscriptionTerm__c = 12, SBQQ__ExpirationDate__c = start.addMonths(1),
        SBQQ__PaymentTerms__c = 'Net 30', SBQQ__BillingName__c = PREFIX + k));
}
insert quotes.values();
List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
for (String k : quotes.keySet()) {
    Id q = quotes.get(k).Id;
    Date start = fixtures.get(k);
    Decimal qty = (k == 'K17 PIN-NEW' || k == 'K18 PIN-CANCEL') ? 5 : 10;
    lines.add(sub(q, pbe.get('P-CPQ-SUB'), qty, 1, start));
    if (k == 'K18 PIN-CANCEL') { lines.add(one(q, pbe.get('P-CPQ-ONE'), 1, 2)); }
}
insert lines;

// Plain Draft quotes for QUOTE migration testing (prefix "MIGTEST P33 ", so phase23_advance.apex never orders them).
final String QPREFIX = 'MIGTEST P33 ';
Map<String, Date> plain = new Map<String, Date>{ 'Q01 ANNUAL' => y26, 'Q02 MIXED' => y26, 'Q03 ONETIME' => y26 };
Set<String> qdone = new Set<String>();
for (SBQQ__Quote__c q : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc AND SBQQ__BillingName__c LIKE 'MIGTEST P33 Q%']) {
    qdone.add(q.SBQQ__BillingName__c.removeStart(QPREFIX));
}
Map<String, Opportunity> qopps = new Map<String, Opportunity>();
for (String k : plain.keySet()) {
    if (!qdone.contains(k)) { qopps.put(k, new Opportunity(Name = QPREFIX + k, AccountId = acc, StageName = openStage, CloseDate = plain.get(k), Pricebook2Id = book)); }
}
Database.insert(qopps.values(), dml);
Map<String, SBQQ__Quote__c> qquotes = new Map<String, SBQQ__Quote__c>();
for (String k : qopps.keySet()) {
    Date start = plain.get(k);
    qquotes.put(k, new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = true,
        SBQQ__Account__c = acc, SBQQ__Opportunity2__c = qopps.get(k).Id, SBQQ__PrimaryContact__c = contact,
        SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD',
        SBQQ__StartDate__c = start, SBQQ__SubscriptionTerm__c = 12, SBQQ__ExpirationDate__c = Date.newInstance(2027, 12, 31),
        SBQQ__PaymentTerms__c = 'Net 30', SBQQ__BillingName__c = QPREFIX + k));
}
insert qquotes.values();
List<SBQQ__QuoteLine__c> qlines = new List<SBQQ__QuoteLine__c>();
for (String k : qquotes.keySet()) {
    Id q = qquotes.get(k).Id;
    if (k == 'Q01 ANNUAL') { qlines.add(sub(q, pbe.get('P-CPQ-SUB'), 10, 1, plain.get(k))); }
    if (k == 'Q02 MIXED') { qlines.add(sub(q, pbe.get('P-CPQ-SUB'), 5, 1, plain.get(k))); qlines.add(one(q, pbe.get('P-CPQ-ONE'), 1, 2)); }
    if (k == 'Q03 ONETIME') { qlines.add(one(q, pbe.get('P-CPQ-ONE'), 2, 1)); }
}
insert qlines;
for (String k : qquotes.keySet()) { System.debug(LoggingLevel.ERROR, 'P33 SEED ' + k + ' quote=' + qquotes.get(k).Id); }
for (String k : quotes.keySet()) { System.debug(LoggingLevel.ERROR, 'P33 SEED ' + k + ' quote=' + quotes.get(k).Id); }
System.debug(LoggingLevel.ERROR, 'P33 SEED created=' + quotes.size() + ' skipped=' + (fixtures.size() - quotes.size()));

SBQQ__QuoteLine__c sub(Id q, PricebookEntry e, Decimal qty, Integer num, Date start) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice,
        SBQQ__OriginalPrice__c = e.UnitPrice, SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'Recurring',
        SBQQ__BillingType__c = 'Advance', SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List',
        SBQQ__DefaultSubscriptionTerm__c = 12, SBQQ__SubscriptionTerm__c = 12, SBQQ__StartDate__c = start,
        SBQQ__EndDate__c = start.addMonths(12).addDays(-1));
}
SBQQ__QuoteLine__c one(Id q, PricebookEntry e, Decimal qty, Integer num) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'One-Time');
}
