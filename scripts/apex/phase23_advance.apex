// Phase 23: move the Phase 23 fixtures one CPQ lifecycle step forward, the way a user would in the CPQ UI.
// Each run does the FIRST step that has work, for every fixture ready for it, and prints "P23 ADVANCE step=<step> n=<count>":
//   order    : calculated, labelled ("MIGTEST P23 ..."), primary, not ordered quote -> SBQQ__Ordered__c = true (CPQ creates the Order)
//   redate   : Draft order dated differently from its quote lines -> order start + line start/end from the quote lines
//   activate : Draft order of such a quote                                      -> Status = Activated
//   contract : Activated, not contracted order                                  -> SBQQ__Contracted__c = true (CPQ creates/updates the Contract)
//   recalc   : no CPQ calculation running -> re-save the lines of ONE uncalculated quote so CPQ calculates it again
//   idle     : nothing to do (CPQ may still be working asynchronously)
// CPQ triggers stay ON. Amendment / renewal quotes are only ordered after phase23_amend / phase23_renew label them.
//   sf apex run --file scripts/apex/phase23_advance.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 23' LIMIT 1].Id;
String step = 'idle';
Integer n = 0;

List<SBQQ__Quote__c> toOrder = [SELECT Id, SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc
    AND SBQQ__BillingName__c LIKE 'MIGTEST P23 K%' AND SBQQ__Primary__c = true AND SBQQ__Ordered__c = false
    AND SBQQ__Uncalculated__c = false AND SBQQ__LineItemCount__c > 0];
List<Order> drafts = [SELECT Id FROM Order WHERE AccountId = :acc AND Status = 'Draft'
    AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%'];
List<Order> toContract = [SELECT Id FROM Order WHERE AccountId = :acc AND Status = 'Activated' AND SBQQ__Contracted__c = false
    AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%'];

// CPQ dates a generated order TODAY (its default order start date), not the quote start. Before activation, copy the
// quote dates onto the Draft order and its lines, as a user would edit the order (your decision, 2026-12-03).
List<Order> redate = new List<Order>();
List<OrderItem> redateItems = new List<OrderItem>();
for (Order o : [SELECT Id, EffectiveDate, (SELECT Id, ServiceDate, EndDate, SBQQ__QuoteLine__r.SBQQ__EffectiveStartDate__c,
        SBQQ__QuoteLine__r.SBQQ__EffectiveEndDate__c FROM OrderItems) FROM Order WHERE Id IN :drafts]) {
    Date start;
    for (OrderItem i : o.OrderItems) {
        Date s = i.SBQQ__QuoteLine__r.SBQQ__EffectiveStartDate__c;
        Date e = i.SBQQ__QuoteLine__r.SBQQ__EffectiveEndDate__c;
        if (s == null) { continue; }
        if (start == null || s < start) { start = s; }
        if (i.ServiceDate != s || i.EndDate != e) { i.ServiceDate = s; i.EndDate = e; redateItems.add(i); }
    }
    if (start != null && o.EffectiveDate != start) { o.EffectiveDate = start; redate.add(o); }
}
if (!redate.isEmpty() || !redateItems.isEmpty()) {
    step = 'redate';
    update redate;          // order start first, so no line starts before it
    update redateItems;
    n = redate.size() + redateItems.size();
} else if (!drafts.isEmpty()) {
    step = 'activate';
    for (Order o : drafts) { o.Status = 'Activated'; }
    update drafts;
    n = drafts.size();
} else if (!toContract.isEmpty()) {
    step = 'contract';
    for (Order o : toContract) { o.SBQQ__Contracted__c = true; }
    update toContract;
    n = toContract.size();
} else if (!toOrder.isEmpty()) {
    step = 'order';
    for (SBQQ__Quote__c q : toOrder) { q.SBQQ__Ordered__c = true; }
    update toOrder;
    n = toOrder.size();
} else if ([SELECT COUNT() FROM AsyncApexJob WHERE ApexClass.Name = 'QueueableCalculatorService'
        AND Status IN ('Holding', 'Queued', 'Preparing', 'Processing')] == 0) {
    // The CPQ calculator fails on bursts ("Something went wrong while processing the API call. Please try again later.",
    // 2026-12-03). Re-trigger ONE uncalculated quote at a time by re-saving its lines, only while no calculation is running.
    List<SBQQ__Quote__c> stuck = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc AND SBQQ__Uncalculated__c = true
        AND SBQQ__Ordered__c = false AND SBQQ__LineItemCount__c > 0 ORDER BY SBQQ__BillingName__c NULLS LAST LIMIT 1];
    if (!stuck.isEmpty()) {
        step = 'recalc';
        List<SBQQ__QuoteLine__c> lines = [SELECT Id FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :stuck[0].Id];
        update lines;
        n = 1;
    }
}
Integer uncalculated = [SELECT COUNT() FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc AND SBQQ__Uncalculated__c = true];
System.debug(LoggingLevel.ERROR, 'P23 ADVANCE step=' + step + ' n=' + n + ' uncalculated=' + uncalculated
    + ' contracts=' + [SELECT COUNT() FROM Contract WHERE AccountId = :acc]);
