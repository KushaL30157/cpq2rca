// Phase 23: create the amendment and renewal transactions on contracted Phase 23 fixtures, through the CPQ APIs a user's
// Amend / Renew buttons use. Each run does ONE action and prints "P23 CHANGES action=<action> fixture=<fixture>":
//   amend-create : ContractAmender for the next fixture contract without an amendment quote (CPQ creates opp + quote)
//   amend-label  : set the effective date and the quantity changes on a calculated amendment quote, and label it
//                  "MIGTEST P23 <fixture> AMEND" so phase23_advance.apex orders / activates / contracts it
//   renew-flag   : SBQQ__RenewalQuoted__c = true on the K11 contract (CPQ creates the renewal opp + quote asynchronously)
//   renew-label  : label the calculated renewal quote "MIGTEST P23 K11 RENEWAL-Q" so phase23_advance.apex orders it
//   idle         : nothing to do (CPQ may still be working)
//   sf apex run --file scripts/apex/phase23_changes.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String PREFIX = 'MIGTEST P23 ';
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 23' LIMIT 1].Id;
// fixture -> amendment effective date
Map<String, Date> amendments = new Map<String, Date>{
    'K07 AMEND-UP' => Date.newInstance(2026, 7, 1), 'K08 AMEND-DOWN' => Date.newInstance(2026, 7, 1),
    'K09 AMEND-NEW' => Date.newInstance(2026, 7, 1), 'K10 CANCEL' => Date.newInstance(2026, 9, 1)
};
Map<String, Contract> contracts = new Map<String, Contract>();
for (Contract c : [SELECT Id, SBQQ__RenewalQuoted__c, SBQQ__Quote__r.SBQQ__BillingName__c,
        (SELECT Id FROM SBQQ__Subscriptions__r LIMIT 1) FROM Contract WHERE AccountId = :acc
        AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%' ORDER BY ContractNumber]) {
    String k = c.SBQQ__Quote__r.SBQQ__BillingName__c.removeStart(PREFIX);
    if (!c.SBQQ__Subscriptions__r.isEmpty() && !contracts.containsKey(k)) { contracts.put(k, c); }
}
Map<Id, SBQQ__Quote__c> amendQuotes = new Map<Id, SBQQ__Quote__c>();   // master contract -> amendment quote
for (SBQQ__Quote__c q : [SELECT Id, SBQQ__MasterContract__c, SBQQ__BillingName__c, SBQQ__Uncalculated__c FROM SBQQ__Quote__c
        WHERE SBQQ__Account__c = :acc AND SBQQ__Type__c = 'Amendment' AND SBQQ__MasterContract__c != null]) {
    amendQuotes.put(q.SBQQ__MasterContract__c, q);
}
String action = 'idle';
String fixture = '';

// 1. Label (and change) a calculated amendment quote.
for (String k : amendments.keySet()) {
    if (action != 'idle' || !contracts.containsKey(k)) { continue; }
    SBQQ__Quote__c q = amendQuotes.get(contracts.get(k).Id);
    if (q == null || q.SBQQ__Uncalculated__c || (q.SBQQ__BillingName__c != null && q.SBQQ__BillingName__c.startsWith(PREFIX))) { continue; }
    action = 'amend-label';
    fixture = k;
    q.SBQQ__BillingName__c = PREFIX + k + ' AMEND';
    q.SBQQ__StartDate__c = amendments.get(k);
    q.SBQQ__Primary__c = true;
    update q;
    List<SBQQ__QuoteLine__c> lines = [SELECT Id, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c FROM SBQQ__QuoteLine__c
        WHERE SBQQ__Quote__c = :q.Id];
    List<SBQQ__QuoteLine__c> changed = new List<SBQQ__QuoteLine__c>();
    for (SBQQ__QuoteLine__c l : lines) {
        if (l.SBQQ__Product__r.ProductCode != 'P-CPQ-SUB') { continue; }
        if (k == 'K07 AMEND-UP') { l.SBQQ__Quantity__c = 15; changed.add(l); }       // +5
        if (k == 'K08 AMEND-DOWN') { l.SBQQ__Quantity__c = 7; changed.add(l); }      // -3
        if (k == 'K10 CANCEL') { l.SBQQ__Quantity__c = 0; changed.add(l); }          // cancel the subscription
    }
    update changed;
    if (k == 'K09 AMEND-NEW') {                                                     // net-new products, co-termed
        Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
        List<SBQQ__QuoteLine__c> added = new List<SBQQ__QuoteLine__c>();
        for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
                AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND Product2.ProductCode IN ('P-CPQ-ONE', 'MIG19C-SUB')]) {
            Boolean recurring = e.Product2.ProductCode == 'MIG19C-SUB';
            SBQQ__QuoteLine__c l = new SBQQ__QuoteLine__c(SBQQ__Quote__c = q.Id, SBQQ__Product__c = e.Product2Id,
                SBQQ__PricebookEntryId__c = e.Id, SBQQ__Number__c = lines.size() + added.size() + 1,
                SBQQ__Quantity__c = recurring ? 2 : 1, SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice,
                SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = recurring ? 'Recurring' : 'One-Time');
            if (recurring) {
                l.SBQQ__BillingType__c = 'Advance'; l.SBQQ__SubscriptionPricing__c = 'Fixed Price';
                l.SBQQ__SubscriptionBase__c = 'List'; l.SBQQ__DefaultSubscriptionTerm__c = 12;
            }
            added.add(l);
        }
        System.assertEquals(2, added.size(), 'Missing P-CPQ-ONE / MIG19C-SUB entries');
        insert added;
    }
}
// 2. Create the next amendment quote.
for (String k : amendments.keySet()) {
    if (action != 'idle' || !contracts.containsKey(k) || amendQuotes.containsKey(contracts.get(k).Id)) { continue; }
    action = 'amend-create';
    fixture = k;
    String model = SBQQ.ServiceRouter.load('SBQQ.ContractManipulationAPI.ContractAmender', contracts.get(k).Id, null);
    System.debug(LoggingLevel.ERROR, 'P23 AMENDER returned ' + (model == null ? 'null' : String.valueOf(model.length()) + ' chars'));
}
// 3. Renewal of K11.
Contract k11 = contracts.get('K11 RENEWAL');
if (action == 'idle' && k11 != null) {
    List<SBQQ__Quote__c> renewals = [SELECT Id, SBQQ__BillingName__c, SBQQ__Uncalculated__c FROM SBQQ__Quote__c
        WHERE SBQQ__Type__c = 'Renewal' AND SBQQ__Opportunity2__r.SBQQ__RenewedContract__c = :k11.Id];
    if (!k11.SBQQ__RenewalQuoted__c && renewals.isEmpty()) {
        action = 'renew-flag';
        fixture = 'K11 RENEWAL';
        k11.SBQQ__RenewalQuoted__c = true;
        update k11;
    } else if (renewals.size() == 1 && !renewals[0].SBQQ__Uncalculated__c
            && (renewals[0].SBQQ__BillingName__c == null || !renewals[0].SBQQ__BillingName__c.startsWith(PREFIX))) {
        action = 'renew-label';
        fixture = 'K11 RENEWAL';
        renewals[0].SBQQ__BillingName__c = PREFIX + 'K11 RENEWAL-Q';
        renewals[0].SBQQ__Primary__c = true;
        update renewals[0];
    }
}
System.debug(LoggingLevel.ERROR, 'P23 CHANGES action=' + action + ' fixture=' + fixture);
