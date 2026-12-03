// Phase 23 (one-off, 2026-12-03): the first K01-K07 run let CPQ date the orders TODAY (CPQ's default order start date),
// so their contracts start 2026-12-03 instead of 2026-01-01. Keep them as extra current-dated fixtures by relabelling
// "MIGTEST P23 Kxx ..." -> "MIGTEST P23 TODAY Kxx ..."; phase23_seed_quotes.apex then re-seeds K01-K07 with history dates.
// Only ordered quotes are relabelled. CPQ triggers are off so the label change doesn't recalculate ordered quotes.
//   sf apex run --file scripts/apex/phase23_relabel_today.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
List<SBQQ__Quote__c> quotes = [SELECT Id, SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Phase 23'
    AND SBQQ__BillingName__c LIKE 'MIGTEST P23 K%' AND SBQQ__Ordered__c = true AND SBQQ__Type__c = 'Quote'
    AND Id IN (SELECT SBQQ__Quote__c FROM Order WHERE EffectiveDate = 2026-12-03)];
for (SBQQ__Quote__c q : quotes) { q.SBQQ__BillingName__c = q.SBQQ__BillingName__c.replace('MIGTEST P23 ', 'MIGTEST P23 TODAY '); }
SBQQ.TriggerControl.disable();
try { update quotes; } finally { SBQQ.TriggerControl.enable(); }
System.debug(LoggingLevel.ERROR, 'P23 RELABEL today=' + quotes.size());
