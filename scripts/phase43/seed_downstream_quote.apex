// A single CPQ quote for downstream lookup/repricing validation. Reuse the test account and price book.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
String marker = 'MIGTEST D1 TP-01 DOWNSTREAM';
List<SBQQ__Quote__c> old = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c = :marker];
System.assert(old.size() <= 1, 'Duplicate downstream fixture');
Id quoteId;
if (old.isEmpty()) {
    Product2 source = [SELECT Id FROM Product2 WHERE ProductCode = 'MIGP-TP-01' AND Legacy_CPQ_Product__c = null];
    System.assertEquals(1, [SELECT COUNT() FROM Product2 WHERE Legacy_CPQ_Product__c = :source.Id AND IsActive = true],
        'Migrate TP-01 before seeding its quote');
    Id standardBook = [SELECT Id FROM Pricebook2 WHERE IsStandard = true].Id;
    PricebookEntry entry = [SELECT Id, UnitPrice FROM PricebookEntry
        WHERE Product2Id = :source.Id AND Pricebook2Id = :standardBook AND ProductSellingModelId = null
            AND CurrencyIsoCode = 'USD' AND IsActive = true];
    Account account = [SELECT Id FROM Account WHERE Name = 'MIGTEST Showcase' LIMIT 1];
    Id opportunity = [SELECT Id FROM Opportunity WHERE AccountId = :account.Id
                      AND Pricebook2Id = :standardBook ORDER BY CreatedDate LIMIT 1].Id;
    Id contact = [SELECT Id FROM Contact WHERE AccountId = :account.Id ORDER BY CreatedDate LIMIT 1].Id;
    SBQQ__Quote__c quote = new SBQQ__Quote__c(
        SBQQ__Type__c='Quote', SBQQ__Status__c='Draft', SBQQ__Primary__c=false, SBQQ__Account__c=account.Id,
        SBQQ__Opportunity2__c=opportunity, SBQQ__PrimaryContact__c=contact, SBQQ__PriceBook__c=standardBook,
        SBQQ__PricebookId__c=standardBook, CurrencyIsoCode='USD', SBQQ__BillingName__c=marker,
        SBQQ__StartDate__c=Date.today(), SBQQ__ExpirationDate__c=Date.today().addDays(30), SBQQ__PaymentTerms__c='Net 30',
        SBQQ__BillingStreet__c='1 Migration Way', SBQQ__BillingCity__c='Pune', SBQQ__BillingState__c='Maharashtra',
        SBQQ__BillingPostalCode__c='411001', SBQQ__BillingCountry__c='India',
        SBQQ__ShippingName__c=marker, SBQQ__ShippingStreet__c='2 Shipping Lane', SBQQ__ShippingCity__c='Mumbai',
        SBQQ__ShippingState__c='Maharashtra', SBQQ__ShippingPostalCode__c='400001', SBQQ__ShippingCountry__c='India'
    );
    insert quote;
    insert new SBQQ__QuoteLine__c(SBQQ__Quote__c=quote.Id, SBQQ__Product__c=source.Id, SBQQ__PriceBookEntryId__c=entry.Id,
        SBQQ__Number__c=1, SBQQ__Quantity__c=2, SBQQ__ListPrice__c=entry.UnitPrice, SBQQ__OriginalPrice__c=entry.UnitPrice,
        SBQQ__ChargeType__c='One-Time', SBQQ__PricingMethod__c='List');
    quoteId = quote.Id;
} else {
    quoteId = old[0].Id;
}
System.debug(LoggingLevel.ERROR, 'D1 QUOTE=' + quoteId);
