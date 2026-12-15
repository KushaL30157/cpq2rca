// Target catalog for the separately tagged C1130 console fixtures.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String tag = 'MIGTEST Phase 19 C1130';
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Id term = [SELECT Id FROM ProductSellingModel WHERE Name = 'Term Annual' LIMIT 1].Id;
Id once = [SELECT Id FROM ProductSellingModel WHERE Name = 'One-Time' LIMIT 1].Id;
Id policy = [SELECT Id FROM ProrationPolicy WHERE Name = 'Default Proration Policy' LIMIT 1].Id;
Set<String> codes = new Set<String>{'MIG19C-KIT','MIG19C-CONTROLLER','MIG19C-MODULE','MIG19C-SUB',
    'MIG19C-RCA-KIT','MIG19C-RCA-CONTROLLER','MIG19C-RCA-MODULE','MIG19C-RCA-SUB'};
Map<String, Product2> products = new Map<String, Product2>();
for (Product2 prod : [SELECT Id, ProductCode FROM Product2 WHERE ProductCode IN :codes]) {
    System.assert(!products.containsKey(prod.ProductCode), 'Duplicate test catalog product');
    products.put(prod.ProductCode, prod);
}
if (!products.containsKey('MIG19C-SUB')) {
    Product2 source = new Product2(Name='MIG19C-SUB', ProductCode='MIG19C-SUB', IsActive=true,
        SBQQ__SubscriptionType__c='Renewable', SBQQ__SubscriptionPricing__c='Fixed Price', SBQQ__SubscriptionTerm__c=12,
        SBQQ__ChargeType__c='Recurring', SBQQ__BillingType__c='Advance', SBQQ__BillingFrequency__c='Annual');
    insert source;
    products.put(source.ProductCode, source);
}
Id cpqSub = products.get('MIG19C-SUB').Id;
List<PricebookEntry> sourceEntries = [
    SELECT Id FROM PricebookEntry WHERE Product2Id=:cpqSub AND Pricebook2Id=:book AND CurrencyIsoCode='USD'
    AND ProductSellingModelId=null
];
if (sourceEntries.isEmpty()) {
    PricebookEntry newEntry = new PricebookEntry(Product2Id=cpqSub, Pricebook2Id=book, CurrencyIsoCode='USD', UnitPrice=100, IsActive=true);
    insert newEntry;
    sourceEntries.add(newEntry);
}
for (String name : new List<String>{'KIT','CONTROLLER','MODULE','SUB'}) {
    String code = 'MIG19C-RCA-' + name;
    if (products.containsKey(code)) { continue; }
    Id sourceId = products.get('MIG19C-' + name).Id;
    Product2 target = new Product2(Name=code, ProductCode=code, IsActive=true, Legacy_CPQ_Product__c=sourceId);
    if (name == 'KIT' || name == 'CONTROLLER') { target.Type = 'Bundle'; }
    insert target;
    products.put(code, target);
}
Map<String, Decimal> amounts = new Map<String, Decimal>{'KIT'=>500,'CONTROLLER'=>0,'MODULE'=>50,'SUB'=>100};
for (String name : amounts.keySet()) {
    Id pid = products.get('MIG19C-RCA-' + name).Id;
    Id model = name == 'SUB' ? term : once;
    if ([SELECT COUNT() FROM ProductSellingModelOption WHERE Product2Id=:pid AND ProductSellingModelId=:model] == 0) {
        ProductSellingModelOption option = new ProductSellingModelOption(Product2Id=pid, ProductSellingModelId=model, IsDefault=true);
        if (model == term) { option.ProrationPolicyId = policy; }
        insert option;
    }
    if ([SELECT COUNT() FROM PricebookEntry WHERE Product2Id=:pid AND Pricebook2Id=:book AND CurrencyIsoCode='USD' AND ProductSellingModelId=:model] == 0) {
        insert new PricebookEntry(Product2Id=pid, Pricebook2Id=book, ProductSellingModelId=model, CurrencyIsoCode='USD',
            UnitPrice=amounts.get(name), IsActive=true);
    }
}
Id ramp = products.get('MIG19C-RCA-SUB').Id;
if ([SELECT COUNT() FROM ProductRampSegment WHERE ProductId=:ramp AND ProductSellingModelId=:term AND SegmentType='Yearly'] == 0) {
    insert new ProductRampSegment(ProductId=ramp, ProductSellingModelId=term, SegmentType='Yearly');
}
Id relationshipType = [SELECT ProductRelationshipTypeId FROM ProductRelatedComponent
    WHERE ProductRelationshipTypeId != null AND ParentProduct.Type='Bundle' LIMIT 1].ProductRelationshipTypeId;
for (String name : new List<String>{'CONTROLLER','MODULE'}) {
    Boolean controller = name == 'CONTROLLER';
    Id parent = products.get(controller ? 'MIG19C-RCA-KIT' : 'MIG19C-RCA-CONTROLLER').Id;
    Id child = products.get('MIG19C-RCA-' + name).Id;
    if ([SELECT COUNT() FROM ProductRelatedComponent WHERE ParentProductId=:parent AND ChildProductId=:child] == 0) {
        insert new ProductRelatedComponent(ParentProductId=parent, ChildProductId=child, ProductRelationshipTypeId=relationshipType,
            Quantity=controller ? 1 : 2, QuantityScaleMethod='Proportional', Sequence=1,
            DoesBundlePriceIncludeChild=controller, IsComponentRequired=true, IsDefaultComponent=true);
    }
}
// Phase 42: KIT and CONTROLLER become configurable bundles (Configure During Sale = Allowed), as on the migrated quotes.
// RCA converts a parent only once its components sit in a group, and a nested bundle only after its parent (KIT first).
// The components stay quantity-fixed, as the CPQ options are.
for (String name : new List<String>{'KIT','CONTROLLER'}) {
    Id parent = products.get('MIG19C-RCA-' + name).Id;
    if ([SELECT COUNT() FROM ProductComponentGroup WHERE ParentProductId=:parent] == 0) {
        insert new ProductComponentGroup(Name='Components', Code='PCG-MIG19C-RCA-' + name, ParentProductId=parent, Sequence=1);
    }
    Id componentGroup = [SELECT Id FROM ProductComponentGroup WHERE ParentProductId=:parent LIMIT 1].Id;
    List<ProductRelatedComponent> components = [SELECT Id FROM ProductRelatedComponent
        WHERE ParentProductId=:parent AND ProductComponentGroupId=null];
    for (ProductRelatedComponent c : components) { c.ProductComponentGroupId = componentGroup; }
    update components;
    Product2 bundle = [SELECT Id, ConfigureDuringSale FROM Product2 WHERE Id=:parent];
    if (bundle.ConfigureDuringSale != 'Allowed') { bundle.ConfigureDuringSale = 'Allowed'; update bundle; }
}
List<AttributeDefinition> definitions = [SELECT Id FROM AttributeDefinition WHERE DeveloperName='MIG19C_ControllerDiscount'];
if (definitions.isEmpty()) {
    AttributeDefinition attribute = new AttributeDefinition(Name='MIG19C Controller Discount', DeveloperName='MIG19C_ControllerDiscount',
        Label='Controller discount', DataType='Percent', IsActive=true);
    insert attribute;
    definitions.add(attribute);
}
Set<String> labels = new Set<String>{tag+' MDQ', tag+' MULTI'};
List<SBQQ__QuoteLine__c> updates = new List<SBQQ__QuoteLine__c>();
for (SBQQ__QuoteLine__c line : [
    SELECT Id, SBQQ__Product__c FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__r.SBQQ__BillingName__c IN :labels
    AND SBQQ__SegmentKey__c != null
]) {
    if (line.SBQQ__Product__c != cpqSub) {
        line.SBQQ__Product__c = cpqSub;
        line.SBQQ__PricebookEntryId__c = sourceEntries[0].Id;
        updates.add(line);
    }
}
update updates;
System.debug(LoggingLevel.ERROR, 'C1130 fixture catalog: Ramp=' + [SELECT CanRamp FROM Product2 WHERE Id=:ramp].CanRamp
    + ', mapped ramp lines=' + updates.size() + ', controller=' + products.get('MIG19C-CONTROLLER').Id
    + ', attribute=' + definitions[0].Id);
