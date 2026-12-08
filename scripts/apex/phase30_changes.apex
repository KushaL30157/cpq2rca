// Phase 30 fixtures: CPQ amendments for K13 (bundle) and K14 (two amendments in sequence), through the CPQ ContractAmender
// like phase23_changes.apex. ONE action per run; prints "P30 CHANGES action=<action> fixture=<fixture> step=<n>":
//   amend-create : ContractAmender for the next planned amendment (the previous one must be ordered, contracted and
//                  have produced its subscriptions)
//   amend-label  : apply the change on the calculated amendment quote and label it "MIGTEST P23 <fixture> AMEND<n>",
//                  so phase23_advance.apex orders / redates / activates / contracts it
//   idle
//   K13 BUNDLE-AMEND : from 2026-07-01 a second device (MIG23-DEV) under the suite; from 2026-09-01 licence (MIG23-LIC) 5 -> 8
//                      (a quantity edit and a new option line in ONE CPQ step loses the quantity edit: CPQ resets it)
//   K14 MULTI-AMEND  : from 2026-04-01 P-CPQ-SUB 10 -> 15; then from 2026-10-01 -> 0 (cancel)
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String PREFIX = 'MIGTEST P23 ';
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 23' LIMIT 1].Id;
Map<String, List<Date>> plan = new Map<String, List<Date>>{
    'K13 BUNDLE-AMEND' => new List<Date>{ Date.newInstance(2026, 7, 1), Date.newInstance(2026, 9, 1) },
    'K14 MULTI-AMEND' => new List<Date>{ Date.newInstance(2026, 4, 1), Date.newInstance(2026, 10, 1) }
};
String action = 'idle', fixture = '';
Integer step = 0;
for (String k : plan.keySet()) {
    if (action != 'idle') { break; }
    List<Contract> cs = [SELECT Id, (SELECT Id FROM SBQQ__Subscriptions__r LIMIT 1) FROM Contract WHERE AccountId = :acc
                         AND SBQQ__Quote__r.SBQQ__BillingName__c = :(PREFIX + k)];
    if (cs.isEmpty() || cs[0].SBQQ__Subscriptions__r.isEmpty()) { continue; }
    Id contractId = cs[0].Id;
    List<SBQQ__Quote__c> amendments = [SELECT Id, SBQQ__BillingName__c, SBQQ__Uncalculated__c, SBQQ__Ordered__c FROM SBQQ__Quote__c
                                       WHERE SBQQ__Type__c = 'Amendment' AND SBQQ__MasterContract__c = :contractId ORDER BY CreatedDate];
    Integer n = amendments.size();
    SBQQ__Quote__c last = n == 0 ? null : amendments[n - 1];
    if (last != null && !last.SBQQ__Uncalculated__c && (last.SBQQ__BillingName__c == null || !last.SBQQ__BillingName__c.startsWith(PREFIX))) {
        action = 'amend-label'; fixture = k; step = n;
        last.SBQQ__BillingName__c = PREFIX + k + ' AMEND' + n;
        last.SBQQ__StartDate__c = plan.get(k)[n - 1];
        last.SBQQ__Primary__c = true;
        update last;
        List<SBQQ__QuoteLine__c> lines = [SELECT Id, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c, SBQQ__Number__c FROM SBQQ__QuoteLine__c
                                          WHERE SBQQ__Quote__c = :last.Id];
        List<SBQQ__QuoteLine__c> changed = new List<SBQQ__QuoteLine__c>();
        SBQQ__QuoteLine__c suite;
        for (SBQQ__QuoteLine__c l : lines) {
            String code = l.SBQQ__Product__r.ProductCode;
            if (code == 'MIG23-SUITE') { suite = l; }
            if (k == 'K13 BUNDLE-AMEND' && code == 'MIG23-LIC' && n == 2) { l.SBQQ__Quantity__c = 8; changed.add(l); }
            if (k == 'K14 MULTI-AMEND' && code == 'P-CPQ-SUB') { l.SBQQ__Quantity__c = n == 1 ? 15 : 0; changed.add(l); }
        }
        update changed;
        if (k == 'K13 BUNDLE-AMEND' && n == 1) {
            System.assert(suite != null, 'Amendment quote has no MIG23-SUITE line');
            Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
            PricebookEntry dev = [SELECT Id, Product2Id, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book AND CurrencyIsoCode = 'USD'
                                  AND ProductSellingModelId = null AND Product2.ProductCode = 'MIG23-DEV' LIMIT 1];
            Id opt = [SELECT Id FROM SBQQ__ProductOption__c WHERE SBQQ__ConfiguredSKU__r.ProductCode = 'MIG23-SUITE'
                      AND SBQQ__OptionalSKU__r.ProductCode = 'MIG23-DEV' LIMIT 1].Id;
            insert new SBQQ__QuoteLine__c(SBQQ__Quote__c = last.Id, SBQQ__Product__c = dev.Product2Id, SBQQ__PricebookEntryId__c = dev.Id,
                SBQQ__Number__c = lines.size() + 1, SBQQ__Quantity__c = 1, SBQQ__ListPrice__c = dev.UnitPrice,
                SBQQ__OriginalPrice__c = dev.UnitPrice, SBQQ__PricingMethod__c = 'List', SBQQ__ChargeType__c = 'One-Time',
                SBQQ__RequiredBy__c = suite.Id, SBQQ__ProductOption__c = opt, SBQQ__OptionLevel__c = 1,
                SBQQ__OptionType__c = 'Component', SBQQ__Bundled__c = false);
        }
    } else if (n < plan.get(k).size()) {
        Boolean previousDone = true;
        if (last != null) {
            List<Order> o = [SELECT Id, SBQQ__Contracted__c FROM Order WHERE SBQQ__Quote__c = :last.Id];
            // CPQ has finished contracting when every line of that order has its subscription (recurring) or asset (one-time)
            previousDone = !o.isEmpty() && o[0].SBQQ__Contracted__c
                && [SELECT COUNT() FROM OrderItem WHERE OrderId = :o[0].Id AND SBQQ__Subscription__c = null AND SBQQ__Asset__c = null] == 0;
        }
        if (previousDone) {
            action = 'amend-create'; fixture = k; step = n + 1;
            String model = SBQQ.ServiceRouter.load('SBQQ.ContractManipulationAPI.ContractAmender', contractId, null);
            System.debug(LoggingLevel.ERROR, 'P30 AMENDER returned ' + (model == null ? 'null' : String.valueOf(model.length()) + ' chars'));
        }
    }
}
System.debug(LoggingLevel.ERROR, 'P30 CHANGES action=' + action + ' fixture=' + fixture + ' step=' + step);
