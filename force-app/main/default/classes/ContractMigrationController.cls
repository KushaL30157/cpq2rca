/**
 * Server side of the Contracts tab of the Migration Console (contract migration, Phase 25).
 * - One job per CPQ contract: Idempotency_Key__c = the 18-char Contract Id (fits the Text(18) key; never collides with
 *   quote Ids), Source_Type__c = Contract. The job record is reused on every retry.
 * - No separate preview (D-115): the Python worker discovers and validates first, and blocks before any write.
 * - A Succeeded contract is NOT migrated again: its RCA orders are activated and cannot be deleted.
 * - Selection is limited to MAX_SELECTED contracts per batch.
 */
public with sharing class ContractMigrationController {

    public static final Integer MAX_SELECTED = 20;
    public static final Integer MAX_LISTED = 2000;
    public static final String BATCH_TYPE = 'Contract Migration';
    public static final String SOURCE_TYPE = 'Contract';
    private static final Set<String> RUNNING = new Set<String>{ 'Queued', 'Extracting', 'Validating', 'Transforming', 'Loading' };

    public class ContractRow {
        @AuraEnabled public Id id;
        @AuraEnabled public String contractNumber;
        @AuraEnabled public String testCase;      // Migration_Test_Case__c (showcase catalog, docs/TEST-CASES.md)
        @AuraEnabled public String accountName;
        @AuraEnabled public Date startDate;
        @AuraEnabled public Date endDate;
        @AuraEnabled public String status;
        @AuraEnabled public String migrationStatus;
        @AuraEnabled public String stage;
        @AuraEnabled public String errorCode;
        @AuraEnabled public Id rcaContractId;
    }

    public class BatchStatus {
        @AuraEnabled public Migration_Batch__c batch;
        @AuraEnabled public List<Migration_Job__c> jobs;
    }

    /**
     * CPQ contracts (created by CPQ: SBQQ__Quote__c is set), newest first. RCA contracts made by the migration are
     * excluded (Legacy_CPQ_Contract__c is set). migrationFilter: All/blank = no filter, None = never migrated,
     * otherwise a Migration_Job__c.Status__c value.
     */
    @AuraEnabled(cacheable=true)
    public static List<ContractRow> getContracts(Id accountId, String migrationFilter, Boolean testCasesOnly) {
        String soql = 'SELECT Id, ContractNumber, Migration_Test_Case__c, Account.Name, StartDate, EndDate, Status FROM Contract'
            + ' WHERE SBQQ__Quote__c != null AND Legacy_CPQ_Contract__c = null';
        if (accountId != null) { soql += ' AND AccountId = :accountId'; }
        // Test cases only: the showcase catalog, in case order (TC-01, TC-02, ...)
        soql += testCasesOnly == true ? ' AND Migration_Test_Case__c != null ORDER BY Migration_Test_Case__c'
                                      : ' ORDER BY ContractNumber DESC';
        soql += ' LIMIT ' + MAX_LISTED;
        List<Contract> contracts = Database.query(soql);

        Set<String> keys = new Set<String>();
        for (Contract c : contracts) { keys.add(String.valueOf(c.Id)); }
        Map<String, Migration_Job__c> jobs = new Map<String, Migration_Job__c>();
        for (Migration_Job__c j : [SELECT Idempotency_Key__c, Status__c, Stage__c, Error_Code__c, RCA_Contract__c
                                   FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys]) {
            jobs.put(j.Idempotency_Key__c, j);
        }
        List<ContractRow> rows = new List<ContractRow>();
        for (Contract c : contracts) {
            Migration_Job__c j = jobs.get(String.valueOf(c.Id));
            if (!matches(migrationFilter, j?.Status__c)) { continue; }
            ContractRow r = new ContractRow();
            r.id = c.Id;
            r.contractNumber = c.ContractNumber;
            r.testCase = c.Migration_Test_Case__c;
            r.accountName = c.Account?.Name;
            r.startDate = c.StartDate;
            r.endDate = c.EndDate;
            r.status = c.Status;
            r.migrationStatus = j?.Status__c;
            r.stage = j?.Stage__c;
            r.errorCode = j?.Error_Code__c;
            r.rcaContractId = j?.RCA_Contract__c;
            rows.add(r);
        }
        return rows;
    }

    /** Creates a Contract Migration batch with one job per selected CPQ contract and dispatches it. Returns the batch Id. */
    @AuraEnabled
    public static Id startContractMigration(List<Id> contractIds) {
        if (contractIds == null || contractIds.isEmpty()) { throw error('Select at least one contract.'); }
        Set<String> keys = new Set<String>();
        for (Id i : contractIds) { keys.add(String.valueOf(i)); }
        if (keys.size() > MAX_SELECTED) { throw error('You can migrate at most ' + MAX_SELECTED + ' contracts at a time.'); }

        Map<Id, Contract> contracts = new Map<Id, Contract>([SELECT Id, ContractNumber, SBQQ__Quote__c, Legacy_CPQ_Contract__c
                                                            FROM Contract WHERE Id IN :contractIds]);
        Map<String, Migration_Job__c> existing = new Map<String, Migration_Job__c>();
        for (Migration_Job__c j : [SELECT Id, Idempotency_Key__c, Status__c, Attempt__c, Source_Type__c
                                   FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys]) {
            existing.put(j.Idempotency_Key__c, j);
        }
        List<String> rejected = new List<String>();
        for (String key : keys) {
            Contract c = contracts.get(key);
            Migration_Job__c j = existing.get(key);
            String name = c == null ? key : '#' + c.ContractNumber;
            if (c == null) { rejected.add(name + ': not found'); }
            else if (c.SBQQ__Quote__c == null || c.Legacy_CPQ_Contract__c != null) { rejected.add(name + ': not a CPQ contract'); }
            else if (j != null && RUNNING.contains(j.Status__c)) { rejected.add(name + ': migration in progress'); }
            else if (j != null && j.Status__c == 'Succeeded') { rejected.add(name + ': already migrated'); }
        }
        if (!rejected.isEmpty()) {
            rejected.sort();
            throw error('Nothing was started. ' + String.join(rejected, '; '));
        }

        Migration_Batch__c batch = new Migration_Batch__c(Type__c = BATCH_TYPE, Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert batch;
        List<Migration_Job__c> toInsert = new List<Migration_Job__c>();
        List<Migration_Job__c> toUpdate = new List<Migration_Job__c>();
        for (String key : keys) {
            Migration_Job__c j = existing.get(key);
            if (j == null) {
                toInsert.add(new Migration_Job__c(Migration_Batch__c = batch.Id, Source_Type__c = SOURCE_TYPE, CPQ_Contract__c = key,
                    Idempotency_Key__c = key, Status__c = 'Queued', Attempt__c = 1));
            } else {
                toUpdate.add(requeue(j, batch.Id));
            }
        }
        insert toInsert;
        update toUpdate;
        System.enqueueJob(new ContractDispatchQueueable(batch.Id));
        return batch.Id;
    }

    /** Batch and its jobs, for polling. */
    @AuraEnabled
    public static BatchStatus getContractBatchStatus(Id batchId) {
        BatchStatus s = new BatchStatus();
        s.batch = [SELECT Id, Name, Type__c, Status__c, Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c, Submitted_At__c,
                          Completed_At__c, Service_Request_Id__c, Dispatch_Response__c
                   FROM Migration_Batch__c WHERE Id = :batchId];
        s.jobs = [SELECT Id, Name, CPQ_Contract__c, CPQ_Contract__r.ContractNumber, CPQ_Contract__r.Migration_Test_Case__c, RCA_Contract__c, RCA_Contract__r.ContractNumber,
                         Status__c, Stage__c, Error_Code__c, Error_Message__c, Attempt__c, Order_Count__c, Asset_Count__c, Amount_Variance__c,
                         Started_At__c, Completed_At__c
                  FROM Migration_Job__c WHERE Migration_Batch__c = :batchId ORDER BY Name];
        return s;
    }

    /** Moves the failed jobs of a contract batch into a new batch (same job records, next attempt) and dispatches it. */
    @AuraEnabled
    public static Id retryContractFailed(Id batchId) {
        Migration_Batch__c old = [SELECT Type__c FROM Migration_Batch__c WHERE Id = :batchId];
        if (old.Type__c != BATCH_TYPE) { throw error('This is not a contract migration batch.'); }
        List<Migration_Job__c> failed = [SELECT Id, Attempt__c FROM Migration_Job__c
                                         WHERE Migration_Batch__c = :batchId AND Status__c = 'Failed'];
        if (failed.isEmpty()) { throw error('This batch has no failed jobs to retry.'); }
        Migration_Batch__c batch = new Migration_Batch__c(Type__c = BATCH_TYPE, Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert batch;
        for (Migration_Job__c j : failed) { requeue(j, batch.Id); }
        update failed;
        System.enqueueJob(new ContractDispatchQueueable(batch.Id));
        return batch.Id;
    }

    // ---------- helpers ----------

    private static Migration_Job__c requeue(Migration_Job__c j, Id batchId) {
        j.Migration_Batch__c = batchId;
        j.Source_Type__c = SOURCE_TYPE;
        j.Status__c = 'Queued';
        j.Stage__c = null;
        j.Attempt__c = (j.Attempt__c == null ? 1 : j.Attempt__c) + 1;
        j.Error_Code__c = null;
        j.Error_Message__c = null;
        j.Started_At__c = null;
        j.Completed_At__c = null;
        return j;
    }

    private static Boolean matches(String filter, String value) {
        if (String.isBlank(filter) || filter == 'All') { return true; }
        if (filter == 'None') { return String.isBlank(value); }
        return filter == value;
    }

    private static AuraHandledException error(String message) {
        AuraHandledException e = new AuraHandledException(message);
        e.setMessage(message);
        return e;
    }
}
