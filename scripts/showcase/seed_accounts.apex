// Showcase catalog, TQ-24..TQ-34 (Phase 40, docs/TEST-CASES.md): simple Draft quotes on four more accounts, to show the
// Quotes tab grouped by account. Accounts 'MIGTEST Demo <name>'; each quote has its opportunity '<name> deal <n>' and
// its test-case label. Idempotent: a quote found by its opportunity gets its label if it lacks it; a missing one is
// created. Run by scripts/showcase/seed.py after seed.apex and seed_quotes.apex; CPQ prices the quotes asynchronously
// (advance.apex's recalc step also covers these accounts).
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Database.DMLOptions dml = new Database.DMLOptions();
dml.DuplicateRuleHeader.allowSave = true;
String openStage;
for (Schema.PicklistEntry e : Opportunity.StageName.getDescribe().getPicklistValues()) {
    if (e.isActive() && openStage == null && !e.getValue().startsWith('Closed')) { openStage = e.getValue(); }
}
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
        AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND IsActive = true
        AND Product2.ProductCode IN ('P-CPQ-SUB', 'P-CPQ-ONE')]) {
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(2, pbe.size(), 'Missing CPQ price book entries');

// {account (without 'MIGTEST Demo '), deal number, label, lines 'CODE:qty,CODE:qty'}
List<List<String>> cases = new List<List<String>>{
    new List<String>{ 'Alpha Retail', '1', 'TQ-24 Alpha Retail: subscription', 'P-CPQ-SUB:5' },
    new List<String>{ 'Alpha Retail', '2', 'TQ-25 Alpha Retail: subscription + one-time', 'P-CPQ-SUB:12,P-CPQ-ONE:1' },
    new List<String>{ 'Alpha Retail', '3', 'TQ-26 Alpha Retail: one-time only', 'P-CPQ-ONE:3' },
    new List<String>{ 'Beta Logistics', '1', 'TQ-27 Beta Logistics: subscription', 'P-CPQ-SUB:20' },
    new List<String>{ 'Beta Logistics', '2', 'TQ-28 Beta Logistics: subscription + one-time', 'P-CPQ-SUB:8,P-CPQ-ONE:2' },
    new List<String>{ 'Gamma Health', '1', 'TQ-29 Gamma Health: subscription', 'P-CPQ-SUB:3' },
    new List<String>{ 'Gamma Health', '2', 'TQ-30 Gamma Health: larger subscription', 'P-CPQ-SUB:15' },
    new List<String>{ 'Gamma Health', '3', 'TQ-31 Gamma Health: one-time only', 'P-CPQ-ONE:1' },
    new List<String>{ 'Gamma Health', '4', 'TQ-32 Gamma Health: subscription + one-time', 'P-CPQ-SUB:6,P-CPQ-ONE:4' },
    new List<String>{ 'Delta Energy', '1', 'TQ-33 Delta Energy: subscription', 'P-CPQ-SUB:10' },
    new List<String>{ 'Delta Energy', '2', 'TQ-34 Delta Energy: subscription + one-time', 'P-CPQ-SUB:25,P-CPQ-ONE:2' }
};

Set<String> names = new Set<String>();
for (List<String> c : cases) { names.add('MIGTEST Demo ' + c[0]); }
Map<String, Account> accounts = new Map<String, Account>();
for (Account a : [SELECT Id, Name FROM Account WHERE Name IN :names]) { accounts.put(a.Name, a); }
List<Account> newAccounts = new List<Account>();
for (String name : names) {
    if (!accounts.containsKey(name)) {
        Account a = new Account(Name = name, BillingStreet = '1 Demo Street', BillingCity = 'Pune', BillingState = 'Maharashtra',
            BillingPostalCode = '411001', BillingCountry = 'India');
        newAccounts.add(a);
        accounts.put(name, a);
    }
}
Database.insert(newAccounts, dml);

// existing quotes, by '<account name>|<opportunity name>'
Map<String, SBQQ__Quote__c> existing = new Map<String, SBQQ__Quote__c>();
for (SBQQ__Quote__c q : [SELECT Id, Migration_Test_Case__c, SBQQ__Account__r.Name, SBQQ__Opportunity2__r.Name FROM SBQQ__Quote__c
                         WHERE SBQQ__Account__r.Name IN :names AND SBQQ__Type__c = 'Quote']) {
    existing.put(q.SBQQ__Account__r.Name + '|' + q.SBQQ__Opportunity2__r.Name, q);
}
List<SBQQ__Quote__c> relabel = new List<SBQQ__Quote__c>();
List<List<String>> missing = new List<List<String>>();
for (List<String> c : cases) {
    SBQQ__Quote__c q = existing.get('MIGTEST Demo ' + c[0] + '|' + c[0] + ' deal ' + c[1]);
    if (q == null) { missing.add(c); }
    else if (q.Migration_Test_Case__c != c[2]) { relabel.add(new SBQQ__Quote__c(Id = q.Id, Migration_Test_Case__c = c[2])); }
}
if (!relabel.isEmpty()) {
    SBQQ.TriggerControl.disable();     // a label is not a CPQ change
    try { update relabel; } finally { SBQQ.TriggerControl.enable(); }
}

Date start = Date.newInstance(2027, 1, 1);
List<Opportunity> opps = new List<Opportunity>();
for (List<String> c : missing) {
    opps.add(new Opportunity(Name = c[0] + ' deal ' + c[1], AccountId = accounts.get('MIGTEST Demo ' + c[0]).Id,
        StageName = openStage, CloseDate = start, Pricebook2Id = book));
}
Database.insert(opps, dml);
List<SBQQ__Quote__c> quotes = new List<SBQQ__Quote__c>();
for (Integer i = 0; i < missing.size(); i++) {
    quotes.add(new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = true,
        SBQQ__Account__c = opps[i].AccountId, SBQQ__Opportunity2__c = opps[i].Id, SBQQ__PricebookId__c = book,
        SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD', SBQQ__StartDate__c = start, SBQQ__SubscriptionTerm__c = 12,
        SBQQ__ExpirationDate__c = Date.newInstance(2027, 12, 31), SBQQ__PaymentTerms__c = 'Net 30',
        SBQQ__BillingName__c = 'MIGTEST Demo', Migration_Test_Case__c = missing[i][2]));
}
insert quotes;
List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
for (Integer i = 0; i < quotes.size(); i++) {
    Integer num = 0;
    for (String part : missing[i][3].split(',')) {
        num++;
        String code = part.substringBefore(':');
        PricebookEntry e = pbe.get(code);
        SBQQ__QuoteLine__c ql = new SBQQ__QuoteLine__c(SBQQ__Quote__c = quotes[i].Id, SBQQ__Product__c = e.Product2Id,
            SBQQ__PricebookEntryId__c = e.Id, SBQQ__Number__c = num, SBQQ__Quantity__c = Decimal.valueOf(part.substringAfter(':')),
            SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice, SBQQ__PricingMethod__c = 'List',
            SBQQ__ChargeType__c = code == 'P-CPQ-SUB' ? 'Recurring' : 'One-Time');
        if (code == 'P-CPQ-SUB') {
            ql.SBQQ__BillingType__c = 'Advance';
            ql.SBQQ__BillingFrequency__c = 'Annual';
            ql.SBQQ__SubscriptionPricing__c = 'Fixed Price';
            ql.SBQQ__SubscriptionBase__c = 'List';
            ql.SBQQ__DefaultSubscriptionTerm__c = 12;
            ql.SBQQ__SubscriptionTerm__c = 12;
            ql.SBQQ__StartDate__c = start;
            ql.SBQQ__EndDate__c = start.addMonths(12).addDays(-1);
        }
        lines.add(ql);
    }
}
insert lines;
System.debug(LoggingLevel.ERROR, 'SC SEED-A created=' + quotes.size() + ' labelled=' + relabel.size()
    + ' existing=' + (cases.size() - missing.size()));
