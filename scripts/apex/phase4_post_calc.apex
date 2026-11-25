// Phase 4: after the CPQ calculation finishes, mark Q3 as ordered WITHOUT letting CPQ create a real Order (DECISIONS D-27).
// It also restores Q4's segment fields if the calculator cleared them (it did not, on 2026-11-24, but the step is kept for re-seeds).
//   sf apex run --file scripts/apex/phase4_post_calc.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');

Map<String, SBQQ__Quote__c> q = new Map<String, SBQQ__Quote__c>();
for (SBQQ__Quote__c x : [SELECT Id, SBQQ__BillingName__c, SBQQ__Uncalculated__c, SBQQ__Ordered__c FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Account']) { q.put(x.SBQQ__BillingName__c, x); }
System.assert(q.size() == 5, 'Expected 5 MIGTEST quotes, found ' + q.size() + '. Run phase4_seed_quotes.apex first.');
for (SBQQ__Quote__c x : q.values()) { System.assert(!x.SBQQ__Uncalculated__c, x.SBQQ__BillingName__c + ' is not calculated yet; wait and re-run.'); }

SBQQ.TriggerControl.disable();
try {
    SBQQ__Quote__c q3 = q.get('MIGTEST Q3');
    if (!q3.SBQQ__Ordered__c) { q3.SBQQ__Ordered__c = true; update q3; }

    // CPQ gives all segments of one MDQ line the same SBQQ__Number__c, so order by start date (Year 1 starts first).
    List<SBQQ__QuoteLine__c> seg = [SELECT Id, SBQQ__Number__c, SBQQ__SegmentIndex__c FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :q.get('MIGTEST Q4').Id ORDER BY SBQQ__StartDate__c, SBQQ__Number__c];
    Boolean fixed = false;
    for (Integer i = 0; i < seg.size(); i++) {
        if (seg[i].SBQQ__SegmentIndex__c != i + 1) {
            seg[i].SBQQ__SegmentIndex__c = i + 1; seg[i].SBQQ__SegmentLabel__c = 'Year ' + (i + 1); seg[i].SBQQ__SegmentKey__c = 'MIGTEST-Q4-SEG';
            fixed = true;
        }
    }
    if (fixed) { update seg; }
    System.debug(LoggingLevel.ERROR, 'POST-CALC Q3 Ordered=true; Q4 segments restored=' + fixed);
} finally {
    SBQQ.TriggerControl.enable();
}
System.debug(LoggingLevel.ERROR, 'PHASE 4 POST-CALC: DONE');
