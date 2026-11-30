// Admin-only quote fixtures. Reuses the Phase 4 catalog.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String tag = 'MIGTEST Phase 19';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
List<Account> accounts = [SELECT Id FROM Account WHERE Name = :tag];
System.assert(accounts.size() <= 1, 'Duplicate fixture account');
Account account = accounts.isEmpty() ? new Account(Name = tag, BillingCity = 'Pune', BillingCountry = 'India',
    ShippingCity = 'Mumbai', ShippingCountry = 'India') : accounts[0];
if (account.Id == null) { insert account; }
List<Opportunity> opportunities = [SELECT Id, Pricebook2Id FROM Opportunity WHERE AccountId = :account.Id ORDER BY CreatedDate LIMIT 1];
Opportunity opportunity = opportunities.isEmpty()
    ? new Opportunity(Name = tag, AccountId = account.Id, StageName = 'Prospecting', CloseDate = Date.today().addDays(30))
    : opportunities[0];
if (opportunity.Pricebook2Id != book) { opportunity.Pricebook2Id = book; upsert opportunity; }

Map<String, PricebookEntry> catalog = new Map<String, PricebookEntry>();
for (PricebookEntry entry : [
    SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry
    WHERE Pricebook2Id = :book AND CurrencyIsoCode = 'USD' AND IsActive = true AND ProductSellingModelId = null
    AND Product2.ProductCode IN ('P-CPQ-SUB', 'P-CPQ-ONE')
]) { catalog.put(entry.Product2.ProductCode, entry); }
System.assertEquals(2, catalog.size(), 'Phase 4 test catalog is required');

Set<String> missing = new Set<String>{
    'BASE', 'TERM24', 'MDQ', 'MULTI', 'GROUP', 'QUOTE-ORDERED',
    'AMENDMENT', 'AMENDMENT-ORDERED', 'RENEWAL', 'RENEWAL-ORDERED', 'REQUOTE', 'REQUOTE-ORDERED'
};
for (SBQQ__Quote__c old : [
    SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :account.Id
]) {
    if (old.SBQQ__BillingName__c != null && old.SBQQ__BillingName__c.startsWith(tag + ' ')) {
        missing.remove(old.SBQQ__BillingName__c.substring(tag.length() + 1));
    }
}
Date start = Date.newInstance(2027, 1, 1);
Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String fixture : missing) {
    quotes.put(fixture, new SBQQ__Quote__c(
        SBQQ__Account__c = account.Id, SBQQ__Opportunity2__c = opportunity.Id, SBQQ__PricebookId__c = book,
        SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD', SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft',
        SBQQ__Primary__c = false, SBQQ__StartDate__c = start, SBQQ__SubscriptionTerm__c = fixture == 'TERM24' ? 24 : 12,
        SBQQ__ExpirationDate__c = start.addMonths(1), SBQQ__BillingName__c = tag + ' ' + fixture,
        SBQQ__LineItemsGrouped__c = new Set<String>{ 'GROUP', 'MULTI' }.contains(fixture)
    ));
}
insert quotes.values();
PricebookEntry sub = catalog.get('P-CPQ-SUB');
PricebookEntry one = catalog.get('P-CPQ-ONE');
List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
for (String fixture : missing) {
    Id quoteId = quotes.get(fixture).Id;
    if (fixture == 'BASE') {
        SBQQ__QuoteLine__c discounted = phase19Line(quoteId, sub, 5, 1, true);
        discounted.SBQQ__Discount__c = 10;
        lines.add(discounted);
        lines.add(phase19Line(quoteId, one, 1, 2, false));
    } else if (fixture == 'TERM24') {
        SBQQ__QuoteLine__c line = phase19Line(quoteId, sub, 1, 1, true);
        line.SBQQ__SubscriptionTerm__c = 24;
        lines.add(line);
    } else if (fixture == 'MDQ' || fixture == 'MULTI') {
        Integer schedules = fixture == 'MULTI' ? 2 : 1;
        for (Integer schedule = 0; schedule < schedules; schedule++) {
            for (Integer year = 0; year < 2; year++) {
                Date periodStart = start.addMonths(12 * year + 3 * schedule);
                Date periodEnd = periodStart.addMonths(12).addDays(-1);
                SBQQ__QuoteLine__c line = phase19Line(quoteId, sub, year == 0 ? 2 : 3, schedule + 1, true);
                line.SBQQ__SegmentKey__c = tag + ' ' + fixture + ' ' + schedule;
                line.SBQQ__SegmentIndex__c = year + 1;
                line.SBQQ__SegmentLabel__c = 'Year ' + (year + 1);
                line.SBQQ__StartDate__c = periodStart;
                line.SBQQ__EndDate__c = periodEnd;
                if (schedules > 1) {
                    SBQQ__QuoteLineGroup__c grp = new SBQQ__QuoteLineGroup__c(SBQQ__Quote__c = quoteId,
                        Name = 'Schedule ' + (schedule + 1) + ' year ' + (year + 1),
                        SBQQ__Number__c = 2 * schedule + year + 1,
                        SBQQ__StartDate__c = periodStart, SBQQ__EndDate__c = periodEnd);
                    insert grp;
                    line.SBQQ__Group__c = grp.Id;
                }
                lines.add(line);
            }
        }
        if (fixture == 'MDQ') { lines.add(phase19Line(quoteId, one, 1, 3, false)); }
    } else if (fixture == 'GROUP') {
        SBQQ__QuoteLineGroup__c grp = new SBQQ__QuoteLineGroup__c(SBQQ__Quote__c = quoteId, Name = 'Six months',
            SBQQ__Number__c = 1, SBQQ__StartDate__c = start.addMonths(3),
            SBQQ__EndDate__c = start.addMonths(9).addDays(-1), SBQQ__AdditionalDiscountRate__c = 10);
        insert grp;
        SBQQ__QuoteLine__c line = phase19Line(quoteId, sub, 2, 1, true);
        line.SBQQ__Group__c = grp.Id;
        line.SBQQ__SubscriptionTerm__c = null;
        lines.add(line);
    } else {
        lines.add(phase19Line(quoteId, one, 1, 1, false));
    }
}
insert lines;
System.debug(LoggingLevel.ERROR, 'Phase 19 fixture quotes inserted: ' + quotes.size() + ', lines: ' + lines.size());

SBQQ__QuoteLine__c phase19Line(Id q, PricebookEntry pbe, Decimal qty, Integer position, Boolean recurring) {
    SBQQ__QuoteLine__c line = new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = pbe.Product2Id,
        SBQQ__PricebookEntryId__c = pbe.Id, SBQQ__Quantity__c = qty, SBQQ__Number__c = position,
        SBQQ__ListPrice__c = pbe.UnitPrice, SBQQ__OriginalPrice__c = pbe.UnitPrice, SBQQ__PricingMethod__c = 'List',
        SBQQ__ChargeType__c = recurring ? 'Recurring' : 'One-Time');
    if (recurring) {
        line.SBQQ__BillingFrequency__c = 'Annual';
        line.SBQQ__BillingType__c = 'Advance';
        line.SBQQ__SubscriptionPricing__c = 'Fixed Price';
        line.SBQQ__DefaultSubscriptionTerm__c = 12;
        line.SBQQ__SubscriptionTerm__c = 12;
    }
    return line;
}
