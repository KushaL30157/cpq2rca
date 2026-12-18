// Create the dedicated Phase 20 catalog and retained CPQ quote in cpq2rca.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
String tag = 'MIGTEST Phase 20 ANNUAL-BUNDLE';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Id term = [SELECT Id FROM ProductSellingModel WHERE Name = 'Term Annual' LIMIT 1].Id;
Id policy = [SELECT Id FROM ProrationPolicy WHERE Name = 'Default Proration Policy' LIMIT 1].Id;
Map<String, Decimal> rates = new Map<String, Decimal>{'PARENT' => 50, 'MDQ' => 100, 'SIBLING' => 60};
Map<String, Product2> existing = new Map<String, Product2>();
for (Product2 product : [SELECT Id, ProductCode FROM Product2 WHERE ProductCode LIKE 'MIG20-%']) {
    System.assert(!existing.containsKey(product.ProductCode), 'Duplicate Phase 20 product');
    existing.put(product.ProductCode, product);
}
Map<String, PricebookEntry> source = new Map<String, PricebookEntry>();
Map<String, Id> targets = new Map<String, Id>();
for (String role : rates.keySet()) {
    String sourceCode = 'MIG20-CPQ-' + role;
    Product2 product = existing.get(sourceCode);
    if (product == null) {
        product = new Product2(Name=sourceCode, ProductCode=sourceCode, IsActive=true,
            SBQQ__SubscriptionType__c='Renewable', SBQQ__SubscriptionPricing__c='Fixed Price',
            SBQQ__SubscriptionTerm__c=12, SBQQ__ChargeType__c='Recurring', SBQQ__BillingType__c='Advance',
            SBQQ__BillingFrequency__c='Annual', SBQQ__ConfigurationType__c=role == 'PARENT' ? 'Allowed' : 'Disabled',
            SBQQ__ConfigurationEvent__c='Always');
        insert product;
    }
    Id pid = product.Id;
    List<PricebookEntry> entries = [SELECT Id, Product2Id, UnitPrice FROM PricebookEntry
        WHERE Product2Id=:pid AND Pricebook2Id=:book AND ProductSellingModelId=null AND CurrencyIsoCode='USD'];
    if (entries.isEmpty()) {
        PricebookEntry entry = new PricebookEntry(Product2Id=pid, Pricebook2Id=book, CurrencyIsoCode='USD',
            UnitPrice=rates.get(role), IsActive=true);
        insert entry;
        entries.add(entry);
    }
    System.assertEquals(1, entries.size(), 'Ambiguous CPQ entry for ' + sourceCode);
    source.put(role, entries[0]);
    if (role == 'MDQ' && [SELECT COUNT() FROM SBQQ__Dimension__c WHERE SBQQ__Product__c=:pid] == 0) {
        insert new SBQQ__Dimension__c(Name='MIG20 Annual', SBQQ__Product__c=pid, SBQQ__Type__c='Year',
            SBQQ__DefaultQuantity__c=1, SBQQ__PriceBook__c=book);
    }
    String targetCode = 'MIG20-RCA-' + role;
    Product2 target = existing.get(targetCode);
    if (target == null) {
        target = new Product2(Name=targetCode, ProductCode=targetCode, IsActive=true, Legacy_CPQ_Product__c=pid);
        if (role == 'PARENT') { target.Type = 'Bundle'; }
        insert target;
    }
    Id tid = target.Id;
    targets.put(role, tid);
    if ([SELECT COUNT() FROM ProductSellingModelOption WHERE Product2Id=:tid AND ProductSellingModelId=:term] == 0) {
        insert new ProductSellingModelOption(Product2Id=tid, ProductSellingModelId=term, IsDefault=true, ProrationPolicyId=policy);
    }
    if ([SELECT COUNT() FROM PricebookEntry WHERE Product2Id=:tid AND Pricebook2Id=:book AND ProductSellingModelId=:term
         AND CurrencyIsoCode='USD'] == 0) {
        insert new PricebookEntry(Product2Id=tid, Pricebook2Id=book, ProductSellingModelId=term, CurrencyIsoCode='USD',
            UnitPrice=rates.get(role), IsActive=true);
    }
}
Id cpqParent = source.get('PARENT').Product2Id;
Id rcaParent = targets.get('PARENT');
Id relationType = [SELECT ProductRelationshipTypeId FROM ProductRelatedComponent
    WHERE ProductRelationshipTypeId != null AND ParentProduct.Type='Bundle' LIMIT 1].ProductRelationshipTypeId;
// Phase 42: a configurable bundle (component group + Configure During Sale = Allowed) with Proportional, quantity-editable
// components, as the CPQ options ('Component', SBQQ__QuantityEditable__c). RCA allows an editable quantity only on a
// configurable parent and a Proportional component; the parent converts only once its components sit in a group.
List<ProductComponentGroup> groups = [SELECT Id FROM ProductComponentGroup WHERE ParentProductId=:rcaParent];
ProductComponentGroup componentGroup = groups.isEmpty()
    ? new ProductComponentGroup(Name='Components', Code='PCG-MIG20-RCA-PARENT', ParentProductId=rcaParent, Sequence=1) : groups[0];
if (componentGroup.Id == null) { insert componentGroup; }
Map<String, Id> options = new Map<String, Id>();
for (String role : new List<String>{'MDQ', 'SIBLING'}) {
    Id child = source.get(role).Product2Id;
    List<SBQQ__ProductOption__c> found = [SELECT Id FROM SBQQ__ProductOption__c
        WHERE SBQQ__ConfiguredSKU__c=:cpqParent AND SBQQ__OptionalSKU__c=:child];
    if (found.isEmpty()) {
        SBQQ__ProductOption__c option = new SBQQ__ProductOption__c(SBQQ__ConfiguredSKU__c=cpqParent,
            SBQQ__OptionalSKU__c=child, SBQQ__Number__c=role == 'MDQ' ? 1 : 2, SBQQ__Type__c='Component',
            SBQQ__Quantity__c=1, SBQQ__QuantityEditable__c=true, SBQQ__Required__c=true, SBQQ__Selected__c=true,
            SBQQ__Bundled__c=false);
        insert option;
        found.add(option);
    }
    System.assertEquals(1, found.size(), 'Ambiguous CPQ option');
    options.put(role, found[0].Id);
    Id tid = targets.get(role);
    if ([SELECT COUNT() FROM ProductRelatedComponent WHERE ParentProductId=:rcaParent AND ChildProductId=:tid] == 0) {
        insert new ProductRelatedComponent(ParentProductId=rcaParent, ChildProductId=tid, ProductRelationshipTypeId=relationType,
            Quantity=1, QuantityScaleMethod='Proportional', Sequence=role == 'MDQ' ? 1 : 2, ProductComponentGroupId=componentGroup.Id,
            DoesBundlePriceIncludeChild=false, IsComponentRequired=true, IsDefaultComponent=true);
    }
}
Product2 rcaParentRow = [SELECT Id, ConfigureDuringSale FROM Product2 WHERE Id=:rcaParent];
if (rcaParentRow.ConfigureDuringSale != 'Allowed') { rcaParentRow.ConfigureDuringSale = 'Allowed'; update rcaParentRow; }
List<ProductRelatedComponent> fixedComponents = [SELECT Id FROM ProductRelatedComponent WHERE ParentProductId=:rcaParent
    AND IsQuantityEditable=false];
for (ProductRelatedComponent c : fixedComponents) { c.IsQuantityEditable = true; }
update fixedComponents;
List<SBQQ__Quote__c> saved = [SELECT Id, Name FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c=:tag];
System.assert(saved.size() <= 1, 'Duplicate Phase 20 fixture');
if (!saved.isEmpty()) {
    System.debug(LoggingLevel.ERROR, 'Phase 20 fixture retained: ' + saved[0].Id);
    return;
}
Id account = [SELECT Id FROM Account WHERE Name='MIGTEST Phase 19' LIMIT 1].Id;
Id opportunity = [SELECT Id FROM Opportunity WHERE AccountId=:account AND Pricebook2Id=:book ORDER BY CreatedDate LIMIT 1].Id;
Date start = Date.newInstance(2027, 1, 1);
SBQQ__Quote__c quote = new SBQQ__Quote__c(SBQQ__Account__c=account, SBQQ__Opportunity2__c=opportunity,
    SBQQ__PricebookId__c=book, SBQQ__PriceBook__c=book, CurrencyIsoCode='USD', SBQQ__Type__c='Quote',
    SBQQ__Status__c='Draft', SBQQ__Primary__c=false, SBQQ__StartDate__c=start, SBQQ__SubscriptionTerm__c=24,
    SBQQ__ExpirationDate__c=Date.newInstance(2027, 1, 31), SBQQ__BillingName__c=tag);
insert quote;
SBQQ__QuoteLine__c parent = annualLine(quote.Id, source.get('PARENT'), 1, 1, start, 24);
parent.SBQQ__Bundle__c = true;
insert parent;
Id mdqProduct = source.get('MDQ').Product2Id;
Id dimension = [SELECT Id FROM SBQQ__Dimension__c WHERE SBQQ__Product__c=:mdqProduct AND SBQQ__Type__c='Year' LIMIT 1].Id;
List<SBQQ__QuoteLine__c> children = new List<SBQQ__QuoteLine__c>();
for (Integer year = 1; year <= 2; year++) {
    SBQQ__QuoteLine__c line = annualLine(quote.Id, source.get('MDQ'), year + 1, 2, start.addMonths((year-1)*12), 12);
    line.SBQQ__Dimension__c = dimension;
    line.SBQQ__SegmentKey__c = 'MIG20-ANNUAL-BUNDLE-MDQ';
    line.SBQQ__SegmentIndex__c = year;
    line.SBQQ__SegmentLabel__c = 'Year ' + year;
    children.add(optionLine(line, parent.Id, options.get('MDQ')));
}
children.add(optionLine(annualLine(quote.Id, source.get('SIBLING'), 1, 3, start, 24), parent.Id, options.get('SIBLING')));
insert children;
System.debug(LoggingLevel.ERROR, 'Phase 20 fixture created: ' + quote.Id);

SBQQ__QuoteLine__c annualLine(Id quote, PricebookEntry entry, Decimal qty, Integer position, Date start, Integer months) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c=quote, SBQQ__Product__c=entry.Product2Id, SBQQ__PricebookEntryId__c=entry.Id,
        SBQQ__Quantity__c=qty, SBQQ__Number__c=position, SBQQ__ListPrice__c=entry.UnitPrice,
        SBQQ__OriginalPrice__c=entry.UnitPrice, SBQQ__PricingMethod__c='List', SBQQ__ChargeType__c='Recurring',
        SBQQ__BillingFrequency__c='Annual', SBQQ__BillingType__c='Advance', SBQQ__SubscriptionPricing__c='Fixed Price',
        SBQQ__DefaultSubscriptionTerm__c=12, SBQQ__SubscriptionTerm__c=months, SBQQ__StartDate__c=start,
        SBQQ__EndDate__c=start.addMonths(months).addDays(-1));
}

SBQQ__QuoteLine__c optionLine(SBQQ__QuoteLine__c line, Id parent, Id option) {
    line.SBQQ__RequiredBy__c = parent;
    line.SBQQ__ProductOption__c = option;
    line.SBQQ__OptionLevel__c = 1;
    line.SBQQ__OptionType__c = 'Component';           // MIG20 options are 'Component' (Phase 42)
    line.SBQQ__Bundled__c = false;
    return line;
}
