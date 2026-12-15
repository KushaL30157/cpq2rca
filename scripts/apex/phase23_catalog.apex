// Phase 23: catalog for contract fixtures. Idempotent; reuses P-CPQ-*/MIG19C-* products and adds:
//   MIG23-SUB-M  (CPQ monthly-billed subscription)     -> MIG23-RCA-SUB-M (Term Monthly)
//   MIG23-SUITE  (CPQ recurring bundle parent)          -> MIG23-RCA-SUITE (Bundle, Term Annual)
//     +-- MIG23-LIC (recurring option, separately priced) -> MIG23-RCA-LIC (Term Annual)
//     +-- MIG23-DEV (one-time option, separately priced)  -> MIG23-RCA-DEV (One-Time)
//   sf apex run --file scripts/apex/phase23_catalog.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Map<String, Id> psm = new Map<String, Id>();
for (ProductSellingModel m : [SELECT Id, Name FROM ProductSellingModel WHERE Name IN ('Term Annual','Term Monthly','One-Time')]) {
    psm.put(m.Name, m.Id);
}
System.assertEquals(3, psm.size(), 'Missing selling models');
Id policy = [SELECT Id FROM ProrationPolicy WHERE Name = 'Default Proration Policy' LIMIT 1].Id;

// role -> [cpq subscription type, billing frequency, CPQ list price, RCA selling model, RCA price, config type]
Map<String, List<String>> spec = new Map<String, List<String>>{
    'SUB-M' => new List<String>{ 'Renewable', 'Monthly', '120', 'Term Monthly', '10', null },
    'SUITE' => new List<String>{ 'Renewable', 'Annual', '1000', 'Term Annual', '1000', 'Allowed' },
    'LIC'   => new List<String>{ 'Renewable', 'Annual', '100', 'Term Annual', '100', 'Disabled' },
    'DEV'   => new List<String>{ 'One-time', null, '300', 'One-Time', '300', 'Disabled' }
};
Map<String, Product2> existing = new Map<String, Product2>();
for (Product2 p : [SELECT Id, ProductCode FROM Product2 WHERE ProductCode LIKE 'MIG23-%']) {
    System.assert(!existing.containsKey(p.ProductCode), 'Duplicate product ' + p.ProductCode);
    existing.put(p.ProductCode, p);
}
Map<String, Id> cpq = new Map<String, Id>();
Map<String, Id> rca = new Map<String, Id>();
for (String role : spec.keySet()) {
    List<String> s = spec.get(role);
    Boolean recurring = s[0] == 'Renewable';
    String code = 'MIG23-' + role;
    Product2 src = existing.get(code);
    if (src == null) {
        src = new Product2(Name = code, ProductCode = code, IsActive = true, SBQQ__SubscriptionType__c = s[0],
            SBQQ__ChargeType__c = recurring ? 'Recurring' : 'One-Time', SBQQ__ConfigurationType__c = s[5],
            SBQQ__ConfigurationEvent__c = s[5] == null ? null : 'Always');
        if (recurring) {
            src.SBQQ__SubscriptionPricing__c = 'Fixed Price'; src.SBQQ__SubscriptionTerm__c = 12;
            src.SBQQ__BillingType__c = 'Advance'; src.SBQQ__BillingFrequency__c = s[1];
        }
        insert src;
    }
    cpq.put(role, src.Id);
    if ([SELECT COUNT() FROM PricebookEntry WHERE Product2Id = :src.Id AND Pricebook2Id = :book AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null] == 0) {
        insert new PricebookEntry(Product2Id = src.Id, Pricebook2Id = book, CurrencyIsoCode = 'USD', UnitPrice = Decimal.valueOf(s[2]), IsActive = true);
    }
    String targetCode = 'MIG23-RCA-' + role;
    Product2 tgt = existing.get(targetCode);
    if (tgt == null) {
        tgt = new Product2(Name = targetCode, ProductCode = targetCode, IsActive = true, Legacy_CPQ_Product__c = src.Id);
        if (role == 'SUITE') { tgt.Type = 'Bundle'; }
        insert tgt;
    }
    rca.put(role, tgt.Id);
    Id model = psm.get(s[3]);
    if ([SELECT COUNT() FROM ProductSellingModelOption WHERE Product2Id = :tgt.Id AND ProductSellingModelId = :model] == 0) {
        ProductSellingModelOption o = new ProductSellingModelOption(Product2Id = tgt.Id, ProductSellingModelId = model, IsDefault = true);
        if (s[3] != 'One-Time') { o.ProrationPolicyId = policy; }
        insert o;
    }
    if ([SELECT COUNT() FROM PricebookEntry WHERE Product2Id = :tgt.Id AND Pricebook2Id = :book AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = :model] == 0) {
        insert new PricebookEntry(Product2Id = tgt.Id, Pricebook2Id = book, ProductSellingModelId = model, CurrencyIsoCode = 'USD',
            UnitPrice = Decimal.valueOf(s[4]), IsActive = true);
    }
}

// CPQ options under MIG23-SUITE, and the matching RCA components.
Id relationType = [SELECT ProductRelationshipTypeId FROM ProductRelatedComponent
    WHERE ProductRelationshipTypeId != null AND ParentProduct.Type = 'Bundle' LIMIT 1].ProductRelationshipTypeId;
Integer seq = 0;
for (String role : new List<String>{ 'LIC', 'DEV' }) {
    seq++;
    Decimal qty = role == 'LIC' ? 5 : 1;
    if ([SELECT COUNT() FROM SBQQ__ProductOption__c WHERE SBQQ__ConfiguredSKU__c = :cpq.get('SUITE') AND SBQQ__OptionalSKU__c = :cpq.get(role)] == 0) {
        insert new SBQQ__ProductOption__c(SBQQ__ConfiguredSKU__c = cpq.get('SUITE'), SBQQ__OptionalSKU__c = cpq.get(role),
            SBQQ__Number__c = seq, SBQQ__Type__c = 'Component', SBQQ__Quantity__c = qty, SBQQ__QuantityEditable__c = true,
            SBQQ__Required__c = true, SBQQ__Selected__c = true, SBQQ__Bundled__c = false);
    }
    if ([SELECT COUNT() FROM ProductRelatedComponent WHERE ParentProductId = :rca.get('SUITE') AND ChildProductId = :rca.get(role)] == 0) {
        insert new ProductRelatedComponent(ParentProductId = rca.get('SUITE'), ChildProductId = rca.get(role),
            ProductRelationshipTypeId = relationType, Quantity = qty, QuantityScaleMethod = 'Proportional', Sequence = seq,
            DoesBundlePriceIncludeChild = false, IsComponentRequired = true, IsDefaultComponent = true);
    }
}
// Phase 42: a configurable bundle, so the quantity-editable CPQ options stay editable on RCA quotes. RCA needs the
// components in a group before the parent converts to Configure During Sale = Allowed, and only then IsQuantityEditable.
if ([SELECT COUNT() FROM ProductComponentGroup WHERE ParentProductId = :rca.get('SUITE')] == 0) {
    insert new ProductComponentGroup(Name = 'Components', Code = 'PCG-MIG23-RCA-SUITE', ParentProductId = rca.get('SUITE'), Sequence = 1);
}
Id suiteGroup = [SELECT Id FROM ProductComponentGroup WHERE ParentProductId = :rca.get('SUITE') LIMIT 1].Id;
List<ProductRelatedComponent> suiteComponents = [SELECT Id FROM ProductRelatedComponent
    WHERE ParentProductId = :rca.get('SUITE') AND ProductComponentGroupId = null];
for (ProductRelatedComponent c : suiteComponents) { c.ProductComponentGroupId = suiteGroup; }
update suiteComponents;
Product2 suite = [SELECT Id, ConfigureDuringSale FROM Product2 WHERE Id = :rca.get('SUITE')];
if (suite.ConfigureDuringSale != 'Allowed') { suite.ConfigureDuringSale = 'Allowed'; update suite; }
suiteComponents = [SELECT Id FROM ProductRelatedComponent WHERE ParentProductId = :rca.get('SUITE') AND IsQuantityEditable = false];
for (ProductRelatedComponent c : suiteComponents) { c.IsQuantityEditable = true; }
update suiteComponents;
System.debug(LoggingLevel.ERROR, 'P23 CATALOG cpq=' + JSON.serialize(cpq) + ' rca=' + JSON.serialize(rca));
