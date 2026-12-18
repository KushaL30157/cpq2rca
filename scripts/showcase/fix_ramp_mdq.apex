// One-off, in place (no re-seed): turn the faked showcase ramps TQ-14 / TQ-15 / TQ-16 / TQ-23 into real CPQ MDQ ramps.
// seed_quotes.apex used to write segment key / index / label onto plain MIG19C-SUB lines (no price dimension), so the
// Quote Line Editor showed them as separate rows. This moves those lines to MIG20-CPQ-MDQ (same USD list price, 100)
// with its Year dimension, as TQ-08 / TQ-20 are built, and sets the quote term to 24 months (the ramp runs 2027-2028).
// Line Ids, quantities, dates, segment fields and discounts are kept. TQ-17 (one CPQ group per year) is left as it is.
// Idempotent: lines that already have a dimension are skipped.
//   sf apex run --target-org cpq2rca --file scripts/showcase/fix_ramp_mdq.apex
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Set<String> billingNames = new Set<String>{ 'MIGTEST SC Q TQ-14', 'MIGTEST SC Q TQ-15', 'MIGTEST SC Q TQ-16', 'MIGTEST SC Q TQ-23' };
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
PricebookEntry mdq = [SELECT Id, Product2Id, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book AND CurrencyIsoCode = 'USD'
                      AND IsActive = true AND ProductSellingModelId = null AND Product2.ProductCode = 'MIG20-CPQ-MDQ' LIMIT 1];
Id dimension = [SELECT Id FROM SBQQ__Dimension__c WHERE SBQQ__Product__r.ProductCode = 'MIG20-CPQ-MDQ' AND SBQQ__Type__c = 'Year' LIMIT 1].Id;

List<SBQQ__QuoteLine__c> lines = [SELECT Id, SBQQ__Quote__c FROM SBQQ__QuoteLine__c
    WHERE SBQQ__Quote__r.SBQQ__BillingName__c IN :billingNames AND SBQQ__Product__r.ProductCode = 'MIG19C-SUB'
    AND SBQQ__SegmentKey__c != null AND SBQQ__Dimension__c = null];
Set<Id> quoteIds = new Set<Id>();
for (SBQQ__QuoteLine__c l : lines) {
    l.SBQQ__Product__c = mdq.Product2Id;
    l.SBQQ__PricebookEntryId__c = mdq.Id;
    l.SBQQ__ListPrice__c = mdq.UnitPrice;
    l.SBQQ__OriginalPrice__c = mdq.UnitPrice;
    l.SBQQ__Dimension__c = dimension;
    quoteIds.add(l.SBQQ__Quote__c);
}
List<SBQQ__Quote__c> quotes = new List<SBQQ__Quote__c>();
for (SBQQ__Quote__c q : [SELECT Id, SBQQ__SubscriptionTerm__c FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c IN :billingNames]) {
    if (q.SBQQ__SubscriptionTerm__c != 24) { quotes.add(new SBQQ__Quote__c(Id = q.Id, SBQQ__SubscriptionTerm__c = 24)); }
}
update quotes;
update lines;
System.debug(LoggingLevel.ERROR, 'SC FIX-RAMP updated=' + lines.size() + ' quotes=' + quotes.size());
