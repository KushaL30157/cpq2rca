// Phase 31 fixture M07: one CPQ amendment on an MDQ contract (from 2025-07-01, Year 1 segment 6 -> 8), so the migration
// must block it with MDQ_AMENDMENT_NOT_SUPPORTED (D-141). One action per run, like phase30_changes.apex:
//   "P31 CHANGES action=<amend-create|amend-label|idle> fixture=<fixture>"
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String PREFIX = 'MIGTEST P23 ';
final String FIXTURE = 'M07 MDQ-AMEND';
String action = 'idle';
List<Contract> cs = [SELECT Id, (SELECT Id FROM SBQQ__Subscriptions__r LIMIT 1) FROM Contract
                     WHERE SBQQ__Quote__r.SBQQ__BillingName__c = :(PREFIX + FIXTURE)];
if (!cs.isEmpty() && !cs[0].SBQQ__Subscriptions__r.isEmpty()) {
    List<SBQQ__Quote__c> amendments = [SELECT Id, SBQQ__BillingName__c, SBQQ__Uncalculated__c FROM SBQQ__Quote__c
                                       WHERE SBQQ__Type__c = 'Amendment' AND SBQQ__MasterContract__c = :cs[0].Id];
    if (amendments.isEmpty()) {
        action = 'amend-create';
        SBQQ.ServiceRouter.load('SBQQ.ContractManipulationAPI.ContractAmender', cs[0].Id, null);
    } else if (!amendments[0].SBQQ__Uncalculated__c && (amendments[0].SBQQ__BillingName__c == null
            || !amendments[0].SBQQ__BillingName__c.startsWith(PREFIX))) {
        action = 'amend-label';
        SBQQ__Quote__c q = amendments[0];
        q.SBQQ__BillingName__c = PREFIX + FIXTURE + ' AMEND1';
        q.SBQQ__StartDate__c = Date.newInstance(2025, 7, 1);
        q.SBQQ__Primary__c = true;
        update q;
        List<SBQQ__QuoteLine__c> seg1 = [SELECT Id FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :q.Id AND SBQQ__SegmentIndex__c = 1];
        for (SBQQ__QuoteLine__c l : seg1) { l.SBQQ__Quantity__c = 8; }
        update seg1;
    }
}
System.debug(LoggingLevel.ERROR, 'P31 CHANGES action=' + action + ' fixture=' + FIXTURE);
