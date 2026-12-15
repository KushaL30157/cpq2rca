// Showcase catalog: the CPQ amendments behind the contract cases and the amendment-quote cases, through the CPQ
// ContractAmender (same flow as scripts/apex/phase33_changes.apex). ONE action per run; prints
// "SC CHANGES action=<action> case=<case> step=<n>":
//   amend-create : ContractAmender for the next planned amendment (the previous one must be ordered and contracted)
//   amend-label  : apply the change on the calculated amendment quote. Contract cases: label it 'MIGTEST SC C <case> AMEND<n>'
//                  so advance.apex orders / activates / contracts it. Quote cases: label it 'MIGTEST SC A <case>', set its
//                  Migration_Test_Case__c and leave it Draft (it is what the Quotes tab migrates).
//   idle
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Showcase' LIMIT 1].Id;
// case -> amendment start dates (one per amendment, in order)
Map<String, List<Date>> plan = new Map<String, List<Date>>{
    'TC-02' => new List<Date>{ Date.newInstance(2026, 7, 1) },                                  // 10 -> 15
    'TC-03' => new List<Date>{ Date.newInstance(2026, 7, 1) },                                  // 10 -> 7
    'TC-04' => new List<Date>{ Date.newInstance(2026, 7, 1) },                                  // + MIG19C-SUB x2 + P-CPQ-ONE x1
    'TC-05' => new List<Date>{ Date.newInstance(2026, 9, 1) },                                  // 5 -> 0
    'TC-06' => new List<Date>{ Date.newInstance(2026, 4, 1), Date.newInstance(2026, 10, 1) },   // 10 -> 15, then -> 0
    'TC-07' => new List<Date>{ Date.newInstance(2027, 2, 1) },                                  // 10 -> 15 for February only
    'TC-11' => new List<Date>{ Date.newInstance(2026, 7, 1) },                                  // MDQ ramp +2 from July: 10 -> 12, 15 -> 17
    'TQ-05' => new List<Date>{ Date.newInstance(2026, 7, 1) },                                  // quote: 10 -> 15
    'TQ-06' => new List<Date>{ Date.newInstance(2026, 9, 1) },                                  // quote: 10 -> 7 + new products
    'TQ-07' => new List<Date>{ Date.newInstance(2026, 9, 1) },                                  // quote: 10 -> 0
    'TQ-11' => new List<Date>{ Date.newInstance(2026, 7, 1) }                                   // quote: 10 -> 15, base not migrated
};
Map<String, String> quoteLabels = new Map<String, String>{
    'TQ-05' => 'TQ-05 Amendment quote: increase 10 to 15',
    'TQ-06' => 'TQ-06 Amendment quote: decrease 10 to 7 + new products',
    'TQ-07' => 'TQ-07 Amendment quote: cancel 10 to 0',
    'TQ-11' => 'TQ-11 Amendment quote, base contract not migrated (expected fail)'
};
String action = 'idle', theCase = '';
Integer step = 0;
for (String k : plan.keySet()) {
    if (action != 'idle') { break; }
    List<Contract> cs = [SELECT Id, (SELECT Id FROM SBQQ__Subscriptions__r LIMIT 1) FROM Contract WHERE AccountId = :acc
                         AND SBQQ__Quote__r.SBQQ__BillingName__c = :('MIGTEST SC C ' + k)];
    if (cs.isEmpty() || cs[0].SBQQ__Subscriptions__r.isEmpty()) { continue; }
    Id contractId = cs[0].Id;
    List<SBQQ__Quote__c> amendments = [SELECT Id, SBQQ__BillingName__c, SBQQ__Uncalculated__c FROM SBQQ__Quote__c
                                       WHERE SBQQ__Type__c = 'Amendment' AND SBQQ__MasterContract__c = :contractId ORDER BY CreatedDate];
    Integer n = amendments.size();
    SBQQ__Quote__c last = n == 0 ? null : amendments[n - 1];
    Boolean quoteOnly = quoteLabels.containsKey(k);
    if (last != null && !last.SBQQ__Uncalculated__c
            && (last.SBQQ__BillingName__c == null || !last.SBQQ__BillingName__c.startsWith('MIGTEST SC '))) {
        action = 'amend-label'; theCase = k; step = n;
        last.SBQQ__BillingName__c = quoteOnly ? 'MIGTEST SC A ' + k : 'MIGTEST SC C ' + k + ' AMEND' + n;
        last.Migration_Test_Case__c = quoteOnly ? quoteLabels.get(k) : null;
        last.SBQQ__StartDate__c = plan.get(k)[n - 1];
        last.SBQQ__Primary__c = true;
        update last;
        List<SBQQ__QuoteLine__c> lines = [SELECT Id, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c, SBQQ__SegmentIndex__c
                                          FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :last.Id];
        List<SBQQ__QuoteLine__c> changed = new List<SBQQ__QuoteLine__c>();
        for (SBQQ__QuoteLine__c l : lines) {
            // TC-11: +2 on EVERY segment of the MDQ ramp (Year 1 10 -> 12, Year 2 15 -> 17). CPQ orders only the changed
            // segments and refuses to activate an order with part of a series ("partially segmented order items").
            if (k == 'TC-11' && l.SBQQ__Product__r.ProductCode == 'MIG20-CPQ-MDQ') {
                l.SBQQ__Quantity__c = l.SBQQ__SegmentIndex__c == 1 ? 12 : 17; changed.add(l);
            }
            if (l.SBQQ__Product__r.ProductCode != 'P-CPQ-SUB') { continue; }
            if (k == 'TC-02' || k == 'TC-07' || k == 'TQ-05' || k == 'TQ-11') { l.SBQQ__Quantity__c = 15; changed.add(l); }
            if (k == 'TC-03' || k == 'TQ-06') { l.SBQQ__Quantity__c = 7; changed.add(l); }
            if (k == 'TC-05' || k == 'TQ-07') { l.SBQQ__Quantity__c = 0; changed.add(l); }
            if (k == 'TC-06') { l.SBQQ__Quantity__c = n == 1 ? 15 : 0; changed.add(l); }
        }
        update changed;
        if (k == 'TC-04' || k == 'TQ-06') {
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
            List<Order> o = [SELECT Id, SBQQ__Contracted__c FROM Order WHERE SBQQ__Quote__c = :last.Id AND Legacy_CPQ_Order__c = null];
            previousDone = !o.isEmpty() && o[0].SBQQ__Contracted__c
                && [SELECT COUNT() FROM OrderItem WHERE OrderId = :o[0].Id AND SBQQ__Subscription__c = null AND SBQQ__Asset__c = null] == 0;
        }
        if (previousDone) {
            action = 'amend-create'; theCase = k; step = n + 1;
            String model = SBQQ.ServiceRouter.load('SBQQ.ContractManipulationAPI.ContractAmender', contractId, null);
            System.debug(LoggingLevel.ERROR, 'SC AMENDER returned ' + (model == null ? 'null' : String.valueOf(model.length()) + ' chars'));
        }
    }
}
System.debug(LoggingLevel.ERROR, 'SC CHANGES action=' + action + ' case=' + theCase + ' step=' + step);
