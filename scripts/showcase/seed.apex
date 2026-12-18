// Showcase catalog (docs/TEST-CASES.md): create the CPQ quotes behind every test case on account "MIGTEST Showcase".
// Idempotent: a case whose quote already exists is skipped. Run through scripts/showcase/seed.py, which then moves the
// contract cases through the CPQ lifecycle (advance.apex) and creates their amendments (changes.apex).
// Billing name says what happens to the quote (the label shown in the console is Migration_Test_Case__c):
//   'MIGTEST SC Q <id>' plain quote, left Draft            (quote cases)
//   'MIGTEST SC O <id>' ordered only, never contracted     (TQ-12)
//   'MIGTEST SC C <id>' ordered, activated and contracted  (contract cases and the base contracts of TQ-05/06/07/11)
// Contract labels come from the opportunity name ('MIGTEST SC <label>'), set by advance.apex once CPQ contracts it.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String ACCOUNT = 'MIGTEST Showcase';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Database.DMLOptions dml = new Database.DMLOptions();
dml.DuplicateRuleHeader.allowSave = true;
List<Account> accs = [SELECT Id FROM Account WHERE Name = :ACCOUNT LIMIT 1];
Account acc;
if (accs.isEmpty()) {
    acc = new Account(Name = ACCOUNT, BillingStreet = '1 Migration Way', BillingCity = 'Pune', BillingState = 'Maharashtra',
        BillingPostalCode = '411001', BillingCountry = 'India', ShippingStreet = '2 Shipping Lane', ShippingCity = 'Mumbai',
        ShippingState = 'Maharashtra', ShippingPostalCode = '400001', ShippingCountry = 'India');
    Database.insert(acc, dml);
} else {
    acc = accs[0];
}
List<Contact> cons = [SELECT Id FROM Contact WHERE AccountId = :acc.Id LIMIT 1];
Contact con = cons.isEmpty() ? null : cons[0];
if (con == null) {
    con = new Contact(AccountId = acc.Id, FirstName = 'Showcase', LastName = 'Buyer', Email = 'showcase.buyer@example.com');
    Database.insert(con, dml);
}
String openStage;
for (Schema.PicklistEntry e : Opportunity.StageName.getDescribe().getPicklistValues()) {
    if (e.isActive() && openStage == null && !e.getValue().startsWith('Closed')) { openStage = e.getValue(); }
}
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
        AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND IsActive = true AND Product2.ProductCode IN
        ('P-CPQ-SUB', 'P-CPQ-ONE', 'P-CPQ-UNMAPPED', 'MIG20-CPQ-MDQ', 'MIG20-CPQ-PARENT', 'MIG20-CPQ-SIBLING')]) {
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(6, pbe.size(), 'Missing CPQ price book entries (phase23_catalog.apex / phase31_catalog.apex)');
Id dimension = [SELECT Id FROM SBQQ__Dimension__c WHERE SBQQ__Product__r.ProductCode = 'MIG20-CPQ-MDQ' AND SBQQ__Type__c = 'Year' LIMIT 1].Id;
Map<String, Id> option = new Map<String, Id>();     // bundle MIG20-CPQ-PARENT: option product code -> option
for (SBQQ__ProductOption__c o : [SELECT Id, SBQQ__OptionalSKU__r.ProductCode FROM SBQQ__ProductOption__c
        WHERE SBQQ__ConfiguredSKU__r.ProductCode = 'MIG20-CPQ-PARENT']) {
    option.put(o.SBQQ__OptionalSKU__r.ProductCode, o.Id);
}

Date y25 = Date.newInstance(2025, 1, 1), y26 = Date.newInstance(2026, 1, 1), m26 = Date.newInstance(2026, 3, 1),
     y27 = Date.newInstance(2027, 1, 1);
// case id -> {kind (Q | O | C), console label, start date, term in months}
Map<String, List<Object>> cases = new Map<String, List<Object>>{
    'TQ-01' => new List<Object>{ 'Q', 'TQ-01 Annual subscription', y27, 12 },
    'TQ-02' => new List<Object>{ 'Q', 'TQ-02 Subscription + one-time', y27, 12 },
    'TQ-03' => new List<Object>{ 'Q', 'TQ-03 One-time only', y27, 12 },
    'TQ-04' => new List<Object>{ 'Q', 'TQ-04 Discounted line (10%)', y27, 12 },
    'TQ-05' => new List<Object>{ 'C', 'TQ-05 base contract (migrate before TQ-05)', y26, 12 },
    'TQ-06' => new List<Object>{ 'C', 'TQ-06 base contract (migrate before TQ-06)', y26, 12 },
    'TQ-07' => new List<Object>{ 'C', 'TQ-07 base contract (migrate before TQ-07)', y26, 12 },
    'TQ-08' => new List<Object>{ 'Q', 'TQ-08 Multi-year MDQ quote (annual ramp)', y27, 24 },
    'TQ-09' => new List<Object>{ 'Q', 'TQ-09 Flat bundle (parent + option)', y27, 12 },
    'TQ-10' => new List<Object>{ 'Q', 'TQ-10 Unmapped product (expected fail)', y27, 12 },
    'TQ-11' => new List<Object>{ 'C', 'TQ-11 base contract (leave unmigrated)', y26, 12 },
    'TQ-12' => new List<Object>{ 'O', 'TQ-12 Ordered quote (not listed; migrates with its contract)', y27, 12 },
    'TC-01' => new List<Object>{ 'C', 'TC-01 Initial sale only', y26, 12 },
    'TC-02' => new List<Object>{ 'C', 'TC-02 Increase mid-term', y26, 12 },
    'TC-03' => new List<Object>{ 'C', 'TC-03 Decrease mid-term', y26, 12 },
    'TC-04' => new List<Object>{ 'C', 'TC-04 New products added', y26, 12 },
    'TC-05' => new List<Object>{ 'C', 'TC-05 Cancel subscription', y26, 12 },
    'TC-06' => new List<Object>{ 'C', 'TC-06 Increase then cancel', y26, 12 },
    'TC-07' => new List<Object>{ 'C', 'TC-07 One-month February amendment', m26, 12 },
    'TC-08' => new List<Object>{ 'C', 'TC-08 Annual MDQ ramp (3 years)', y25, 36 },
    'TC-09' => new List<Object>{ 'C', 'TC-09 Unmapped product (expected fail)', y26, 12 },
    // TC-10 was first an MDQ with a 6-month last segment; CPQ can't produce it (it refuses to change a segmented order
    // line's end date, as Phase 31 M06). Replaced by a ramped bundle (your decision, 2026-12-07).
    'TC-10' => new List<Object>{ 'C', 'TC-10 Ramped bundle (flattened)', y25, 24 },
    // TC-11: MDQ ramp (Year dimension) 10 / 15, then a CPQ amendment from 2026-07-01 (+2 on both years: 12 / 17), see changes.apex
    'TC-11' => new List<Object>{ 'C', 'TC-11 Annual MDQ ramp + amendment', y26, 24 }
};
Set<String> done = new Set<String>();
for (SBQQ__Quote__c q : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc.Id AND SBQQ__Type__c = 'Quote'
                         AND SBQQ__BillingName__c LIKE 'MIGTEST SC %']) {
    done.add(q.SBQQ__BillingName__c.right(5));
}
Map<String, Opportunity> opps = new Map<String, Opportunity>();
for (String k : cases.keySet()) {
    if (done.contains(k)) { continue; }
    opps.put(k, new Opportunity(Name = 'MIGTEST SC ' + (String) cases.get(k)[1], AccountId = acc.Id, StageName = openStage,
        CloseDate = (Date) cases.get(k)[2], Pricebook2Id = book));
}
Database.insert(opps.values(), dml);
Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String k : opps.keySet()) {
    List<Object> c = cases.get(k);
    Date start = (Date) c[2];
    quotes.put(k, new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = true,
        SBQQ__Account__c = acc.Id, SBQQ__Opportunity2__c = opps.get(k).Id, SBQQ__PrimaryContact__c = con.Id,
        SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD', SBQQ__StartDate__c = start,
        SBQQ__SubscriptionTerm__c = (Integer) c[3], SBQQ__ExpirationDate__c = Date.newInstance(2027, 12, 31),
        SBQQ__PaymentTerms__c = 'Net 30', SBQQ__BillingName__c = 'MIGTEST SC ' + (String) c[0] + ' ' + k,
        // quote cases carry their label; base quotes of contracts don't (their contract gets it)
        Migration_Test_Case__c = ((String) c[0] == 'C') ? null : (String) c[1]));
}
insert quotes.values();

List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
Map<String, SBQQ__QuoteLine__c> bundleParents = new Map<String, SBQQ__QuoteLine__c>();
for (String k : quotes.keySet()) {
    Id q = quotes.get(k).Id;
    Date s = (Date) cases.get(k)[2];
    if (k == 'TQ-01' || k == 'TQ-12' || k == 'TQ-05' || k == 'TQ-06' || k == 'TQ-07' || k == 'TQ-11'
            || k == 'TC-02' || k == 'TC-03' || k == 'TC-06' || k == 'TC-07') {
        lines.add(sub(q, 10, 1, s, 12));
    }
    if (k == 'TQ-02') { lines.add(sub(q, 5, 1, s, 12)); lines.add(one(q, 'P-CPQ-ONE', 1, 2)); }
    if (k == 'TQ-03') { lines.add(one(q, 'P-CPQ-ONE', 2, 1)); }
    if (k == 'TQ-04') { SBQQ__QuoteLine__c l = sub(q, 10, 1, s, 12); l.SBQQ__Discount__c = 10; lines.add(l); }
    if (k == 'TQ-08') { lines.add(mdq(q, 1, 1, 5, 'SC-TQ08', s, 12)); lines.add(mdq(q, 1, 2, 8, 'SC-TQ08', s.addYears(1), 12)); }
    if (k == 'TQ-09' || k == 'TC-10') {
        SBQQ__QuoteLine__c p = flat(q, pbe.get('MIG20-CPQ-PARENT'), 1, 1, s, (Integer) cases.get(k)[3]);
        p.SBQQ__Bundle__c = true;
        bundleParents.put(k, p);
    }
    if (k == 'TQ-10') { lines.add(one(q, 'P-CPQ-UNMAPPED', 1, 1)); }
    if (k == 'TC-01') { lines.add(sub(q, 10, 1, s, 12)); lines.add(one(q, 'P-CPQ-ONE', 1, 2)); }
    if (k == 'TC-04') { lines.add(sub(q, 5, 1, s, 12)); }
    if (k == 'TC-05') { lines.add(sub(q, 5, 1, s, 12)); lines.add(one(q, 'P-CPQ-ONE', 1, 2)); }
    if (k == 'TC-08') {        // Phase 31 M01 shape: 10 / 15 / 20 units at 100 / 110 / 120 per year
        lines.add(mdqPriced(q, 1, 1, 10, 'SC-TC08', s, 12, 100));
        lines.add(mdqPriced(q, 1, 2, 15, 'SC-TC08', s.addYears(1), 12, 110));
        lines.add(mdqPriced(q, 1, 3, 20, 'SC-TC08', s.addYears(2), 12, 120));
    }
    if (k == 'TC-09') { lines.add(sub(q, 5, 1, s, 12)); lines.add(one(q, 'P-CPQ-UNMAPPED', 1, 2)); }
    if (k == 'TC-11') { lines.add(mdq(q, 1, 1, 10, 'SC-TC11', s, 12)); lines.add(mdq(q, 1, 2, 15, 'SC-TC11', s.addYears(1), 12)); }
}
insert lines;
insert bundleParents.values();
List<SBQQ__QuoteLine__c> children = new List<SBQQ__QuoteLine__c>();
for (String k : bundleParents.keySet()) {
    SBQQ__QuoteLine__c p = bundleParents.get(k);
    Date s = (Date) cases.get(k)[2];
    Integer months = (Integer) cases.get(k)[3];
    if (k == 'TC-10') {        // Phase 31 M05 shape: MDQ option 2 / 3 per year, flat sibling for the whole term
        children.add(optionLine(mdq(p.SBQQ__Quote__c, 2, 1, 2, 'SC-TC10', s, 12), p.Id, option.get('MIG20-CPQ-MDQ')));
        children.add(optionLine(mdq(p.SBQQ__Quote__c, 2, 2, 3, 'SC-TC10', s.addYears(1), 12), p.Id, option.get('MIG20-CPQ-MDQ')));
    }
    children.add(optionLine(flat(p.SBQQ__Quote__c, pbe.get('MIG20-CPQ-SIBLING'), 1, 3, s, months), p.Id, option.get('MIG20-CPQ-SIBLING')));
}
insert children;
System.debug(LoggingLevel.ERROR, 'SC SEED created=' + quotes.size() + ' skipped=' + done.size() + ' account=' + acc.Id);

SBQQ__QuoteLine__c sub(Id q, Decimal qty, Integer num, Date start, Integer months) {
    return flat(q, pbe.get('P-CPQ-SUB'), qty, num, start, months);
}
SBQQ__QuoteLine__c flat(Id q, PricebookEntry e, Decimal qty, Integer num, Date start, Integer months) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance',
        SBQQ__BillingFrequency__c = 'Annual', SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List',
        SBQQ__DefaultSubscriptionTerm__c = 12, SBQQ__SubscriptionTerm__c = months, SBQQ__StartDate__c = start,
        SBQQ__EndDate__c = start.addMonths(months).addDays(-1));
}
SBQQ__QuoteLine__c one(Id q, String code, Decimal qty, Integer num) {
    PricebookEntry e = pbe.get(code);
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'One-Time');
}
SBQQ__QuoteLine__c mdq(Id q, Integer num, Integer index, Decimal qty, String key, Date start, Integer months) {
    SBQQ__QuoteLine__c l = flat(q, pbe.get('MIG20-CPQ-MDQ'), qty, num, start, months);
    l.SBQQ__Dimension__c = dimension;
    l.SBQQ__SegmentKey__c = key;
    l.SBQQ__SegmentIndex__c = index;
    l.SBQQ__SegmentLabel__c = 'Year ' + index;
    return l;
}
SBQQ__QuoteLine__c mdqPriced(Id q, Integer num, Integer index, Decimal qty, String key, Date start, Integer months, Decimal price) {
    SBQQ__QuoteLine__c l = mdq(q, num, index, qty, key, start, months);
    if (price != l.SBQQ__ListPrice__c) { l.SBQQ__SpecialPrice__c = price; l.SBQQ__SpecialPriceType__c = 'Custom'; }
    return l;
}
SBQQ__QuoteLine__c optionLine(SBQQ__QuoteLine__c line, Id parent, Id opt) {
    line.SBQQ__RequiredBy__c = parent;
    line.SBQQ__ProductOption__c = opt;
    line.SBQQ__OptionLevel__c = 1;
    line.SBQQ__OptionType__c = 'Component';           // MIG20 options are 'Component' (Phase 42)
    line.SBQQ__Bundled__c = false;
    return line;
}
