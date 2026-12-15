// Showcase catalog: move the showcase quotes one CPQ lifecycle step forward (same steps as scripts/apex/phase23_advance.apex,
// for account "MIGTEST Showcase"). Each run does the FIRST step that has work and prints "SC ADVANCE step=<step> n=<count>":
//   redate   : Draft order of a 'MIGTEST SC C' quote dated differently from its quote lines -> dates from the quote lines
//   activate : Draft order of a 'MIGTEST SC C' quote                                       -> Status = Activated
//   contract : Activated, not contracted order                                             -> SBQQ__Contracted__c = true
//   order    : calculated, primary, not ordered 'MIGTEST SC C' / 'MIGTEST SC O' quote     -> SBQQ__Ordered__c = true
//   recalc   : no CPQ calculation running -> re-save the lines of ONE uncalculated quote
//   idle     : nothing to do (CPQ may still be working asynchronously)
// 'MIGTEST SC O' (TQ-12) is ordered but its Draft order is never activated. Every run also copies the test-case label onto
// each new contract (Contract.Migration_Test_Case__c = its opportunity name without 'MIGTEST SC ').
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Id acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Showcase' LIMIT 1].Id;
String step = 'idle';
Integer n = 0;

List<SBQQ__Quote__c> toOrder = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc
    AND (SBQQ__BillingName__c LIKE 'MIGTEST SC C %' OR SBQQ__BillingName__c LIKE 'MIGTEST SC O %')
    AND SBQQ__Primary__c = true AND SBQQ__Ordered__c = false AND SBQQ__Uncalculated__c = false AND SBQQ__LineItemCount__c > 0];
// Legacy_CPQ_Order__c = null: CPQ orders only. Since Phase 39 the migrated RCA orders also point at the CPQ quote; they must
// never be activated or contracted here.
List<Order> drafts = [SELECT Id FROM Order WHERE AccountId = :acc AND Status = 'Draft' AND Legacy_CPQ_Order__c = null
    AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST SC C %'];
List<Order> toContract = [SELECT Id FROM Order WHERE AccountId = :acc AND Status = 'Activated' AND SBQQ__Contracted__c = false
    AND Legacy_CPQ_Order__c = null AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST SC C %'];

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
    update redate;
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
    // Phase 40: also the TQ-24..TQ-34 quotes of the 'MIGTEST Demo' accounts (seed_accounts.apex)
    List<SBQQ__Quote__c> stuck = [SELECT Id FROM SBQQ__Quote__c WHERE (SBQQ__Account__c = :acc OR SBQQ__Account__r.Name LIKE 'MIGTEST Demo%')
        AND SBQQ__Uncalculated__c = true
        AND SBQQ__Ordered__c = false AND SBQQ__LineItemCount__c > 0 ORDER BY SBQQ__BillingName__c NULLS LAST LIMIT 1];
    if (!stuck.isEmpty()) {
        step = 'recalc';
        List<SBQQ__QuoteLine__c> lines = [SELECT Id FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :stuck[0].Id];
        update lines;
        n = 1;
    }
}

List<Contract> unlabelled = [SELECT Id, SBQQ__Quote__r.SBQQ__Opportunity2__r.Name FROM Contract WHERE AccountId = :acc
    AND Migration_Test_Case__c = null AND Legacy_CPQ_Contract__c = null AND SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST SC C %'];
for (Contract c : unlabelled) { c.Migration_Test_Case__c = c.SBQQ__Quote__r.SBQQ__Opportunity2__r.Name.removeStart('MIGTEST SC ').left(80); }
if (!unlabelled.isEmpty()) {
    SBQQ.TriggerControl.disable();
    try { update unlabelled; } finally { SBQQ.TriggerControl.enable(); }
}
Integer uncalculated = [SELECT COUNT() FROM SBQQ__Quote__c WHERE (SBQQ__Account__c = :acc OR SBQQ__Account__r.Name LIKE 'MIGTEST Demo%')
    AND SBQQ__Uncalculated__c = true];
System.debug(LoggingLevel.ERROR, 'SC ADVANCE step=' + step + ' n=' + n + ' uncalculated=' + uncalculated
    + ' contracts=' + [SELECT COUNT() FROM Contract WHERE AccountId = :acc AND Legacy_CPQ_Contract__c = null]
    + ' labelled=' + unlabelled.size());
