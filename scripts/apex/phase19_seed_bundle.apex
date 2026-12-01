// A dedicated nested CPQ fixture. Reuse only the Phase 19 account and standard price book.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String tag = 'MIGTEST Phase 19';
final String marker = tag + ' BUNDLE';
Account account = [SELECT Id FROM Account WHERE Name = :tag LIMIT 1];
List<SBQQ__Quote__c> existingQuotes = [
    SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :account.Id AND SBQQ__BillingName__c = :marker
];
System.assert(existingQuotes.size() <= 1, 'Duplicate bundle fixture quotes');
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Id opp = [SELECT Id FROM Opportunity WHERE AccountId = :account.Id AND Pricebook2Id = :book LIMIT 1].Id;
Set<String> codes = new Set<String>{ 'MIG19-KIT', 'MIG19-CONTROLLER', 'MIG19-MODULE' };
Map<String, Product2> products = new Map<String, Product2>();
for (Product2 product : [SELECT Id, ProductCode FROM Product2 WHERE ProductCode IN :codes]) {
    System.assert(!products.containsKey(product.ProductCode), 'Duplicate Phase 19 product');
    products.put(product.ProductCode, product);
}
List<Product2> newProducts = new List<Product2>();
for (String code : codes) {
    if (products.containsKey(code)) { continue; }
    Product2 product = new Product2(Name = code, ProductCode = code, IsActive = true, SBQQ__SubscriptionType__c = 'One-time',
        SBQQ__ChargeType__c = 'One-Time', SBQQ__ConfigurationType__c = code == 'MIG19-MODULE' ? 'Disabled' : 'Allowed',
        SBQQ__ConfigurationEvent__c = 'Always');
    products.put(code, product);
    newProducts.add(product);
}
insert newProducts;
Product2 kit = products.get('MIG19-KIT');
Product2 controller = products.get('MIG19-CONTROLLER');
Product2 module = products.get('MIG19-MODULE');
Set<Id> productIds = new Set<Id>{ kit.Id, controller.Id, module.Id };
Map<Id, PricebookEntry> prices = new Map<Id, PricebookEntry>();
for (PricebookEntry entry : [
    SELECT Id, Product2Id, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
    AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND Product2Id IN :productIds
]) { prices.put(entry.Product2Id, entry); }
Map<Id, Decimal> amounts = new Map<Id, Decimal>{ kit.Id => 500, controller.Id => 0, module.Id => 50 };
List<PricebookEntry> newEntries = new List<PricebookEntry>();
for (Id pid : amounts.keySet()) {
    if (prices.containsKey(pid)) { continue; }
    PricebookEntry entry = new PricebookEntry(Pricebook2Id = book, Product2Id = pid, CurrencyIsoCode = 'USD',
        UnitPrice = amounts.get(pid), IsActive = true);
    prices.put(pid, entry);
    newEntries.add(entry);
}
insert newEntries;
Map<Id, SBQQ__ProductOption__c> options = new Map<Id, SBQQ__ProductOption__c>();
for (SBQQ__ProductOption__c option : [
    SELECT Id, SBQQ__OptionalSKU__c FROM SBQQ__ProductOption__c WHERE SBQQ__ConfiguredSKU__c IN :productIds
    AND SBQQ__OptionalSKU__c IN :productIds
]) { options.put(option.SBQQ__OptionalSKU__c, option); }
List<SBQQ__ProductOption__c> newOptions = new List<SBQQ__ProductOption__c>();
for (Id child : new Set<Id>{ controller.Id, module.Id }) {
    if (options.containsKey(child)) { continue; }
    SBQQ__ProductOption__c option = new SBQQ__ProductOption__c(
        SBQQ__ConfiguredSKU__c = child == controller.Id ? kit.Id : controller.Id, SBQQ__OptionalSKU__c = child,
        SBQQ__Number__c = 1, SBQQ__Type__c = 'Component', SBQQ__Quantity__c = child == controller.Id ? 1 : 2,
        SBQQ__Required__c = true, SBQQ__Selected__c = true, SBQQ__Bundled__c = child == controller.Id
    );
    options.put(child, option);
    newOptions.add(option);
}
insert newOptions;

// Select an existing configurable field without deploying custom field metadata.
String attributeField;
String attributeTarget;
Object attributeValue;
Map<String, Schema.SObjectField> sourceFields = Schema.SObjectType.SBQQ__QuoteLine__c.fields.getMap();
for (Schema.PicklistEntry entry : SBQQ__ConfigurationAttribute__c.SBQQ__TargetField__c.getDescribe().getPicklistValues()) {
    if (!entry.isActive() || !sourceFields.containsKey(entry.getValue())) { continue; }
    Schema.DescribeFieldResult field = sourceFields.get(entry.getValue()).getDescribe();
    if (field.isCreateable() && (field.getType() == Schema.DisplayType.String || field.getType() == Schema.DisplayType.TextArea)
        && field.getName().toLowerCase().contains('description')) {
        attributeField = field.getName();
        attributeTarget = entry.getValue();
        attributeValue = '256 GB';
        break;
    }
}
if (attributeField == null) {
    for (Schema.PicklistEntry entry : SBQQ__ConfigurationAttribute__c.SBQQ__TargetField__c.getDescribe().getPicklistValues()) {
        if (entry.isActive() && entry.getValue() == 'Discount (%)') {
            attributeTarget = entry.getValue();
            attributeField = 'SBQQ__Discount__c';
            attributeValue = 10.0;
            break;
        }
    }
}
if (attributeField != null && [SELECT COUNT() FROM SBQQ__ConfigurationAttribute__c WHERE SBQQ__Product__c = :controller.Id] == 0) {
    insert new SBQQ__ConfigurationAttribute__c(Name = 'MIG19 Controller configuration',
        SBQQ__Product__c = controller.Id, SBQQ__TargetField__c = attributeTarget);
}
if (!existingQuotes.isEmpty()) {
    if (attributeField != null) {
        SBQQ__QuoteLine__c saved = [
            SELECT Id FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :existingQuotes[0].Id
            AND SBQQ__Product__c = :controller.Id LIMIT 1
        ];
        saved.put(attributeField, attributeValue);
        update saved;
    }
    System.debug(LoggingLevel.ERROR, 'Phase 19 existing nested bundle configured. Attribute field: ' + attributeField);
    return;
}
SBQQ__Quote__c quote = new SBQQ__Quote__c(
    SBQQ__Account__c = account.Id, SBQQ__Opportunity2__c = opp, SBQQ__PriceBook__c = book, SBQQ__PricebookId__c = book,
    CurrencyIsoCode = 'USD', SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = false,
    SBQQ__StartDate__c = Date.newInstance(2027, 1, 1), SBQQ__BillingName__c = marker
);
insert quote;
SBQQ__QuoteLine__c parent = phase19BundleLine(quote.Id, prices.get(kit.Id), 2, 1);
parent.SBQQ__Bundle__c = true;
insert parent;
SBQQ__QuoteLine__c nested = phase19BundleLine(quote.Id, prices.get(controller.Id), 2, 2);
nested.SBQQ__Bundle__c = true;
nested.SBQQ__Bundled__c = true;
nested.SBQQ__RequiredBy__c = parent.Id;
nested.SBQQ__ProductOption__c = options.get(controller.Id).Id;
nested.SBQQ__OptionLevel__c = 1;
nested.SBQQ__OptionType__c = 'Component';
if (attributeField != null) { nested.put(attributeField, attributeValue); }
insert nested;
SBQQ__QuoteLine__c child = phase19BundleLine(quote.Id, prices.get(module.Id), 4, 3);
child.SBQQ__RequiredBy__c = nested.Id;
child.SBQQ__ProductOption__c = options.get(module.Id).Id;
child.SBQQ__OptionLevel__c = 2;
child.SBQQ__OptionType__c = 'Component';
insert child;
System.debug(LoggingLevel.ERROR, 'Phase 19 nested bundle inserted. Attribute field: ' + attributeField);

SBQQ__QuoteLine__c phase19BundleLine(Id qid, PricebookEntry pbe, Decimal qty, Integer position) {
    return new SBQQ__QuoteLine__c(SBQQ__Quote__c = qid, SBQQ__Product__c = pbe.Product2Id, SBQQ__PricebookEntryId__c = pbe.Id,
        SBQQ__Quantity__c = qty, SBQQ__Number__c = position, SBQQ__ListPrice__c = pbe.UnitPrice,
        SBQQ__OriginalPrice__c = pbe.UnitPrice, SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'One-Time');
}
