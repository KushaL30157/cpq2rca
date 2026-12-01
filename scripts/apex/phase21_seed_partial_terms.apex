// Phase 21 P21 cohort: tagged CPQ quotes with partial subscription terms (coverage rows A4 and A5).
// Reuses the Phase 19 account/opportunity and the Phase 4 products P-CPQ-SUB (100/yr, Term Annual in RCA) and P-CPQ-ONE.
// Idempotent: labels that already exist are skipped. No catalog writes.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String tag = 'MIGTEST Phase 21 P21';

// label => [qty, term months ('-' = from dates), start, end ('-' = none), billing frequency, discount ('-' = none), extras]
// extras: FEE = add a one-time P-CPQ-ONE line; GROUP = put the line in a CPQ group (negative test)
Map<String, List<String>> specs = new Map<String, List<String>>{
    'A4-6M-TERM'      => new List<String>{ '1', '6',  '2027-01-01', '-',          'Annual',     '-',  '' },
    'A4-18M-TERM'     => new List<String>{ '2', '18', '2027-01-01', '-',          'Annual',     '-',  '' },
    'A4-30M-TERM'     => new List<String>{ '1', '30', '2027-01-01', '-',          'Annual',     '-',  '' },
    'A4-9M-DATES'     => new List<String>{ '3', '-',  '2027-01-01', '2027-09-30', 'Annual',     '-',  '' },
    'A4-18M-MONTHLY'  => new List<String>{ '1', '18', '2027-01-01', '-',          'Monthly',    '-',  '' },
    'A4-15M-QTR'      => new List<String>{ '2', '15', '2027-01-01', '-',          'Quarterly',  '-',  '' },
    'A4-6M-SEMI'      => new List<String>{ '4', '6',  '2027-01-01', '-',          'Semiannual', '-',  '' },
    'A4-18M-DISC'     => new List<String>{ '2', '18', '2027-01-01', '-',          'Annual',     '10', '' },
    'A4-18M-FEE'      => new List<String>{ '1', '18', '2027-01-01', '-',          'Annual',     '-',  'FEE' },
    'A5-45D'          => new List<String>{ '1', '-',  '2027-01-01', '2027-02-14', 'Annual',     '-',  '' },
    'A5-7M15D'        => new List<String>{ '2', '-',  '2027-01-01', '2027-08-15', 'Annual',     '-',  '' },
    'A5-LEAP'         => new List<String>{ '1', '-',  '2028-01-01', '2028-03-15', 'Annual',     '-',  '' },
    'A5-MIDMONTH'     => new List<String>{ '2', '-',  '2027-03-15', '2028-06-20', 'Annual',     '-',  '' },
    'NEG-A4-GROUP'    => new List<String>{ '1', '18', '2027-01-01', '-',          'Annual',     '-',  'GROUP' }
};
List<String> order = new List<String>{
    'A4-6M-TERM', 'A4-18M-TERM', 'A4-30M-TERM', 'A4-9M-DATES', 'A4-18M-MONTHLY', 'A4-15M-QTR', 'A4-6M-SEMI',
    'A4-18M-DISC', 'A4-18M-FEE', 'A5-45D', 'A5-7M15D', 'A5-LEAP', 'A5-MIDMONTH', 'NEG-A4-GROUP'
};

Account account = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 19' LIMIT 1];
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Id opp = [SELECT Id FROM Opportunity WHERE AccountId = :account.Id AND Pricebook2Id = :book ORDER BY CreatedDate LIMIT 1].Id;
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [
    SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry
    WHERE Pricebook2Id = :book AND CurrencyIsoCode = 'USD' AND IsActive = true AND ProductSellingModelId = null
    AND Product2.ProductCode IN ('P-CPQ-SUB', 'P-CPQ-ONE')
]) { pbe.put(e.Product2.ProductCode, e); }
System.assertEquals(2, pbe.size(), 'Phase 4 test catalog is required');

Set<String> todo = new Set<String>(order);
String pattern = tag + ' %';
for (SBQQ__Quote__c old : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c
                           WHERE SBQQ__Account__c = :account.Id AND SBQQ__BillingName__c LIKE :pattern]) {
    todo.remove(old.SBQQ__BillingName__c.substring(tag.length() + 1));
}
if (todo.isEmpty()) { System.debug(LoggingLevel.ERROR, 'P21: nothing to create'); return; }

Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String label : order) {
    if (!todo.contains(label)) { continue; }
    List<String> s = specs.get(label);
    Date start = Date.valueOf(s[2]);
    quotes.put(label, new SBQQ__Quote__c(
        SBQQ__Account__c = account.Id, SBQQ__Opportunity2__c = opp, SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book,
        CurrencyIsoCode = 'USD', SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = false,
        SBQQ__StartDate__c = start, SBQQ__ExpirationDate__c = Date.newInstance(2027, 1, 31),
        SBQQ__BillingName__c = tag + ' ' + label, SBQQ__LineItemsGrouped__c = s[6] == 'GROUP'
    ));
}
insert quotes.values();

Map<String, SBQQ__QuoteLineGroup__c> groups = new Map<String, SBQQ__QuoteLineGroup__c>();
for (String label : quotes.keySet()) {
    if (specs.get(label)[6] == 'GROUP') {
        groups.put(label, new SBQQ__QuoteLineGroup__c(SBQQ__Quote__c = quotes.get(label).Id, Name = 'Partial term group',
            SBQQ__Number__c = 1));
    }
}
insert groups.values();

List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
for (String label : quotes.keySet()) {
    List<String> s = specs.get(label);
    PricebookEntry sub = pbe.get('P-CPQ-SUB');
    SBQQ__QuoteLine__c line = new SBQQ__QuoteLine__c(SBQQ__Quote__c = quotes.get(label).Id, SBQQ__Product__c = sub.Product2Id,
        SBQQ__PricebookEntryId__c = sub.Id, SBQQ__Quantity__c = Decimal.valueOf(s[0]), SBQQ__Number__c = 1,
        SBQQ__ListPrice__c = sub.UnitPrice, SBQQ__OriginalPrice__c = sub.UnitPrice, SBQQ__PricingMethod__c = 'List',
        SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance', SBQQ__BillingFrequency__c = s[4],
        SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__DefaultSubscriptionTerm__c = 12,
        SBQQ__StartDate__c = Date.valueOf(s[2]));
    if (s[1] != '-') { line.SBQQ__SubscriptionTerm__c = Decimal.valueOf(s[1]); }
    if (s[3] != '-') { line.SBQQ__EndDate__c = Date.valueOf(s[3]); }
    if (s[5] != '-') { line.SBQQ__Discount__c = Decimal.valueOf(s[5]); }
    if (groups.containsKey(label)) { line.SBQQ__Group__c = groups.get(label).Id; }
    lines.add(line);
    if (s[6] == 'FEE') {
        PricebookEntry one = pbe.get('P-CPQ-ONE');
        lines.add(new SBQQ__QuoteLine__c(SBQQ__Quote__c = quotes.get(label).Id, SBQQ__Product__c = one.Product2Id,
            SBQQ__PricebookEntryId__c = one.Id, SBQQ__Quantity__c = 1, SBQQ__Number__c = 2,
            SBQQ__ListPrice__c = one.UnitPrice, SBQQ__OriginalPrice__c = one.UnitPrice, SBQQ__PricingMethod__c = 'List',
            SBQQ__ChargeType__c = 'One-Time'));
    }
}
insert lines;
System.debug(LoggingLevel.ERROR, 'P21 quotes inserted: ' + quotes.size() + ', lines: ' + lines.size());
