// Delete only Phase 19 fixture quotes and their linked test jobs. Leave shared catalog and CRM fixtures reusable.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
List<SBQQ__Quote__c> quotes = [
    SELECT Id, SBQQ__BillingName__c FROM SBQQ__Quote__c
    WHERE SBQQ__Account__r.Name = 'MIGTEST Phase 19' AND SBQQ__BillingName__c LIKE 'MIGTEST Phase 19 %'
];
Set<String> keys = new Set<String>();
for (Integer i = quotes.size() - 1; i >= 0; i--) {
    if (quotes[i].SBQQ__BillingName__c.substring('MIGTEST Phase 19 '.length()).contains(' ')) { quotes.remove(i); }
}
for (SBQQ__Quote__c q : quotes) { keys.add(String.valueOf(q.Id)); }
System.assert(0 == [
    SELECT COUNT() FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys
    AND (Status__c IN ('Queued', 'Extracting', 'Validating', 'Transforming', 'Loading')
        OR Reprice_Status__c IN ('Queued', 'In Progress')
        OR Error_Code__c IN ('LOAD_STATE_UNKNOWN', 'COMPENSATION_FAILED'))
], 'A fixture job is processing or its prior write has not been confirmed');
delete [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :keys AND Opportunity.Account.Name = 'MIGTEST Phase 19'];
delete [SELECT Id FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys];
SBQQ.TriggerControl.disable();
try { delete quotes; } finally { SBQQ.TriggerControl.enable(); }
System.debug(LoggingLevel.ERROR, 'Phase 19 fixture quotes removed: ' + quotes.size());
