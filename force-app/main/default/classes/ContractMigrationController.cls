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

    /** One contract and its family (Phase 38, D-157): the "View family" pop-up of the Contracts tab. View only. */
    public class ContractFamily {
        @AuraEnabled public ContractRow contract;
        @AuraEnabled public Id accountId;
        @AuraEnabled public String rcaContractNumber;
        @AuraEnabled public List<FamilyMember> members;
    }

    /** One quote of the family with one of its orders (a quote with several orders gives one member per order). */
    public class FamilyMember {
        @AuraEnabled public String label;            // Original sale, Amend 1..n, Amendment (no order), Draft amendment
        @AuraEnabled public String kind;             // Original, Amendment, Draft
        @AuraEnabled public Id quoteId;
        @AuraEnabled public String quoteName;
        @AuraEnabled public String quoteType;
        @AuraEnabled public String quoteStatus;
        @AuraEnabled public Date quoteStartDate;
        @AuraEnabled public Decimal quoteNetAmount;
        @AuraEnabled public Id opportunityId;
        @AuraEnabled public String opportunityName;
        @AuraEnabled public String opportunityStage;
        @AuraEnabled public Id orderId;
        @AuraEnabled public String orderNumber;
        @AuraEnabled public String orderStatus;
        @AuraEnabled public Date orderDate;
        @AuraEnabled public Decimal orderTotal;
        @AuraEnabled public String products;         // order lines: "CODE x10 (New), ..."
        @AuraEnabled public String migrationStatus;  // Succeeded, No RCA order, Not migrated, or the draft's job status
        @AuraEnabled public String errorCode;
        @AuraEnabled public Id rcaRecordId;          // RCA order (Legacy_CPQ_Order__c) or RCA amendment quote (draft's job)
        @AuraEnabled public String rcaRecordName;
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
            rows.add(toRow(c, j));
        }
        return rows;
    }

    /**
     * The family of one CPQ contract (Phase 38, D-157), with the same rules as contract discovery (discover.py R1-R3):
     * - Original sale: Contract.SBQQ__Quote__c and its orders (Order.SBQQ__Quote__c).
     * - Amend 1..n: the other quotes with SBQQ__MasterContract__c = the contract (renewals are hidden), one member per
     *   order, by order EffectiveDate then CreatedDate; numbered per quote in that order.
     * - Then quotes without an order: an ordered one is "Amendment (no order)", an unordered one "Draft amendment"
     *   (migrated on the Quotes tab; its RCA side is the job keyed by the quote Id).
     * - Contract.SBQQ__Order__c is not used (CPQ moves it to the latest order, R3).
     * Not cacheable: the pop-up loads it on every open, so it shows the latest migration result.
     */
    @AuraEnabled
    public static ContractFamily getContractFamily(Id contractId) {
        List<Contract> found = [SELECT Id, ContractNumber, Migration_Test_Case__c, AccountId, Account.Name, StartDate, EndDate,
                                       Status, SBQQ__Quote__c, Legacy_CPQ_Contract__c
                                FROM Contract WHERE Id = :contractId];
        if (found.isEmpty() || found[0].SBQQ__Quote__c == null || found[0].Legacy_CPQ_Contract__c != null) {
            throw error('This is not a CPQ contract.');
        }
        Contract c = found[0];
        Id originalId = c.SBQQ__Quote__c;
        Map<Id, SBQQ__Quote__c> quotes = new Map<Id, SBQQ__Quote__c>([
            SELECT Id, Name, SBQQ__Type__c, SBQQ__Status__c, SBQQ__Ordered__c, SBQQ__StartDate__c, SBQQ__NetAmount__c,
                   SBQQ__Opportunity2__c, SBQQ__Opportunity2__r.Name, SBQQ__Opportunity2__r.StageName
            FROM SBQQ__Quote__c
            WHERE Id = :originalId OR (SBQQ__MasterContract__c = :c.Id AND SBQQ__Type__c != 'Renewal')
            ORDER BY CreatedDate, Name]);
        List<Order> orders = [SELECT Id, OrderNumber, Status, EffectiveDate, TotalAmount, SBQQ__Quote__c FROM Order
                              WHERE SBQQ__Quote__c IN :quotes.keySet() AND Legacy_CPQ_Order__c = null
                              ORDER BY EffectiveDate, CreatedDate];

        Set<String> orderKeys = new Set<String>();
        for (Order o : orders) { orderKeys.add(String.valueOf(o.Id)); }
        Map<Id, List<String>> products = new Map<Id, List<String>>();
        for (OrderItem i : [SELECT OrderId, Product2.ProductCode, Product2.Name, Quantity, SBQQ__ContractAction__c
                            FROM OrderItem WHERE OrderId IN :orders ORDER BY OrderId, OrderItemNumber]) {
            if (!products.containsKey(i.OrderId)) { products.put(i.OrderId, new List<String>()); }
            String code = String.isBlank(i.Product2?.ProductCode) ? i.Product2?.Name : i.Product2.ProductCode;
            String qty = i.Quantity == null ? '' : ' x' + i.Quantity.stripTrailingZeros().toPlainString();
            String action = String.isBlank(i.SBQQ__ContractAction__c) ? '' : ' (' + i.SBQQ__ContractAction__c + ')';
            products.get(i.OrderId).add(code + qty + action);
        }
        Map<String, Order> rcaOrders = new Map<String, Order>();
        for (Order o : [SELECT Id, OrderNumber, Legacy_CPQ_Order__c FROM Order WHERE Legacy_CPQ_Order__c IN :orderKeys]) {
            rcaOrders.put(o.Legacy_CPQ_Order__c, o);
        }

        // quotes without an order: their place in the family and, for drafts, their Quotes tab job
        Set<Id> quotesWithOrder = new Set<Id>();
        for (Order o : orders) { quotesWithOrder.add(o.SBQQ__Quote__c); }
        Set<String> jobKeys = new Set<String>{ String.valueOf(c.Id) };
        for (SBQQ__Quote__c q : quotes.values()) {
            if (q.Id != originalId && !quotesWithOrder.contains(q.Id) && !q.SBQQ__Ordered__c) { jobKeys.add(String.valueOf(q.Id)); }
        }
        Map<String, Migration_Job__c> jobs = new Map<String, Migration_Job__c>();
        for (Migration_Job__c j : [SELECT Idempotency_Key__c, Status__c, Stage__c, Error_Code__c, RCA_Contract__c,
                                          RCA_Contract__r.ContractNumber, RCA_Quote__c, RCA_Quote__r.QuoteNumber
                                   FROM Migration_Job__c WHERE Idempotency_Key__c IN :jobKeys]) {
            jobs.put(j.Idempotency_Key__c, j);
        }
        Migration_Job__c contractJob = jobs.get(String.valueOf(c.Id));
        Boolean contractMigrated = contractJob?.Status__c == 'Succeeded';

        List<FamilyMember> originals = new List<FamilyMember>();
        List<FamilyMember> amendments = new List<FamilyMember>();
        Map<Id, Integer> amendNumber = new Map<Id, Integer>();
        for (Order o : orders) {
            SBQQ__Quote__c q = quotes.get(o.SBQQ__Quote__c);
            FamilyMember m;
            if (q.Id == originalId) {
                m = member(q, 'Original sale', 'Original');
                originals.add(m);
            } else {
                if (!amendNumber.containsKey(q.Id)) { amendNumber.put(q.Id, amendNumber.size() + 1); }
                m = member(q, 'Amend ' + amendNumber.get(q.Id), 'Amendment');
                amendments.add(m);
            }
            m.orderId = o.Id;
            m.orderNumber = o.OrderNumber;
            m.orderStatus = o.Status;
            m.orderDate = o.EffectiveDate;
            m.orderTotal = o.TotalAmount;
            m.products = products.containsKey(o.Id) ? String.join(products.get(o.Id), ', ') : null;
            Order rca = rcaOrders.get(String.valueOf(o.Id));
            if (rca != null) {
                m.migrationStatus = 'Succeeded';
                m.rcaRecordId = rca.Id;
                m.rcaRecordName = rca.OrderNumber;
            } else {
                m.migrationStatus = contractMigrated ? 'No RCA order' : 'Not migrated';
            }
        }
        List<FamilyMember> withoutOrder = new List<FamilyMember>();
        for (SBQQ__Quote__c q : quotes.values()) {
            if (quotesWithOrder.contains(q.Id)) { continue; }
            if (q.Id == originalId) {
                FamilyMember m = member(q, 'Original sale', 'Original');
                m.migrationStatus = 'Not migrated';
                originals.add(m);
            } else if (q.SBQQ__Ordered__c) {
                FamilyMember m = member(q, 'Amendment (no order)', 'Amendment');
                m.migrationStatus = 'Not migrated';
                withoutOrder.add(m);
            } else {
                FamilyMember m = member(q, 'Draft amendment', 'Draft');
                Migration_Job__c j = jobs.get(String.valueOf(q.Id));
                m.migrationStatus = j == null || String.isBlank(j.Status__c) ? 'Not migrated' : j.Status__c;
                m.errorCode = j?.Error_Code__c;
                m.rcaRecordId = j?.RCA_Quote__c;
                m.rcaRecordName = j?.RCA_Quote__r?.QuoteNumber;
                withoutOrder.add(m);
            }
        }

        ContractFamily f = new ContractFamily();
        f.contract = toRow(c, contractJob);
        f.accountId = c.AccountId;
        f.rcaContractNumber = contractJob?.RCA_Contract__r?.ContractNumber;
        f.members = new List<FamilyMember>();
        f.members.addAll(originals);
        f.members.addAll(amendments);
        f.members.addAll(withoutOrder);
        return f;
    }

    /** Creates a Contract Migration batch with one job per selected CPQ contract and dispatches it. Returns the batch Id. */
    @AuraEnabled
    public static Id startContractMigration(List<Id> contractIds) {
        if (contractIds == null || contractIds.isEmpty()) { throw error('Select at least one contract.'); }
        Set<String> keys = new Set<String>();
        for (Id i : contractIds) { keys.add(String.valueOf(i)); }
        if (keys.size() > MAX_SELECTED) { throw error('You can migrate at most ' + MAX_SELECTED + ' contracts at a time.'); }

        Map<Id, Contract> contracts = new Map<Id, Contract>([SELECT Id, ContractNumber, SBQQ__Quote__c, Legacy_CPQ_Contract__c,
                                                                    RCA_Managed__c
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
            // Phase 39 (D-158): migrated in place; the marker holds even if its job record is gone
            else if (c.RCA_Managed__c) { rejected.add(name + ': already migrated (in place)'); }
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
        if (ProductMigrationController.isProductBatch(s.batch.Type__c)) {
            throw error('Open this batch from the Products tab.');
        }
        s.jobs = [SELECT Id, Name, CPQ_Contract__c, CPQ_Contract__r.ContractNumber, CPQ_Contract__r.Migration_Test_Case__c, RCA_Contract__c, RCA_Contract__r.ContractNumber,
                         Status__c, Stage__c, Error_Code__c, Error_Message__c, Attempt__c, Order_Count__c, Asset_Count__c, Amount_Variance__c,
                         Started_At__c, Completed_At__c
                  FROM Migration_Job__c WHERE Migration_Batch__c = :batchId
                  AND Source_Type__c = 'Contract' ORDER BY Name];
        return s;
    }

    /** Moves the failed jobs of a contract batch into a new batch (same job records, next attempt) and dispatches it. */
    @AuraEnabled
    public static Id retryContractFailed(Id batchId) {
        Migration_Batch__c old = [SELECT Type__c FROM Migration_Batch__c WHERE Id = :batchId];
        if (old.Type__c != BATCH_TYPE) { throw error('This is not a contract migration batch.'); }
        List<Migration_Job__c> failed = [SELECT Id, Attempt__c FROM Migration_Job__c
                                         WHERE Migration_Batch__c = :batchId AND Status__c = 'Failed' AND Source_Type__c = 'Contract'];
        if (failed.isEmpty()) { throw error('This batch has no failed jobs to retry.'); }
        Migration_Batch__c batch = new Migration_Batch__c(Type__c = BATCH_TYPE, Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert batch;
        for (Migration_Job__c j : failed) { requeue(j, batch.Id); }
        update failed;
        System.enqueueJob(new ContractDispatchQueueable(batch.Id));
        return batch.Id;
    }

    // ---------- helpers ----------

    private static ContractRow toRow(Contract c, Migration_Job__c j) {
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
        return r;
    }

    private static FamilyMember member(SBQQ__Quote__c q, String label, String kind) {
        FamilyMember m = new FamilyMember();
        m.label = label;
        m.kind = kind;
        m.quoteId = q.Id;
        m.quoteName = q.Name;
        m.quoteType = q.SBQQ__Type__c;
        m.quoteStatus = q.SBQQ__Status__c;
        m.quoteStartDate = q.SBQQ__StartDate__c;
        m.quoteNetAmount = q.SBQQ__NetAmount__c;
        m.opportunityId = q.SBQQ__Opportunity2__c;
        m.opportunityName = q.SBQQ__Opportunity2__r?.Name;
        m.opportunityStage = q.SBQQ__Opportunity2__r?.StageName;
        return m;
    }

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
