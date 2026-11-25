// Phase 12, E6: seed 25 valid CPQ quotes on a SEPARATE account "MIGTEST Volume Account" (D-63), priced by the CPQ calculator.
// Needs the Phase 4 catalog (P-CPQ-SUB / P-CPQ-ONE). Idempotent: removes earlier volume quotes first.
//   sf apex run --file scripts/apex/phase12_seed_volume.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
// Slicing for large runs (scripts/phase12/Seed-Volume.ps1 rewrites these 3 lines per slice). Defaults = the original 25-quote seed.
final Integer START = 1;
final Integer COUNT = 25;
final Boolean RESET = true;
Id stdPb = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;

List<Account> accs = [SELECT Id FROM Account WHERE Name = 'MIGTEST Volume Account' LIMIT 1];
Account acc;
if (accs.isEmpty()) { acc = new Account(Name = 'MIGTEST Volume Account', BillingCity = 'Pune', BillingCountry = 'India'); insert acc; }
else { acc = accs[0]; }
List<Opportunity> opps = [SELECT Id, Pricebook2Id FROM Opportunity WHERE AccountId = :acc.Id ORDER BY CreatedDate LIMIT 1];
Opportunity opp;
if (opps.isEmpty()) { opp = new Opportunity(Name = 'MIGTEST Volume Account-Claude', AccountId = acc.Id, StageName = 'Prospecting', CloseDate = Date.today().addDays(30), Pricebook2Id = stdPb); insert opp; }
else { opp = opps[0]; if (opp.Pricebook2Id != stdPb) { opp.Pricebook2Id = stdPb; update opp; } }

// reset earlier volume quotes (first slice only)
List<SBQQ__Quote__c> old = RESET ? [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc.Id] : new List<SBQQ__Quote__c>();
if (!old.isEmpty()) {
    Set<String> keys = new Set<String>();
    for (SBQQ__Quote__c q : old) { keys.add(String.valueOf(q.Id)); }
    delete [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :keys];
    delete [SELECT Id FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys];
    SBQQ.TriggerControl.disable();
    try { delete old; } finally { SBQQ.TriggerControl.enable(); }
}

Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, UnitPrice, Product2Id, Product2.ProductCode FROM PricebookEntry
                         WHERE Pricebook2Id = :stdPb AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null
                         AND Product2.ProductCode IN ('P-CPQ-SUB', 'P-CPQ-ONE')]) { pbe.put(e.Product2.ProductCode, e); }

List<SBQQ__Quote__c> quotes = new List<SBQQ__Quote__c>();
for (Integer i = START; i < START + COUNT; i++) {
    quotes.add(new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = false,
        SBQQ__Account__c = acc.Id, SBQQ__Opportunity2__c = opp.Id, SBQQ__PricebookId__c = stdPb, SBQQ__PriceBook__c = stdPb,
        CurrencyIsoCode = 'USD', SBQQ__StartDate__c = Date.newInstance(2026, 12, 1), SBQQ__SubscriptionTerm__c = 12,
        SBQQ__ExpirationDate__c = Date.newInstance(2026, 12, 31), SBQQ__PaymentTerms__c = 'Net 30',
        SBQQ__BillingName__c = 'MIGTEST V' + String.valueOf(i).leftPad(3, '0')));
}
insert quotes;

List<SBQQ__QuoteLine__c> lines = new List<SBQQ__QuoteLine__c>();
for (Integer i = 0; i < quotes.size(); i++) {
    Integer n = Math.mod(START + i - 1, 25) + 1;   // 1..25, same quantities as the 25-quote run
    Integer qty = (n == 13) ? 26 : n;              // never 13 (keeps clear of the Q5 rule)
    PricebookEntry s = pbe.get('P-CPQ-SUB'), o = pbe.get('P-CPQ-ONE');
    lines.add(new SBQQ__QuoteLine__c(SBQQ__Quote__c = quotes[i].Id, SBQQ__Product__c = s.Product2Id, SBQQ__PricebookEntryId__c = s.Id,
        SBQQ__Number__c = 1, SBQQ__Quantity__c = qty, SBQQ__ListPrice__c = s.UnitPrice, SBQQ__OriginalPrice__c = s.UnitPrice,
        SBQQ__ChargeType__c = 'Recurring', SBQQ__BillingType__c = 'Advance', SBQQ__BillingFrequency__c = 'Annual',
        SBQQ__SubscriptionPricing__c = 'Fixed Price', SBQQ__SubscriptionBase__c = 'List', SBQQ__DefaultSubscriptionTerm__c = 12,
        SBQQ__SubscriptionTerm__c = 12, SBQQ__PricingMethod__c = 'List'));
    lines.add(new SBQQ__QuoteLine__c(SBQQ__Quote__c = quotes[i].Id, SBQQ__Product__c = o.Product2Id, SBQQ__PricebookEntryId__c = o.Id,
        SBQQ__Number__c = 2, SBQQ__Quantity__c = 1, SBQQ__ListPrice__c = o.UnitPrice, SBQQ__OriginalPrice__c = o.UnitPrice,
        SBQQ__ChargeType__c = 'One-Time', SBQQ__PricingMethod__c = 'List'));
}
insert lines;
System.debug(LoggingLevel.ERROR, 'VOLUME seeded ' + quotes.size() + ' quotes / ' + lines.size() + ' lines on account ' + acc.Id);
