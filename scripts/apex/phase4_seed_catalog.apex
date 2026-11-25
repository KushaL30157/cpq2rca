// Phase 4: seed the test catalog and CRM records (spec section 10; DECISIONS D-28, D-30). Idempotent, keyed by ProductCode / Name.
//   sf apex run --file scripts/apex/phase4_seed_catalog.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');

final Id STD_PB      = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
final Id PSM_TERM_AN = [SELECT Id FROM ProductSellingModel WHERE Name = 'Term Annual' LIMIT 1].Id;
final Id PSM_ONETIME = [SELECT Id FROM ProductSellingModel WHERE Name = 'One-Time' LIMIT 1].Id;
final Id PRORATION   = [SELECT Id FROM ProrationPolicy WHERE Name = 'Default Proration Policy' LIMIT 1].Id;

// ---------- Products ----------
Map<String, Product2> byCode = new Map<String, Product2>();
for (Product2 p : [SELECT Id, ProductCode FROM Product2 WHERE ProductCode IN ('P-CPQ-SUB','P-CPQ-ONE','P-CPQ-UNMAPPED','P-RCA-SUB','P-RCA-ONE')]) { byCode.put(p.ProductCode, p); }

Product2 cpqSub = new Product2(Name = 'P-CPQ-SUB', ProductCode = 'P-CPQ-SUB', IsActive = true,
    Description = 'MIGTEST CPQ subscription product',
    SBQQ__SubscriptionType__c = 'Renewable', SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionTerm__c = 12,
    SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance', SBQQ__BillingFrequency__c = 'Annual');
Product2 cpqOne = new Product2(Name = 'P-CPQ-ONE', ProductCode = 'P-CPQ-ONE', IsActive = true,
    Description = 'MIGTEST CPQ one-time product',
    SBQQ__SubscriptionType__c = 'One-time', SBQQ__ChargeType__c = 'One-Time');       // D-30: must be explicit
Product2 cpqUnm = new Product2(Name = 'P-CPQ-UNMAPPED', ProductCode = 'P-CPQ-UNMAPPED', IsActive = true,
    Description = 'MIGTEST CPQ product with NO RCA mapping (Q2)',
    SBQQ__SubscriptionType__c = 'One-time', SBQQ__ChargeType__c = 'One-Time');
for (Product2 p : new List<Product2>{ cpqSub, cpqOne, cpqUnm }) { if (byCode.containsKey(p.ProductCode)) { p.Id = byCode.get(p.ProductCode).Id; } }
upsert new List<Product2>{ cpqSub, cpqOne, cpqUnm };

Product2 rcaSub = new Product2(Name = 'P-RCA-SUB', ProductCode = 'P-RCA-SUB', IsActive = true,
    Description = 'MIGTEST RCA subscription product (Term Annual)', Legacy_CPQ_Product__c = cpqSub.Id);
Product2 rcaOne = new Product2(Name = 'P-RCA-ONE', ProductCode = 'P-RCA-ONE', IsActive = true,
    Description = 'MIGTEST RCA one-time product', Legacy_CPQ_Product__c = cpqOne.Id,
    SBQQ__SubscriptionType__c = 'One-time', SBQQ__ChargeType__c = 'One-Time');
for (Product2 p : new List<Product2>{ rcaSub, rcaOne }) { if (byCode.containsKey(p.ProductCode)) { p.Id = byCode.get(p.ProductCode).Id; } }
upsert new List<Product2>{ rcaSub, rcaOne };

// ---------- Selling model options (exactly 1 default per RCA product) ----------
Map<Id, ProductSellingModelOption> psmoByProduct = new Map<Id, ProductSellingModelOption>();
for (ProductSellingModelOption o : [SELECT Id, Product2Id FROM ProductSellingModelOption WHERE Product2Id IN :new List<Id>{ rcaSub.Id, rcaOne.Id }]) { psmoByProduct.put(o.Product2Id, o); }
List<ProductSellingModelOption> newPsmo = new List<ProductSellingModelOption>();
if (!psmoByProduct.containsKey(rcaSub.Id)) { newPsmo.add(new ProductSellingModelOption(Product2Id = rcaSub.Id, ProductSellingModelId = PSM_TERM_AN, ProrationPolicyId = PRORATION, IsDefault = true)); }
if (!psmoByProduct.containsKey(rcaOne.Id)) { newPsmo.add(new ProductSellingModelOption(Product2Id = rcaOne.Id, ProductSellingModelId = PSM_ONETIME, IsDefault = true)); }
insert newPsmo;

// ---------- Standard price book entries (USD) ----------
// key = product|psm
Map<String, PricebookEntry> pbeByKey = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, ProductSellingModelId FROM PricebookEntry WHERE Pricebook2Id = :STD_PB AND CurrencyIsoCode = 'USD' AND Product2Id IN :new List<Id>{ cpqSub.Id, cpqOne.Id, cpqUnm.Id, rcaSub.Id, rcaOne.Id }]) {
    pbeByKey.put(e.Product2Id + '|' + e.ProductSellingModelId, e);
}
List<PricebookEntry> newPbe = new List<PricebookEntry>();
Map<String, PricebookEntry> wanted = new Map<String, PricebookEntry>{
    cpqSub.Id + '|null' => new PricebookEntry(Product2Id = cpqSub.Id, Pricebook2Id = STD_PB, CurrencyIsoCode = 'USD', UnitPrice = 100, IsActive = true),
    cpqOne.Id + '|null' => new PricebookEntry(Product2Id = cpqOne.Id, Pricebook2Id = STD_PB, CurrencyIsoCode = 'USD', UnitPrice = 500, IsActive = true),
    cpqUnm.Id + '|null' => new PricebookEntry(Product2Id = cpqUnm.Id, Pricebook2Id = STD_PB, CurrencyIsoCode = 'USD', UnitPrice = 200, IsActive = true),
    rcaSub.Id + '|' + PSM_TERM_AN => new PricebookEntry(Product2Id = rcaSub.Id, Pricebook2Id = STD_PB, CurrencyIsoCode = 'USD', UnitPrice = 100, IsActive = true, ProductSellingModelId = PSM_TERM_AN),
    rcaOne.Id + '|' + PSM_ONETIME => new PricebookEntry(Product2Id = rcaOne.Id, Pricebook2Id = STD_PB, CurrencyIsoCode = 'USD', UnitPrice = 500, IsActive = true, ProductSellingModelId = PSM_ONETIME)
};
for (String k : wanted.keySet()) { if (!pbeByKey.containsKey(k)) { newPbe.add(wanted.get(k)); } }
insert newPbe;

// ---------- Account / Opportunity / Contact ----------
List<Account> accs = [SELECT Id FROM Account WHERE Name = 'MIGTEST Account' LIMIT 1];
Account acc;
if (accs.isEmpty()) {
    acc = new Account(Name = 'MIGTEST Account',
        BillingStreet = '1 Migration Way', BillingCity = 'Pune', BillingState = 'Maharashtra', BillingPostalCode = '411001', BillingCountry = 'India',
        ShippingStreet = '2 Shipping Lane', ShippingCity = 'Mumbai', ShippingState = 'Maharashtra', ShippingPostalCode = '400001', ShippingCountry = 'India');
    insert acc;   // the org's AccountTrigger auto-creates the Opportunity 'MIGTEST Account-Claude'
} else { acc = accs[0]; }

List<Opportunity> opps = [SELECT Id, Pricebook2Id FROM Opportunity WHERE AccountId = :acc.Id ORDER BY CreatedDate LIMIT 1];
Opportunity opp;
if (opps.isEmpty()) {
    opp = new Opportunity(Name = 'MIGTEST Account-Claude', AccountId = acc.Id, StageName = 'Prospecting', CloseDate = Date.today().addDays(30), Pricebook2Id = STD_PB);
    insert opp;
} else {
    opp = opps[0];
    if (opp.Pricebook2Id != STD_PB) { opp.Pricebook2Id = STD_PB; update opp; }
}

List<Contact> cons = [SELECT Id FROM Contact WHERE AccountId = :acc.Id AND LastName = 'MIGTEST Contact' LIMIT 1];
Contact con;
if (cons.isEmpty()) {
    con = new Contact(AccountId = acc.Id, FirstName = 'Migration', LastName = 'MIGTEST Contact', Email = 'migtest.contact@example.com', Phone = '+91 20 0000 0001', Fax = '+91 20 0000 0002');
    insert con;
} else { con = cons[0]; }

System.debug(LoggingLevel.ERROR, 'SEED products: CPQ-SUB=' + cpqSub.Id + ' CPQ-ONE=' + cpqOne.Id + ' CPQ-UNMAPPED=' + cpqUnm.Id + ' RCA-SUB=' + rcaSub.Id + ' RCA-ONE=' + rcaOne.Id);
System.debug(LoggingLevel.ERROR, 'SEED new PSMO=' + newPsmo.size() + ' new PBE=' + newPbe.size());
System.debug(LoggingLevel.ERROR, 'SEED account=' + acc.Id + ' opportunity=' + opp.Id + ' contact=' + con.Id);
System.debug(LoggingLevel.ERROR, 'PHASE 4 CATALOG SEED: DONE');
