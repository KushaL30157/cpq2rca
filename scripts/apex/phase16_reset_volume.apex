// Phase 16: reset the volume test so the 500 "MIGTEST Volume Account" CPQ quotes can be migrated again from the console.
// Deletes their RCA quotes (lines cascade) in slices of SLICE, then, once none are left, the volume-only batches (jobs
// cascade). KEEPS the CPQ quotes, account, opportunity and contact. Does not touch "MIGTEST Account" (Q1-Q5).
// Run repeatedly until the debug line says "DONE":
//   sf apex run --file scripts/apex/phase16_reset_volume.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
final Integer SLICE = 100;

Set<String> keys = new Set<String>();
for (SBQQ__Quote__c q : [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Volume Account']) {
    keys.add(String.valueOf(q.Id));
}
List<Quote> rca = [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :keys LIMIT :SLICE];
if (!rca.isEmpty()) {
    delete rca;
    Integer left = [SELECT COUNT() FROM Quote WHERE Legacy_Quote__c IN :keys];
    System.debug(LoggingLevel.ERROR, 'RESET deleted ' + rca.size() + ' RCA quotes; ' + left + ' left. Run again.');
} else {
    Set<Id> batchIds = new Set<Id>();
    for (Migration_Job__c j : [SELECT Migration_Batch__c FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys]) {
        batchIds.add(j.Migration_Batch__c);
    }
    // keep any batch that also holds non-volume jobs
    for (AggregateResult ar : [SELECT Migration_Batch__c b FROM Migration_Job__c
                               WHERE Migration_Batch__c IN :batchIds AND Idempotency_Key__c NOT IN :keys GROUP BY Migration_Batch__c]) {
        batchIds.remove((Id) ar.get('b'));
    }
    delete [SELECT Id FROM Migration_Batch__c WHERE Id IN :batchIds];   // jobs cascade
    Integer jobsLeft = [SELECT COUNT() FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys];
    System.debug(LoggingLevel.ERROR, 'RESET DONE: cpqQuotes=' + keys.size() + ' rcaQuotes=0 batchesDeleted=' + batchIds.size()
        + ' volumeJobsLeft=' + jobsLeft);
}
