// Phase 12, E6: remove ALL volume-test data (RCA quotes, jobs, their batches, CPQ quotes, contact/opportunity/account).
// Does not touch "MIGTEST Account" (Q1-Q5).
//   sf apex run --file scripts/apex/phase12_cleanup_volume.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
List<Account> accs = [SELECT Id FROM Account WHERE Name = 'MIGTEST Volume Account'];
List<SBQQ__Quote__c> cpq = accs.isEmpty() ? new List<SBQQ__Quote__c>() : [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c IN :accs];
Set<String> keys = new Set<String>();
for (SBQQ__Quote__c q : cpq) { keys.add(String.valueOf(q.Id)); }

List<Quote> rca = [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :keys];
List<Migration_Job__c> jobs = [SELECT Id, Migration_Batch__c FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys];
Set<Id> batchIds = new Set<Id>();
for (Migration_Job__c j : jobs) { batchIds.add(j.Migration_Batch__c); }
// only batches that contain nothing but volume jobs
for (AggregateResult ar : [SELECT Migration_Batch__c b FROM Migration_Job__c WHERE Migration_Batch__c IN :batchIds AND Idempotency_Key__c NOT IN :keys GROUP BY Migration_Batch__c]) {
    batchIds.remove((Id) ar.get('b'));
}
delete rca;
delete [SELECT Id FROM Migration_Batch__c WHERE Id IN :batchIds];   // jobs cascade
SBQQ.TriggerControl.disable();
try { delete cpq; } finally { SBQQ.TriggerControl.enable(); }
delete [SELECT Id FROM Contact WHERE AccountId IN :accs];
delete [SELECT Id FROM Opportunity WHERE AccountId IN :accs];
delete accs;
System.debug(LoggingLevel.ERROR, 'VOLUME CLEANUP removed rca=' + rca.size() + ' jobs=' + jobs.size() + ' batches=' + batchIds.size() + ' cpqQuotes=' + cpq.size() + ' accounts=' + accs.size());
