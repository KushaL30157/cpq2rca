// Phase 31: seed the CPQ MDQ / ramp quotes behind fixtures M01-M07 (D-114 style: priced by the CPQ calculator, then
// ordered / redated / activated / contracted by phase23_advance.apex via scripts/phase23/seed_contracts.py).
// Account "MIGTEST Phase 23", label "MIGTEST P23 Mxx ...". Idempotent: an existing fixture quote is left alone.
//   sf apex run --file scripts/apex/phase31_seed_mdq.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String PREFIX = 'MIGTEST P23 ';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Database.DMLOptions dml = new Database.DMLOptions();
dml.DuplicateRuleHeader.allowSave = true;
Account acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 23' LIMIT 1];
Contact con = [SELECT Id FROM Contact WHERE AccountId = :acc.Id LIMIT 1];
String openStage;
for (Schema.PicklistEntry e : Opportunity.StageName.getDescribe().getPicklistValues()) {
    if (e.isActive() && openStage == null && !e.getValue().startsWith('Closed')) { openStage = e.getValue(); }
}
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
        AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND IsActive = true
        AND Product2.ProductCode IN ('MIG20-CPQ-MDQ', 'MIG20-CPQ-PARENT', 'MIG20-CPQ-SIBLING', 'P-CPQ-SUB', 'P-CPQ-ONE')]) {
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(5, pbe.size(), 'Missing CPQ price book entries');
Id dimension = [SELECT Id FROM SBQQ__Dimension__c WHERE SBQQ__Product__r.ProductCode = 'MIG20-CPQ-MDQ' AND SBQQ__Type__c = 'Year' LIMIT 1].Id;
Map<String, Id> option = new Map<String, Id>();
for (SBQQ__ProductOption__c o : [SELECT Id, SBQQ__OptionalSKU__r.ProductCode FROM SBQQ__ProductOption__c
        WHERE SBQQ__ConfiguredSKU__r.ProductCode = 'MIG20-CPQ-PARENT']) {
    option.put(o.SBQQ__OptionalSKU__r.ProductCode, o.Id);
}

Date y25 = Date.newInstance(2025, 1, 1);
// fixture -> quote term in months
Map<String, Integer> fixtures = new Map<String, Integer>{
    'M01 ANNUAL-MDQ' => 36, 'M02 MDQ-DISCOUNT' => 36, 'M03 MDQ-MIXED' => 24, 'M04 TWO-SERIES' => 24,
    'M05 RAMPED-BUNDLE' => 24, 'M06 PARTIAL-SEGMENT' => 18, 'M07 MDQ-AMEND' => 24
};
Set<String> done = new Set<String>();
for (SBQQ__Quote__c q : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc.Id AND SBQQ__BillingName__c LIKE 'MIGTEST P23 M%']) {
    done.add(q.SBQQ__BillingName__c.removeStart(PREFIX));
}
Map<String, Opportunity> opps = new Map<String, Opportunity>();
for (String k : fixtures.keySet()) {
    if (!done.contains(k)) {
        opps.put(k, new Opportunity(Name = PREFIX + k, AccountId = acc.Id, StageName = openStage, CloseDate = y25, Pricebook2Id = book));
    }
}
Database.insert(opps.values(), dml);
Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String k : opps.keySet()) {
    quotes.put(k, new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = true, SBQQ__Account__c = acc.Id,
        SBQQ__Opportunity2__c = opps.get(k).Id, SBQQ__PrimaryContact__c = con.Id, SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book,
        CurrencyIsoCode = 'USD', SBQQ__StartDate__c = y25, SBQQ__SubscriptionTerm__c = fixtures.get(k),
        SBQQ__ExpirationDate__c = y25.addMonths(1), SBQQ__BillingName__c = PREFIX + k));
}
insert quotes.values();

List<SBQQ__QuoteLine__c> top = new List<SBQQ__QuoteLine__c>();
Map<String, SBQQ__QuoteLine__c> parents = new Map<String, SBQQ__QuoteLine__c>();
for (String k : quotes.keySet()) {
    Id q = quotes.get(k).Id;
    if (k == 'M01 ANNUAL-MDQ') {
        top.add(mdq(q, 1, 1, 10, 'M01-A', y25, 12, 100));
        top.add(mdq(q, 1, 2, 15, 'M01-A', y25.addYears(1), 12, 110));
        top.add(mdq(q, 1, 3, 20, 'M01-A', y25.addYears(2), 12, 120));
    }
    if (k == 'M02 MDQ-DISCOUNT') {
        top.add(mdq(q, 1, 1, 10, 'M02-A', y25, 12, null));
        SBQQ__QuoteLine__c y2 = mdq(q, 1, 2, 10, 'M02-A', y25.addYears(1), 12, null);
        y2.SBQQ__Discount__c = 10;
        top.add(y2);
        top.add(mdq(q, 1, 3, 10, 'M02-A', y25.addYears(2), 12, null));
    }
    if (k == 'M03 MDQ-MIXED') {
        top.add(mdq(q, 1, 1, 5, 'M03-A', y25, 12, null));
        top.add(mdq(q, 1, 2, 8, 'M03-A', y25.addYears(1), 12, null));
        top.add(flat(q, pbe.get('P-CPQ-SUB'), 3, 2, y25, 24));
        top.add(new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = pbe.get('P-CPQ-ONE').Product2Id,
            SBQQ__PricebookEntryId__c = pbe.get('P-CPQ-ONE').Id, SBQQ__Number__c = 3, SBQQ__Quantity__c = 1,
            SBQQ__ListPrice__c = 500, SBQQ__OriginalPrice__c = 500, SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'One-Time'));
    }
    if (k == 'M04 TWO-SERIES') {
        top.add(mdq(q, 1, 1, 4, 'M04-A', y25, 12, null));
        top.add(mdq(q, 1, 2, 6, 'M04-A', y25.addYears(1), 12, null));
        top.add(mdq(q, 2, 1, 7, 'M04-B', y25, 12, null));
        top.add(mdq(q, 2, 2, 9, 'M04-B', y25.addYears(1), 12, null));
    }
    if (k == 'M06 PARTIAL-SEGMENT') {     // 18-month term: the second segment is only 6 months
        top.add(mdq(q, 1, 1, 4, 'M06-A', y25, 12, null));
        top.add(mdq(q, 1, 2, 4, 'M06-A', y25.addYears(1), 6, null));
    }
    if (k == 'M07 MDQ-AMEND') {
        top.add(mdq(q, 1, 1, 6, 'M07-A', y25, 12, null));
        top.add(mdq(q, 1, 2, 6, 'M07-A', y25.addYears(1), 12, null));
    }
    if (k == 'M05 RAMPED-BUNDLE') {       // Phase 20 shape: annual parent (24 months), MDQ child, flat sibling
        SBQQ__QuoteLine__c p = flat(q, pbe.get('MIG20-CPQ-PARENT'), 1, 1, y25, 24);
        p.SBQQ__Bundle__c = true;
        parents.put(k, p);
    }
}
insert top;
insert parents.values();
if (parents.containsKey('M05 RAMPED-BUNDLE')) {
    SBQQ__QuoteLine__c p = parents.get('M05 RAMPED-BUNDLE');
    List<SBQQ__QuoteLine__c> children = new List<SBQQ__QuoteLine__c>{
        optionLine(mdq(p.SBQQ__Quote__c, 2, 1, 2, 'M05-A', y25, 12, null), p.Id, option.get('MIG20-CPQ-MDQ')),
        optionLine(mdq(p.SBQQ__Quote__c, 2, 2, 3, 'M05-A', y25.addYears(1), 12, null), p.Id, option.get('MIG20-CPQ-MDQ')),
        optionLine(flat(p.SBQQ__Quote__c, pbe.get('MIG20-CPQ-SIBLING'), 1, 3, y25, 24), p.Id, option.get('MIG20-CPQ-SIBLING'))
    };
    insert children;
}
for (String k : quotes.keySet()) { System.debug(LoggingLevel.ERROR, 'P31 SEED ' + k + ' quote=' + quotes.get(k).Id); }
System.debug(LoggingLevel.ERROR, 'P31 SEED created=' + quotes.size() + ' skipped=' + done.size() + ' (CPQ calculation runs asynchronously)');

// One MDQ segment row (Year dimension). price != null: a custom per-year price (CPQ special price).
SBQQ__QuoteLine__c mdq(Id q, Integer num, Integer index, Decimal qty, String key, Date start, Integer months, Decimal price) {
    PricebookEntry e = pbe.get('MIG20-CPQ-MDQ');
    SBQQ__QuoteLine__c l = new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance',
        SBQQ__BillingFrequency__c = 'Annual', SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List',
        SBQQ__DefaultSubscriptionTerm__c = 12, SBQQ__SubscriptionTerm__c = months, SBQQ__StartDate__c = start,
        SBQQ__EndDate__c = start.addMonths(months).addDays(-1), SBQQ__Dimension__c = dimension, SBQQ__SegmentKey__c = key,
        SBQQ__SegmentIndex__c = index, SBQQ__SegmentLabel__c = 'Year ' + index);
    if (price != null && price != e.UnitPrice) {
        l.SBQQ__SpecialPrice__c = price;
        l.SBQQ__SpecialPriceType__c = 'Custom';
    }
    return l;
}
SBQQ__QuoteLine__c flat(Id q, PricebookEntry e, Decimal qty, Integer num, Date start, Integer months) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance',
        SBQQ__BillingFrequency__c = 'Annual', SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List',
        SBQQ__DefaultSubscriptionTerm__c = 12, SBQQ__SubscriptionTerm__c = months, SBQQ__StartDate__c = start,
        SBQQ__EndDate__c = start.addMonths(months).addDays(-1));
}
SBQQ__QuoteLine__c optionLine(SBQQ__QuoteLine__c line, Id parent, Id opt) {
    line.SBQQ__RequiredBy__c = parent;
    line.SBQQ__ProductOption__c = opt;
    line.SBQQ__OptionLevel__c = 1;
    line.SBQQ__OptionType__c = 'Component';           // MIG20 options are 'Component' (Phase 42)
    line.SBQQ__Bundled__c = false;
    return line;
}
