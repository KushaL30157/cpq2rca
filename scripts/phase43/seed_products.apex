// Phase 43h D1 fixture catalog. Reruns preserve previously seeded records.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
String prefix = 'MIGP-';
Map<String, String> cases = new Map<String, String>{
    'TP-01' => 'One-time product', 'TP-02' => 'Annual subscription', 'TP-03' => 'Monthly subscription',
    'TP-04' => 'Evergreen subscription', 'TP-05' => 'Bundle with two features',
    'TP-06' => 'Bundle without features', 'TP-07' => 'Grouped and ungrouped options',
    'TP-08' => 'Three bundle levels', 'TP-09' => 'Shared child, first parent',
    'TP-09-B' => 'Shared child, second parent', 'TP-10' => 'Required, optional and selected',
    'TP-11' => 'Fixed and editable quantities', 'TP-12' => 'Static and dynamic options',
    'TP-13' => 'Discount schedule dependency', 'TP-14' => 'Circular bundle',
    'TP-15' => 'USD and EUR prices', 'TP-16' => 'Partner price book'
};
Set<String> bundles = new Set<String>{'TP-05','TP-06','TP-07','TP-08','TP-09','TP-09-B',
    'TP-10','TP-11','TP-12','TP-14','D1-NEST-MID','D1-NEST-INNER','D1-CYCLE-INNER'};
Set<String> children = new Set<String>{'D1-NEST-MID','D1-NEST-INNER','D1-CYCLE-INNER',
    'D1-LEAF','D1-ADDON','D1-SHARED'};
Set<String> keys = new Set<String>(cases.keySet());
keys.addAll(children);
Set<String> codes = new Set<String>();
for (String key : keys) { codes.add(prefix + key); }
Map<String, Product2> products = new Map<String, Product2>();
for (Product2 p : [SELECT Id, ProductCode, Migration_Test_Case__c FROM Product2
                    WHERE ProductCode IN :codes AND Legacy_CPQ_Product__c = null]) {
    System.assert(!products.containsKey(p.ProductCode), 'Duplicate D1 source code ' + p.ProductCode);
    products.put(p.ProductCode, p);
}

String discountName = 'MIGTEST D1 Discount Schedule';
List<SBQQ__DiscountSchedule__c> discounts = [SELECT Id FROM SBQQ__DiscountSchedule__c WHERE Name = :discountName];
System.assert(discounts.size() <= 1);
if (discounts.isEmpty()) {
    SBQQ__DiscountSchedule__c schedule = new SBQQ__DiscountSchedule__c(Name = discountName, SBQQ__Type__c = 'Range');
    insert schedule;
    discounts.add(schedule);
}
Map<String, Integer> terms = new Map<String, Integer>{'TP-02' => 12, 'TP-03' => 1, 'TP-04' => 1};
List<Product2> insertProducts = new List<Product2>();
Product2 evergreen;
for (String key : keys) {
    String code = prefix + key;
    if (products.containsKey(code)) { continue; }
    Boolean recurring = terms.containsKey(key);
    Boolean listAsTest = cases.containsKey(key) && key != 'TP-14';
    Product2 p = new Product2(
        ProductCode = code, Name = cases.containsKey(key) ? 'D1 ' + cases.get(key) : code,
        IsActive = true, Family = bundles.contains(key) ? 'Bundle' : 'Software', CurrencyIsoCode = 'USD',
        Migration_Test_Case__c = listAsTest ? key + ' · ' + cases.get(key) : null,
        SBQQ__Component__c = children.contains(key),
        SBQQ__SubscriptionType__c = key == 'TP-04' ? 'Evergreen' : recurring ? 'Renewable' : 'One-time',
        SBQQ__ChargeType__c = recurring ? 'Recurring' : 'One-Time',
        SBQQ__ConfigurationType__c = bundles.contains(key) ? 'Allowed' : 'Disabled',
        SBQQ__ConfigurationEvent__c = bundles.contains(key) ? 'Always' : null
    );
    if (recurring) {
        p.SBQQ__SubscriptionPricing__c = 'Fixed Price';
        p.SBQQ__SubscriptionTerm__c = terms.get(key);
        p.SBQQ__BillingType__c = 'Advance';
        p.SBQQ__BillingFrequency__c = key == 'TP-02' ? 'Annual' : 'Monthly';
    }
    if (key == 'TP-13') { p.SBQQ__DiscountSchedule__c = discounts[0].Id; }
    products.put(code, p);
    if (key == 'TP-04') { evergreen = p; }
    else { insertProducts.add(p); }
}
insert insertProducts;
if (evergreen != null) {
    Database.SaveResult result = Database.insert(evergreen, false);
    if (!result.isSuccess()) {
        String message = result.getErrors()[0].getMessage();
        System.assert(message.contains('Evergreen Subscriptions are not enabled'), message);
        products.remove('MIGP-TP-04');
        keys.remove('TP-04');
        System.debug(LoggingLevel.ERROR, 'D1 TP-04 BLOCKED: ' + message);
    }
}

Id standardBook = [SELECT Id FROM Pricebook2 WHERE IsStandard = true].Id;
String partnerName = 'MIGTEST Partner Price Book';
List<Pricebook2> partner = [SELECT Id FROM Pricebook2 WHERE Name = :partnerName AND IsStandard = false];
System.assert(partner.size() <= 1);
if (partner.isEmpty()) {
    Pricebook2 book = new Pricebook2(Name = partnerName, Description = 'Phase 43h source price book', IsActive = true);
    insert book;
    partner.add(book);
}
Set<Id> productIds = new Set<Id>();
for (Product2 p : products.values()) { productIds.add(p.Id); }
Set<String> prices = new Set<String>();
for (PricebookEntry pbe : [SELECT Product2Id, Pricebook2Id, CurrencyIsoCode FROM PricebookEntry
                          WHERE Product2Id IN :productIds AND ProductSellingModelId = null]) {
    prices.add(pbe.Product2Id + ':' + pbe.Pricebook2Id + ':' + pbe.CurrencyIsoCode);
}
List<PricebookEntry> standardEntries = new List<PricebookEntry>();
for (String key : keys) {
    Product2 p = products.get(prefix + key);
    Decimal usd = key == 'TP-01' ? 125 : key == 'TP-15' ? 115 : key == 'TP-16' ? 75 : children.contains(key) ? 20 : 100;
    if (!prices.contains(p.Id + ':' + standardBook + ':USD')) {
        standardEntries.add(new PricebookEntry(Product2Id=p.Id, Pricebook2Id=standardBook, CurrencyIsoCode='USD', UnitPrice=usd, IsActive=true));
    }
    if (key == 'TP-15' && !prices.contains(p.Id + ':' + standardBook + ':EUR')) {
        standardEntries.add(new PricebookEntry(Product2Id=p.Id, Pricebook2Id=standardBook, CurrencyIsoCode='EUR', UnitPrice=102, IsActive=true));
    }
}
insert standardEntries;
Id partnerProduct = products.get('MIGP-TP-16').Id;
Id partnerBook = partner[0].Id;
if (!prices.contains(partnerProduct + ':' + partnerBook + ':USD')) {
    PricebookEntry inherited = new PricebookEntry(Product2Id=partnerProduct, Pricebook2Id=partnerBook, CurrencyIsoCode='USD',
                                                   UnitPrice=75, IsActive=true);
    insert inherited;
    update new PricebookEntry(Id=inherited.Id, UseStandardPrice=true);
}

// Specification: key, parent, name, minimum, maximum, selection method.
List<List<String>> featureSpecs = new List<List<String>>{
    new List<String>{'F05-A','TP-05','Choose core module','1','1','Click'},
    new List<String>{'F05-B','TP-05','Choose accessory','0','2','Add'},
    new List<String>{'F07','TP-07','Grouped options','1','1','Click'},
    new List<String>{'F12','TP-12','Dynamic selection','0','3','Dynamic'}
};
Map<String, SBQQ__ProductFeature__c> features = new Map<String, SBQQ__ProductFeature__c>();
for (SBQQ__ProductFeature__c feature : [SELECT Id, Name, SBQQ__ConfiguredSKU__c FROM SBQQ__ProductFeature__c
                                       WHERE SBQQ__ConfiguredSKU__c IN :productIds]) {
    features.put(feature.SBQQ__ConfiguredSKU__c + ':' + feature.Name, feature);
}
Map<String, SBQQ__ProductFeature__c> featureByKey = new Map<String, SBQQ__ProductFeature__c>();
List<SBQQ__ProductFeature__c> insertFeatures = new List<SBQQ__ProductFeature__c>();
for (Integer i=0; i<featureSpecs.size(); i++) {
    List<String> spec = featureSpecs[i];
    Id parent = products.get(prefix + spec[1]).Id;
    String key = parent + ':' + spec[2];
    SBQQ__ProductFeature__c feature = features.get(key);
    if (feature == null) {
        feature = new SBQQ__ProductFeature__c(Name=spec[2], SBQQ__ConfiguredSKU__c=parent, SBQQ__Number__c=i+1,
            SBQQ__MinOptionCount__c=Integer.valueOf(spec[3]), SBQQ__MaxOptionCount__c=Integer.valueOf(spec[4]),
            SBQQ__OptionSelectionMethod__c=spec[5]);
        insertFeatures.add(feature);
    }
    featureByKey.put(spec[0], feature);
}
insert insertFeatures;

// Specification: parent, child, feature key, option type, required, selected, editable.
List<List<String>> optionSpecs = new List<List<String>>{
    new List<String>{'TP-05','D1-LEAF','F05-A','Component','Y','Y','N'},
    new List<String>{'TP-05','D1-ADDON','F05-B','Accessory','N','N','N'},
    new List<String>{'TP-06','D1-LEAF','','Component','Y','Y','N'},
    new List<String>{'TP-07','D1-LEAF','F07','Component','Y','Y','N'},
    new List<String>{'TP-07','D1-ADDON','','Related Product','N','Y','N'},
    new List<String>{'TP-08','D1-NEST-MID','','Component','Y','Y','N'},
    new List<String>{'D1-NEST-MID','D1-NEST-INNER','','Component','Y','Y','N'},
    new List<String>{'D1-NEST-INNER','D1-LEAF','','Component','Y','Y','N'},
    new List<String>{'TP-09','D1-SHARED','','Component','Y','Y','N'},
    new List<String>{'TP-09-B','D1-SHARED','','Component','Y','Y','N'},
    new List<String>{'TP-10','D1-LEAF','','Component','Y','Y','N'},
    new List<String>{'TP-10','D1-ADDON','','Accessory','N','N','N'},
    new List<String>{'TP-10','D1-SHARED','','Component','N','Y','N'},
    new List<String>{'TP-11','D1-LEAF','','Component','Y','Y','Y'},
    new List<String>{'TP-11','D1-ADDON','','Accessory','N','Y','N'},
    new List<String>{'TP-12','D1-LEAF','','Component','Y','Y','N'},
    new List<String>{'TP-14','D1-CYCLE-INNER','','Component','Y','Y','N'},
    new List<String>{'D1-CYCLE-INNER','TP-14','','Component','Y','Y','N'}
};
Set<String> knownEdges = new Set<String>();
for (SBQQ__ProductOption__c existing : [SELECT SBQQ__ConfiguredSKU__c, SBQQ__OptionalSKU__c FROM SBQQ__ProductOption__c
                                      WHERE SBQQ__ConfiguredSKU__c IN :productIds]) {
    knownEdges.add(existing.SBQQ__ConfiguredSKU__c + ':' + existing.SBQQ__OptionalSKU__c);
}
List<SBQQ__ProductOption__c> insertOptions = new List<SBQQ__ProductOption__c>();
for (Integer i=0; i<optionSpecs.size(); i++) {
    List<String> spec = optionSpecs[i];
    Id parent = products.get(prefix + spec[0]).Id;
    Id child = products.get(prefix + spec[1]).Id;
    if (knownEdges.contains(parent + ':' + child)) { continue; }
    Boolean editable = spec[6] == 'Y';
    insertOptions.add(new SBQQ__ProductOption__c(SBQQ__ConfiguredSKU__c=parent, SBQQ__OptionalSKU__c=child,
        SBQQ__Feature__c=featureByKey.containsKey(spec[2]) ? featureByKey.get(spec[2]).Id : null,
        SBQQ__Number__c=(i+1)*10, SBQQ__Type__c=spec[3], SBQQ__Required__c=spec[4]=='Y', SBQQ__Selected__c=spec[5]=='Y',
        SBQQ__QuantityEditable__c=editable, SBQQ__Quantity__c=editable ? 2 : 1,
        SBQQ__MinQuantity__c=editable ? 1 : null, SBQQ__MaxQuantity__c=editable ? 5 : null, SBQQ__Bundled__c=false));
}
insert insertOptions;
System.debug(LoggingLevel.ERROR, 'D1 SEED products=' + products.size()
    + ' cases=' + (products.size() - children.size()) + ' partnerBook=' + partnerBook);
