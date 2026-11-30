// Prepare a tagged test batch for the local worker verification script. No remote dispatch.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
List<SBQQ__Quote__c> quotes = [
    SELECT Id, SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Phase 19'
    AND SBQQ__BillingName__c LIKE 'MIGTEST Phase 19 %' AND SBQQ__Uncalculated__c = false
];
System.assert(!quotes.isEmpty(), 'No calculated Phase 19 fixtures');
Set<String> keys = new Set<String>();
for (SBQQ__Quote__c q : quotes) {
    if (!q.SBQQ__BillingName__c.substring('MIGTEST Phase 19 '.length()).contains(' ')) { keys.add(String.valueOf(q.Id)); }
}
Map<String, Migration_Job__c> existing = new Map<String, Migration_Job__c>();
for (Migration_Job__c job : [
    SELECT Id, Idempotency_Key__c, Status__c, Attempt__c, Error_Code__c
    FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys
]) { existing.put(job.Idempotency_Key__c, job); }
List<Migration_Job__c> jobs = new List<Migration_Job__c>();
for (String key : keys) {
    Migration_Job__c job = existing.get(key);
    if (job == null) {
        jobs.add(new Migration_Job__c(CPQ_Quote__c = key, Idempotency_Key__c = key, Status__c = 'Queued', Attempt__c = 1));
    } else if (job.Status__c == 'Failed' && !new Set<String>{ 'LOAD_STATE_UNKNOWN', 'COMPENSATION_FAILED' }.contains(job.Error_Code__c)) {
        job.Status__c = 'Queued';
        job.Attempt__c++;
        jobs.add(job);
    }
}
System.assert(!jobs.isEmpty(), 'No fresh or retryable Phase 19 fixtures');
Migration_Batch__c batch = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'Submitted',
    Requested_By__c = UserInfo.getUserId(), Submitted_At__c = System.now());
insert batch;
for (Migration_Job__c job : jobs) { job.Migration_Batch__c = batch.Id; }
upsert jobs;
System.debug(LoggingLevel.ERROR, 'Phase 19 fixture batch ' + batch.Id + ', jobs ' + jobs.size());
