// Phase 33 fixtures: CPQ amendments for K15..K20 (phase33_seed_quotes.apex), through the CPQ ContractAmender like
// phase30_changes.apex. ONE action per run; prints "P33 CHANGES action=<action> fixture=<fixture> step=<n>":
//   amend-create : ContractAmender for the next planned amendment (the previous one must be ordered and contracted)
//   amend-label  : apply the change on the calculated amendment quote and label it "MIGTEST P23 <fixture> AMEND<n>",
//                  so phase23_advance.apex orders / redates / activates / contracts it
//   idle
//   K15 PIN-UP     : from 2026-07-01 P-CPQ-SUB 10 -> 15
//   K16 PIN-DOWN   : from 2026-07-01 P-CPQ-SUB 10 -> 7
//   K17 PIN-NEW    : from 2026-07-01 + MIG19C-SUB x2 (recurring, co-termed) + P-CPQ-ONE x1
//   K18 PIN-CANCEL : from 2026-09-01 P-CPQ-SUB 5 -> 0
//   K19 PIN-MULTI  : from 2026-04-01 P-CPQ-SUB 10 -> 15; then from 2026-10-01 -> 0
//   K23 PIN-FEB    : from 2027-02-01 P-CPQ-SUB 10 -> 15 (contract ends 2027-02-28: one month). (K20 ended 2026-02-28;
//                    CPQ can't amend an ended contract: "The End Date must come after the Start Date", so it is left alone)
//   K21 QAMEND-UP  : amendment QUOTE only (left Draft): from 2026-07-01 P-CPQ-SUB 10 -> 15
//   K22 QAMEND-MIX : amendment QUOTE only (left Draft): from 2026-09-01 P-CPQ-SUB 10 -> 7, + MIG19C-SUB x2 + P-CPQ-ONE x1
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String PREFIX = 'MIGTEST P23 ';
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 23' LIMIT 1].Id;
Map<String, List<Date>> plan = new Map<String, List<Date>>{
    'K15 PIN-UP' => new List<Date>{ Date.newInstance(2026, 7, 1) },
    'K16 PIN-DOWN' => new List<Date>{ Date.newInstance(2026, 7, 1) },
    'K17 PIN-NEW' => new List<Date>{ Date.newInstance(2026, 7, 1) },
    'K18 PIN-CANCEL' => new List<Date>{ Date.newInstance(2026, 9, 1) },
    'K19 PIN-MULTI' => new List<Date>{ Date.newInstance(2026, 4, 1), Date.newInstance(2026, 10, 1) },
    'K23 PIN-FEB' => new List<Date>{ Date.newInstance(2027, 2, 1) },
    'K21 QAMEND-UP' => new List<Date>{ Date.newInstance(2026, 7, 1) },
    'K22 QAMEND-MIX' => new List<Date>{ Date.newInstance(2026, 9, 1) }
};
// Quote-test fixtures: the amendment quote is labelled "MIGTEST P33 <fixture> AMEND-Q" and never ordered.
Set<String> quoteOnly = new Set<String>{ 'K21 QAMEND-UP', 'K22 QAMEND-MIX' };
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
    if (last != null && !last.SBQQ__Uncalculated__c && (last.SBQQ__BillingName__c == null       // CPQ defaults it to the account name "MIGTEST Phase 23"
            || !(last.SBQQ__BillingName__c.startsWith(PREFIX) || last.SBQQ__BillingName__c.startsWith('MIGTEST P33 ')))) {
        action = 'amend-label'; fixture = k; step = n;
        last.SBQQ__BillingName__c = quoteOnly.contains(k) ? 'MIGTEST P33 ' + k + ' AMEND-Q' : PREFIX + k + ' AMEND' + n;
        last.SBQQ__StartDate__c = plan.get(k)[n - 1];
        last.SBQQ__Primary__c = true;
        update last;
        List<SBQQ__QuoteLine__c> lines = [SELECT Id, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c FROM SBQQ__QuoteLine__c
                                          WHERE SBQQ__Quote__c = :last.Id];
        List<SBQQ__QuoteLine__c> changed = new List<SBQQ__QuoteLine__c>();
        for (SBQQ__QuoteLine__c l : lines) {
            if (l.SBQQ__Product__r.ProductCode != 'P-CPQ-SUB') { continue; }
            if (k == 'K15 PIN-UP' || k == 'K23 PIN-FEB' || k == 'K21 QAMEND-UP') { l.SBQQ__Quantity__c = 15; changed.add(l); }
            if (k == 'K16 PIN-DOWN' || k == 'K22 QAMEND-MIX') { l.SBQQ__Quantity__c = 7; changed.add(l); }
            if (k == 'K18 PIN-CANCEL') { l.SBQQ__Quantity__c = 0; changed.add(l); }
            if (k == 'K19 PIN-MULTI') { l.SBQQ__Quantity__c = n == 1 ? 15 : 0; changed.add(l); }
        }
        update changed;
        if (k == 'K17 PIN-NEW' || k == 'K22 QAMEND-MIX') {
            Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
            List<SBQQ__QuoteLine__c> added = new List<SBQQ__QuoteLine__c>();
            for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
                    AND CurrencyIsoCode = 'USD' AND ProductSellingModelId = null AND Product2.ProductCode IN ('P-CPQ-ONE', 'MIG19C-SUB')]) {
                Boolean recurring = e.Product2.ProductCode == 'MIG19C-SUB';
                SBQQ__QuoteLine__c l = new SBQQ__QuoteLine__c(SBQQ__Quote__c = last.Id, SBQQ__Product__c = e.Product2Id,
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
    } else if (n < plan.get(k).size()) {
        Boolean previousDone = true;
        if (last != null) {
            List<Order> o = [SELECT Id, SBQQ__Contracted__c FROM Order WHERE SBQQ__Quote__c = :last.Id];
            previousDone = !o.isEmpty() && o[0].SBQQ__Contracted__c
                && [SELECT COUNT() FROM OrderItem WHERE OrderId = :o[0].Id AND SBQQ__Subscription__c = null AND SBQQ__Asset__c = null] == 0;
        }
        if (previousDone) {
            action = 'amend-create'; fixture = k; step = n + 1;
            String model = SBQQ.ServiceRouter.load('SBQQ.ContractManipulationAPI.ContractAmender', contractId, null);
            System.debug(LoggingLevel.ERROR, 'P33 AMENDER returned ' + (model == null ? 'null' : String.valueOf(model.length()) + ' chars'));
        }
    }
}
System.debug(LoggingLevel.ERROR, 'P33 CHANGES action=' + action + ' fixture=' + fixture + ' step=' + step);
