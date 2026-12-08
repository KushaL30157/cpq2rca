// Phase 23: seed the CPQ quotes behind the contract fixtures (D-114). One opportunity + one primary quote per fixture,
// on the account "MIGTEST Phase 23". CPQ triggers stay ON, so the CPQ calculator prices them asynchronously; then
// phase23_advance.apex orders, activates and contracts them. Idempotent: an existing fixture quote is left alone.
// Run phase23_catalog.apex first.
//   sf apex run --file scripts/apex/phase23_seed_quotes.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String ACCOUNT_NAME = 'MIGTEST Phase 23';
final String PREFIX = 'MIGTEST P23 ';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Database.DMLOptions dml = new Database.DMLOptions();
dml.DuplicateRuleHeader.allowSave = true;   // org duplicate rules flag test records; allow them

List<Account> accounts = [SELECT Id FROM Account WHERE Name = :ACCOUNT_NAME];
System.assert(accounts.size() <= 1, 'Duplicate Phase 23 account');
if (accounts.isEmpty()) {
    accounts.add(new Account(Name = ACCOUNT_NAME, BillingStreet = '1 Migration Way', BillingCity = 'Pune', BillingState = 'Maharashtra',
        BillingPostalCode = '411001', BillingCountry = 'India', ShippingStreet = '2 Shipping Lane', ShippingCity = 'Mumbai',
        ShippingState = 'Maharashtra', ShippingPostalCode = '400001', ShippingCountry = 'India'));
    Database.insert(accounts, dml);
}
Id acc = accounts[0].Id;
List<Contact> contacts = [SELECT Id FROM Contact WHERE AccountId = :acc LIMIT 1];
if (contacts.isEmpty()) {
    contacts.add(new Contact(AccountId = acc, FirstName = 'Phase23', LastName = 'MIGTEST Contact', Email = 'p23.contact@example.com'));
    Database.insert(contacts, dml);
}
String openStage;
for (Schema.PicklistEntry e : Opportunity.StageName.getDescribe().getPicklistValues()) {
    if (e.isActive() && openStage == null && !e.getValue().startsWith('Closed')) { openStage = e.getValue(); }
}

// Products and their CPQ price book entries.
Set<String> codes = new Set<String>{ 'P-CPQ-SUB', 'P-CPQ-ONE', 'MIG23-SUB-M', 'MIG23-SUITE', 'MIG23-LIC', 'MIG23-DEV',
    'MIG19C-KIT', 'MIG19C-CONTROLLER', 'MIG19C-MODULE', 'MIG19C-SUB' };
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
        AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND IsActive = true AND Product2.ProductCode IN :codes]) {
    System.assert(!pbe.containsKey(e.Product2.ProductCode), 'Ambiguous CPQ entry ' + e.Product2.ProductCode);
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(codes.size(), pbe.size(), 'Missing CPQ price book entries; run phase23_catalog.apex');
Map<String, Id> option = new Map<String, Id>();
for (SBQQ__ProductOption__c o : [SELECT Id, SBQQ__ConfiguredSKU__r.ProductCode, SBQQ__OptionalSKU__r.ProductCode FROM SBQQ__ProductOption__c
        WHERE SBQQ__ConfiguredSKU__r.ProductCode IN ('MIG23-SUITE', 'MIG19C-KIT', 'MIG19C-CONTROLLER')]) {
    option.put(o.SBQQ__ConfiguredSKU__r.ProductCode + '>' + o.SBQQ__OptionalSKU__r.ProductCode, o.Id);
}

// Fixture -> start date. All are 12-month contracts.
Date y26 = Date.newInstance(2026, 1, 1);
Map<String, Date> fixtures = new Map<String, Date>{
    'K01 ANNUAL' => y26, 'K02 MONTHLY' => y26, 'K03 ONETIME' => y26, 'K04 MIXED' => y26,
    'K05 BUNDLE-MIXED' => y26, 'K06 BUNDLE-NESTED' => y26,
    'K07 AMEND-UP' => y26, 'K08 AMEND-DOWN' => y26, 'K09 AMEND-NEW' => y26, 'K10 CANCEL' => y26,
    'K11 RENEWAL' => Date.newInstance(2025, 12, 1), 'K12 SHARED' => y26,
    // Phase 30 fixtures: bundle amendment, and two amendments in sequence (amended by phase30_changes.apex)
    'K13 BUNDLE-AMEND' => y26, 'K14 MULTI-AMEND' => y26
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
        SBQQ__Account__c = acc, SBQQ__Opportunity2__c = opps.get(k).Id, SBQQ__PrimaryContact__c = contacts[0].Id,
        SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD',
        SBQQ__StartDate__c = start, SBQQ__SubscriptionTerm__c = 12, SBQQ__ExpirationDate__c = start.addMonths(1),
        SBQQ__PaymentTerms__c = 'Net 30', SBQQ__BillingName__c = PREFIX + k));
}
insert quotes.values();

// Top-level lines first (bundle parents need Ids before their options).
List<SBQQ__QuoteLine__c> top = new List<SBQQ__QuoteLine__c>();
Map<String, SBQQ__QuoteLine__c> parents = new Map<String, SBQQ__QuoteLine__c>();
for (String k : quotes.keySet()) {
    Id q = quotes.get(k).Id;
    Date start = fixtures.get(k);
    if (k == 'K01 ANNUAL') { top.add(sub(q, pbe.get('P-CPQ-SUB'), 10, 10, 1, start, 12)); }
    if (k == 'K02 MONTHLY') { top.add(sub(q, pbe.get('MIG23-SUB-M'), 5, null, 1, start, 12)); }
    if (k == 'K03 ONETIME') { top.add(one(q, pbe.get('P-CPQ-ONE'), 2, 1)); }
    if (k == 'K04 MIXED' || k == 'K10 CANCEL') {
        top.add(sub(q, pbe.get('P-CPQ-SUB'), 5, null, 1, start, 12));
        top.add(one(q, pbe.get('P-CPQ-ONE'), 1, 2));
    }
    if (k == 'K07 AMEND-UP' || k == 'K08 AMEND-DOWN' || k == 'K14 MULTI-AMEND') { top.add(sub(q, pbe.get('P-CPQ-SUB'), 10, null, 1, start, 12)); }
    if (k == 'K09 AMEND-NEW') { top.add(sub(q, pbe.get('P-CPQ-SUB'), 5, null, 1, start, 12)); }
    if (k == 'K11 RENEWAL') { top.add(sub(q, pbe.get('P-CPQ-SUB'), 3, null, 1, start, 12)); }
    if (k == 'K12 SHARED') {
        // Two subscriptions ending on different dates: "By Subscription End Date" contracting makes two contracts from one order.
        top.add(sub(q, pbe.get('P-CPQ-SUB'), 2, null, 1, start, 12));
        top.add(sub(q, pbe.get('MIG19C-SUB'), 2, null, 2, start, 6));
    }
    if (k == 'K05 BUNDLE-MIXED' || k == 'K13 BUNDLE-AMEND') {
        SBQQ__QuoteLine__c p = sub(q, pbe.get('MIG23-SUITE'), 1, null, 1, start, 12);
        p.SBQQ__Bundle__c = true;
        parents.put(k, p);
    }
    if (k == 'K06 BUNDLE-NESTED') {
        SBQQ__QuoteLine__c p = one(q, pbe.get('MIG19C-KIT'), 2, 1);
        p.SBQQ__Bundle__c = true;
        parents.put(k, p);
        top.add(sub(q, pbe.get('P-CPQ-SUB'), 1, null, 4, start, 12));   // a subscription so the order produces a contract
    }
}
insert top;
insert parents.values();

List<SBQQ__QuoteLine__c> level1 = new List<SBQQ__QuoteLine__c>();
SBQQ__QuoteLine__c controller;
for (String k : new List<String>{ 'K05 BUNDLE-MIXED', 'K13 BUNDLE-AMEND' }) {
    if (!parents.containsKey(k)) { continue; }
    SBQQ__QuoteLine__c p = parents.get(k);
    Date start = fixtures.get(k);
    level1.add(child(sub(p.SBQQ__Quote__c, pbe.get('MIG23-LIC'), 5, null, 2, start, 12), p.Id, option.get('MIG23-SUITE>MIG23-LIC'), 1, false));
    level1.add(child(one(p.SBQQ__Quote__c, pbe.get('MIG23-DEV'), 1, 3), p.Id, option.get('MIG23-SUITE>MIG23-DEV'), 1, false));
}
if (parents.containsKey('K06 BUNDLE-NESTED')) {
    SBQQ__QuoteLine__c p = parents.get('K06 BUNDLE-NESTED');
    controller = child(one(p.SBQQ__Quote__c, pbe.get('MIG19C-CONTROLLER'), 2, 2), p.Id, option.get('MIG19C-KIT>MIG19C-CONTROLLER'), 1, true);
    controller.SBQQ__Bundle__c = true;
    level1.add(controller);
}
insert level1;
if (controller != null) {
    insert child(one(controller.SBQQ__Quote__c, pbe.get('MIG19C-MODULE'), 4, 3), controller.Id,
        option.get('MIG19C-CONTROLLER>MIG19C-MODULE'), 2, false);
}
for (String k : quotes.keySet()) { System.debug(LoggingLevel.ERROR, 'P23 SEED ' + k + ' quote=' + quotes.get(k).Id); }
System.debug(LoggingLevel.ERROR, 'P23 SEED created=' + quotes.size() + ' skipped=' + done.size() + ' (CPQ calculation runs asynchronously)');

SBQQ__QuoteLine__c sub(Id q, PricebookEntry e, Decimal qty, Decimal disc, Integer num, Date start, Integer months) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__Discount__c = disc, SBQQ__ListPrice__c = e.UnitPrice,
        SBQQ__OriginalPrice__c = e.UnitPrice, SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'Recurring',
        SBQQ__BillingType__c = 'Advance', SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List',
        SBQQ__DefaultSubscriptionTerm__c = 12, SBQQ__SubscriptionTerm__c = months, SBQQ__StartDate__c = start,
        SBQQ__EndDate__c = start.addMonths(months).addDays(-1));
}
SBQQ__QuoteLine__c one(Id q, PricebookEntry e, Decimal qty, Integer num) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id, SBQQ__PricebookEntryId__c = e.Id,
        SBQQ__Number__c = num, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
        SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'One-Time');
}
SBQQ__QuoteLine__c child(SBQQ__QuoteLine__c line, Id parent, Id opt, Integer level, Boolean bundled) {
    System.assert(opt != null, 'Missing product option for ' + line.SBQQ__Product__c);
    line.SBQQ__RequiredBy__c = parent;
    line.SBQQ__ProductOption__c = opt;
    line.SBQQ__OptionLevel__c = level;
    line.SBQQ__OptionType__c = 'Component';
    line.SBQQ__Bundled__c = bundled;
    return line;
}
