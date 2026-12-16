/**
 * Server side of the Migration Console (spec 4.4). Basic version:
 * - No eligibility logic yet (DECISIONS D-39): every quote is returned as eligible; the Python worker validates.
 * - One job per CPQ quote (Idempotency_Key__c = CPQ quote Id), reused on every retry.
 */
public with sharing class MigrationConsoleController {

    public static final Integer MAX_QUOTES = 2000;
    // A job in one of these states blocks a new start for the same CPQ quote. A Succeeded job is re-migrated:
    // its RCA quote is deleted first (D-108).
    private static final Set<String> BLOCKING_STATUSES = new Set<String>{
        'Queued', 'Extracting', 'Validating', 'Transforming', 'Loading'
    };
    // Phase 17: a migration still running blocks a reprice; so does a reprice still running (unless stuck > 30 min).
    private static final Set<String> MIGRATION_RUNNING = new Set<String>{ 'Queued', 'Extracting', 'Validating', 'Transforming', 'Loading' };
    private static final Set<String> REPRICE_RUNNING = new Set<String>{ 'Queued', 'In Progress' };
    // Filter values besides the picklist values (Phase 17)
    public static final String FILTER_ALL = 'All';
    public static final String FILTER_NONE = 'None';
    @TestVisible private static Integer repriceStuckMinutes = 30;
    private static final Integer MAX_LISTED = 20;

    public class QuoteRow {
        @AuraEnabled public Id id;
        @AuraEnabled public String name;
        @AuraEnabled public String type;
        @AuraEnabled public String testCase;      // Migration_Test_Case__c (showcase catalog, docs/TEST-CASES.md)
        @AuraEnabled public String accountName;
        @AuraEnabled public String status;
        @AuraEnabled public Decimal netAmount;
        @AuraEnabled public Decimal lineCount;
        @AuraEnabled public Boolean eligible;
        @AuraEnabled public String ineligibleReason;
        @AuraEnabled public String migrationStatus;
        @AuraEnabled public String repriceStatus;
        @AuraEnabled public Id rcaQuoteId;
        @AuraEnabled public String rcaQuoteName;   // the migrated RCA quote's Name, shown as the RCA Quote link
    }

    /** Phase 40 (D-162): one CPQ quote line for the "View lines" pop-up of the Quotes tab. */
    public class QuoteLineRow {
        @AuraEnabled public Id id;
        @AuraEnabled public Decimal lineNumber;
        @AuraEnabled public String productCode;
        @AuraEnabled public String productName;
        @AuraEnabled public Decimal quantity;
        @AuraEnabled public Decimal listPrice;
        @AuraEnabled public Decimal discount;        // percent
        @AuraEnabled public Decimal netUnitPrice;
        @AuraEnabled public Decimal netTotal;
        @AuraEnabled public Date startDate;
        @AuraEnabled public Date endDate;
        @AuraEnabled public String segmentKey;
        @AuraEnabled public Decimal segmentIndex;
        @AuraEnabled public String segmentLabel;
        @AuraEnabled public String dimensionName;
        @AuraEnabled public String groupName;
        @AuraEnabled public Id requiredById;
        @AuraEnabled public String chargeType;
        @AuraEnabled public String billingFrequency;
        @AuraEnabled public Boolean isRamp;          // the quote migration's ramp rule (validate.py)
    }

    public class FilterOptions {
        @AuraEnabled public List<String> migration;
        @AuraEnabled public List<String> reprice;
    }

    /**
     * Phase 17: console filter values = All, None (no job / no reprice status), then the active values of the
     * Migration_Job__c.Status__c and Reprice_Status__c picklists, so the filters always match the statuses written.
     */
    @AuraEnabled(cacheable=true)
    public static FilterOptions getFilterOptions() {
        FilterOptions o = new FilterOptions();
        o.migration = withAllAndNone(Migration_Job__c.Status__c.getDescribe().getPicklistValues());
        o.reprice = withAllAndNone(Migration_Job__c.Reprice_Status__c.getDescribe().getPicklistValues());
        return o;
    }

    private static List<String> withAllAndNone(List<Schema.PicklistEntry> entries) {
        List<String> values = new List<String>{ FILTER_ALL, FILTER_NONE };
        for (Schema.PicklistEntry e : entries) {
            if (e.isActive()) { values.add(e.getValue()); }
        }
        return values;
    }

    public class BatchStatus {
        @AuraEnabled public Migration_Batch__c batch;
        @AuraEnabled public List<Migration_Job__c> jobs;
    }

    /**
     * Up to MAX_QUOTES (2000) unordered CPQ quotes (Type = Quote or Amendment).
     * migrationFilter / repriceFilter (Phase 17): All (or blank) = no filter; None = no job (never migrated) /
     * no reprice status (never repriced); any other value = that Migration_Job__c Status__c / Reprice_Status__c.
     */
    @AuraEnabled(cacheable=true)
    public static List<QuoteRow> getQuotes(String statusFilter, Id accountId, String migrationFilter, String repriceFilter,
                                           Boolean testCasesOnly) {
        // Phase 34: unordered CPQ amendment quotes are listed too; the service migrates them as native RCA amendment quotes
        // of the migrated contract (QUOTE_AMENDMENT_ENABLED).
        // Phase 37 (D-156): an ordered quote of any type is never listed; it is migrated with its contract (Contracts tab).
        String soql = 'SELECT Id, Name, SBQQ__Type__c, Migration_Test_Case__c, SBQQ__Status__c, SBQQ__Account__r.Name, SBQQ__NetAmount__c, SBQQ__LineItemCount__c'
            + ' FROM SBQQ__Quote__c WHERE SBQQ__Ordered__c = false AND SBQQ__Type__c IN (\'Quote\', \'Amendment\')';
        if (String.isNotBlank(statusFilter)) { soql += ' AND SBQQ__Status__c = :statusFilter'; }
        if (accountId != null) { soql += ' AND SBQQ__Account__c = :accountId'; }
        // Test cases only: the showcase catalog, in case order (TQ-01, TQ-02, ...)
        soql += testCasesOnly == true ? ' AND Migration_Test_Case__c != null ORDER BY Migration_Test_Case__c'
                                      : ' ORDER BY CreatedDate DESC';
        soql += ' LIMIT ' + MAX_QUOTES;
        List<SBQQ__Quote__c> quotes = Database.query(soql);

        Map<String, Migration_Job__c> jobs = jobsByKey(quotes);
        List<QuoteRow> rows = new List<QuoteRow>();
        for (SBQQ__Quote__c q : quotes) {
            Migration_Job__c job = jobs.get(String.valueOf(q.Id));
            if (!matches(migrationFilter, job?.Status__c) || !matches(repriceFilter, job?.Reprice_Status__c)) { continue; }

            QuoteRow r = new QuoteRow();
            r.id = q.Id;
            r.name = q.Name;
            r.type = q.SBQQ__Type__c;
            r.testCase = q.Migration_Test_Case__c;
            r.accountName = q.SBQQ__Account__r?.Name;
            r.status = q.SBQQ__Status__c;
            r.netAmount = q.SBQQ__NetAmount__c;
            r.lineCount = q.SBQQ__LineItemCount__c;
            r.eligible = true;            // D-39: eligibility check comes later
            r.ineligibleReason = null;
            r.migrationStatus = job?.Status__c;
            r.repriceStatus = job?.Reprice_Status__c;
            r.rcaQuoteId = job?.RCA_Quote__c;
            r.rcaQuoteName = job?.RCA_Quote__r?.Name;
            rows.add(r);
        }
        return rows;
    }

    /** Creates a batch and its jobs, then dispatches the batch to the migration service. Returns the batch Id. */
    @AuraEnabled
    public static Id startMigration(List<Id> cpqQuoteIds) {
        if (cpqQuoteIds == null || cpqQuoteIds.isEmpty()) { throw error('Select at least one quote.'); }
        if (cpqQuoteIds.size() > MAX_QUOTES) { throw error('You can migrate at most ' + MAX_QUOTES + ' quotes at a time.'); }
        Set<String> keys = new Set<String>();
        for (Id i : cpqQuoteIds) { keys.add(String.valueOf(i)); }
        Map<String, Migration_Job__c> existing = new Map<String, Migration_Job__c>();
        for (Migration_Job__c j : [SELECT Id, Idempotency_Key__c, Status__c, Attempt__c, Reprice_Status__c
                                   FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys]) {
            existing.put(j.Idempotency_Key__c, j);
        }
        // Phase 37 (D-156): an ordered quote is still queued, and the service fails its job with ALREADY_ORDERED; the RCA
        // quote migrated from it earlier is kept, so it is never deleted for a re-migration here.
        Set<String> ordered = new Set<String>();
        for (SBQQ__Quote__c q : [SELECT Id FROM SBQQ__Quote__c WHERE Id IN :cpqQuoteIds AND SBQQ__Ordered__c = true]) {
            ordered.add(String.valueOf(q.Id));
        }
        List<String> blocked = new List<String>();
        Set<String> remigrate = new Set<String>();
        for (Migration_Job__c j : existing.values()) {
            if (BLOCKING_STATUSES.contains(j.Status__c)) { blocked.add(j.Idempotency_Key__c + ' (' + j.Status__c + ')'); }
            else if (REPRICE_RUNNING.contains(j.Reprice_Status__c)) { blocked.add(j.Idempotency_Key__c + ' (reprice ' + j.Reprice_Status__c + ')'); }
            else if (j.Status__c == 'Succeeded' && !ordered.contains(j.Idempotency_Key__c)) { remigrate.add(j.Idempotency_Key__c); }
        }
        if (!blocked.isEmpty()) { throw error('Migration or reprice still running: ' + String.join(blocked, ', ')); }

        // Re-migration (D-108): remove the existing RCA quote so the worker creates exactly one new one.
        if (!remigrate.isEmpty()) {
            if (!Schema.sObjectType.Quote.isDeletable()) { throw error('You do not have permission to delete quotes.'); }
            delete [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :remigrate];
            for (String key : remigrate) {
                Migration_Job__c j = existing.get(key);
                j.RCA_Quote__c = null;
            }
        }

        Migration_Batch__c batch = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert batch;

        List<Migration_Job__c> toInsert = new List<Migration_Job__c>();
        List<Migration_Job__c> toUpdate = new List<Migration_Job__c>();
        for (String key : keys) {
            Migration_Job__c j = existing.get(key);
            if (j == null) {
                toInsert.add(new Migration_Job__c(Migration_Batch__c = batch.Id, CPQ_Quote__c = key,
                    Idempotency_Key__c = key, Status__c = 'Queued', Attempt__c = 1));
            } else {
                toUpdate.add(requeue(j, batch.Id));   // a Failed job: same record, next attempt
            }
        }
        insert toInsert;
        update toUpdate;

        System.enqueueJob(new MigrationDispatchQueueable(batch.Id));
        return batch.Id;
    }

    /**
     * Phase 17: reprices the selected (already migrated) quotes as a new batch of Type__c = Reprice.
     * All or nothing: if any selected quote is not migrated, or its migration/reprice is still running, the whole
     * request is rejected with a list of those quotes. Every accepted quote is repriced, priced or not.
     * The jobs move into the new batch (like retryFailed, D-43). Returns the Reprice batch Id.
     */
    @AuraEnabled
    public static Id startReprice(List<Id> cpqQuoteIds) {
        if (cpqQuoteIds == null || cpqQuoteIds.isEmpty()) { throw error('Select at least one quote.'); }
        if (cpqQuoteIds.size() > MAX_QUOTES) { throw error('You can reprice at most ' + MAX_QUOTES + ' quotes at a time.'); }

        Set<String> keys = new Set<String>();
        for (Id i : cpqQuoteIds) { keys.add(String.valueOf(i)); }
        Map<String, Migration_Job__c> jobs = new Map<String, Migration_Job__c>();
        for (Migration_Job__c j : [SELECT Id, Idempotency_Key__c, Status__c, RCA_Quote__c, Reprice_Status__c, LastModifiedDate
                                   FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys]) {
            jobs.put(j.Idempotency_Key__c, j);
        }
        Map<Id, String> names = new Map<Id, String>();
        for (SBQQ__Quote__c q : [SELECT Id, Name FROM SBQQ__Quote__c WHERE Id IN :cpqQuoteIds]) { names.put(q.Id, q.Name); }

        Datetime stuckBefore = System.now().addMinutes(-repriceStuckMinutes);
        List<String> rejected = new List<String>();
        for (String key : keys) {
            Migration_Job__c j = jobs.get(key);
            String reason = null;
            if (j == null || (j.Status__c != 'Succeeded' && !MIGRATION_RUNNING.contains(j.Status__c)) || (j.Status__c == 'Succeeded' && j.RCA_Quote__c == null)) {
                reason = 'not migrated';
            } else if (MIGRATION_RUNNING.contains(j.Status__c)) {
                reason = 'migration in progress';
            } else if (REPRICE_RUNNING.contains(j.Reprice_Status__c) && j.LastModifiedDate > stuckBefore) {
                reason = 'reprice in progress';
            }
            if (reason != null) {
                String n = names.containsKey(key) ? names.get(key) : key;
                rejected.add(n + ': ' + reason);
            }
        }
        if (!rejected.isEmpty()) {
            rejected.sort();
            List<String> shown = new List<String>();
            for (Integer i = 0; i < Math.min(MAX_LISTED, rejected.size()); i++) { shown.add(rejected[i]); }
            throw error('Nothing was repriced. ' + rejected.size() + ' of ' + keys.size() + ' selected quotes cannot be repriced: '
                + String.join(shown, '; ') + (rejected.size() > MAX_LISTED ? '; …' : ''));
        }

        Migration_Batch__c batch = new Migration_Batch__c(Type__c = 'Reprice', Status__c = 'Completed',
            Reprice_Status__c = 'Not Started', Requested_By__c = UserInfo.getUserId());
        insert batch;
        List<Migration_Job__c> toUpdate = new List<Migration_Job__c>();
        for (Migration_Job__c j : jobs.values()) {
            toUpdate.add(new Migration_Job__c(Id = j.Id, Migration_Batch__c = batch.Id, Reprice_Status__c = 'Queued',
                Reprice_Error__c = null, Repriced_At__c = null, Reprice_Tracker_Id__c = null));
        }
        update toUpdate;

        System.enqueueJob(new MigrationRepriceQueueable(batch.Id));
        return batch.Id;
    }

    /** Batch and its jobs, for polling. */
    @AuraEnabled
    public static BatchStatus getBatchStatus(Id batchId) {
        BatchStatus s = new BatchStatus();
        s.batch = [SELECT Id, Name, Type__c, Status__c, Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c,
                          Submitted_At__c, Completed_At__c, Service_Request_Id__c, Dispatch_Response__c,
                          Reprice_Status__c, Reprice_Started_At__c, Reprice_Completed_At__c, Repriced_Jobs__c, Reprice_Failed_Jobs__c
                   FROM Migration_Batch__c WHERE Id = :batchId];
        if (ProductMigrationController.isProductBatch(s.batch.Type__c)) {
            throw error('Open this batch from the Products tab.');
        }
        s.jobs = [SELECT Id, Name, CPQ_Quote__c, CPQ_Quote__r.Name, CPQ_Quote__r.Migration_Test_Case__c, Status__c, Error_Code__c, Error_Message__c,
                         RCA_Quote__c, Attempt__c, Migrated_Line_Count__c, Reprice_Status__c, Reprice_Error__c, Repriced_At__c
                  FROM Migration_Job__c WHERE Migration_Batch__c = :batchId
                  AND (Source_Type__c = 'Quote' OR Source_Type__c = null) ORDER BY Name];
        return s;
    }

    /** Moves the failed jobs of a batch into a new batch (same job records) and dispatches it. Returns the new batch Id. */
    @AuraEnabled
    public static Id retryFailed(Id batchId) {
        String batchType = [SELECT Type__c FROM Migration_Batch__c WHERE Id = :batchId].Type__c;
        if (ProductMigrationController.isProductBatch(batchType)) {
            throw error('Retry this batch from the Products tab.');
        }
        if (batchType == ContractMigrationController.BATCH_TYPE) {
            throw error('This is a contract migration batch; retry it from the Contracts tab.');
        }
        List<Migration_Job__c> failed = [SELECT Id, Attempt__c FROM Migration_Job__c
                                         WHERE Migration_Batch__c = :batchId AND Status__c = 'Failed'
                                         AND (Source_Type__c = 'Quote' OR Source_Type__c = null)];
        if (failed.isEmpty()) { throw error('This batch has no failed jobs to retry.'); }

        Migration_Batch__c batch = new Migration_Batch__c(Type__c = 'Migration', Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert batch;
        for (Migration_Job__c j : failed) { requeue(j, batch.Id); }
        update failed;

        System.enqueueJob(new MigrationDispatchQueueable(batch.Id));
        return batch.Id;
    }

    /** Deletes a migrated RCA quote and marks its job Failed / DELETED_BY_USER, so the CPQ quote can be migrated again. */
    @AuraEnabled
    public static void deleteMigratedQuote(Id rcaQuoteId) {
        if (!Schema.sObjectType.Quote.isDeletable()) { throw error('You do not have permission to delete quotes.'); }
        List<Quote> quotes = [SELECT Id FROM Quote WHERE Id = :rcaQuoteId];
        if (quotes.isEmpty()) { throw error('RCA quote not found: ' + rcaQuoteId); }

        List<Migration_Job__c> jobs = [SELECT Id FROM Migration_Job__c WHERE RCA_Quote__c = :rcaQuoteId];
        for (Migration_Job__c j : jobs) {
            j.Status__c = 'Failed';
            j.Error_Code__c = 'DELETED_BY_USER';
            j.Error_Message__c = 'RCA quote ' + rcaQuoteId + ' deleted by ' + UserInfo.getName() + ' on ' + System.now().format();
            j.RCA_Quote__c = null;
            clearReprice(j);
        }
        update jobs;
        delete quotes;
    }

    /**
     * Phase 40 (D-162): the CPQ lines of one quote, for the "View lines" pop-up; read only, loaded on every open
     * (not cacheable). A line is a ramp line when it has a segment key, a segment index or a price dimension: the same
     * rule as the quote migration (migration-service validate.py). The pop-up groups the lines into years and bundles.
     */
    @AuraEnabled
    public static List<QuoteLineRow> getQuoteLines(Id quoteId) {
        if (quoteId == null || quoteId.getSObjectType() != SBQQ__Quote__c.SObjectType) { throw error('This is not a CPQ quote.'); }
        List<QuoteLineRow> rows = new List<QuoteLineRow>();
        for (SBQQ__QuoteLine__c l : [SELECT Id, SBQQ__Number__c, SBQQ__ProductCode__c, SBQQ__ProductName__c, SBQQ__Quantity__c,
                                            SBQQ__ListPrice__c, SBQQ__Discount__c, SBQQ__NetPrice__c, SBQQ__NetTotal__c,
                                            SBQQ__EffectiveStartDate__c, SBQQ__EffectiveEndDate__c, SBQQ__SegmentKey__c,
                                            SBQQ__SegmentIndex__c, SBQQ__SegmentLabel__c, SBQQ__Dimension__c, SBQQ__Dimension__r.Name,
                                            SBQQ__Group__r.Name, SBQQ__RequiredBy__c, SBQQ__ChargeType__c, SBQQ__BillingFrequency__c
                                     FROM SBQQ__QuoteLine__c WHERE SBQQ__Quote__c = :quoteId
                                     ORDER BY SBQQ__Number__c NULLS LAST, SBQQ__SegmentIndex__c NULLS FIRST, Id
                                     LIMIT :MAX_QUOTES]) {
            QuoteLineRow r = new QuoteLineRow();
            r.id = l.Id;
            r.lineNumber = l.SBQQ__Number__c;
            r.productCode = l.SBQQ__ProductCode__c;
            r.productName = l.SBQQ__ProductName__c;
            r.quantity = l.SBQQ__Quantity__c;
            r.listPrice = l.SBQQ__ListPrice__c;
            r.discount = l.SBQQ__Discount__c;
            r.netUnitPrice = l.SBQQ__NetPrice__c;
            r.netTotal = l.SBQQ__NetTotal__c;
            r.startDate = l.SBQQ__EffectiveStartDate__c;
            r.endDate = l.SBQQ__EffectiveEndDate__c;
            r.segmentKey = l.SBQQ__SegmentKey__c;
            r.segmentIndex = l.SBQQ__SegmentIndex__c;
            r.segmentLabel = l.SBQQ__SegmentLabel__c;
            r.dimensionName = l.SBQQ__Dimension__r?.Name;
            r.groupName = l.SBQQ__Group__r?.Name;
            r.requiredById = l.SBQQ__RequiredBy__c;
            r.chargeType = l.SBQQ__ChargeType__c;
            r.billingFrequency = l.SBQQ__BillingFrequency__c;
            r.isRamp = String.isNotBlank(l.SBQQ__SegmentKey__c) || l.SBQQ__SegmentIndex__c != null || l.SBQQ__Dimension__c != null;
            rows.add(r);
        }
        return rows;
    }

    // ---------- helpers ----------

    private static Migration_Job__c requeue(Migration_Job__c j, Id batchId) {
        j.Migration_Batch__c = batchId;
        j.Status__c = 'Queued';
        j.Attempt__c = (j.Attempt__c == null ? 1 : j.Attempt__c) + 1;
        j.Error_Code__c = null;
        j.Error_Message__c = null;
        j.Started_At__c = null;
        j.Completed_At__c = null;
        clearReprice(j);
        return j;
    }

    private static void clearReprice(Migration_Job__c j) {
        j.Reprice_Status__c = null;
        j.Reprice_Error__c = null;
        j.Repriced_At__c = null;
    }

    private static Boolean matches(String filter, String value) {
        if (String.isBlank(filter) || filter == FILTER_ALL) { return true; }
        if (filter == FILTER_NONE) { return String.isBlank(value); }
        return filter == value;
    }

    private static Map<String, Migration_Job__c> jobsByKey(List<SBQQ__Quote__c> quotes) {
        Set<String> keys = new Set<String>();
        for (SBQQ__Quote__c q : quotes) { keys.add(String.valueOf(q.Id)); }
        Map<String, Migration_Job__c> m = new Map<String, Migration_Job__c>();
        for (Migration_Job__c j : [SELECT Idempotency_Key__c, Status__c, Reprice_Status__c, RCA_Quote__c, RCA_Quote__r.Name FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys]) {
            m.put(j.Idempotency_Key__c, j);
        }
        return m;
    }

    private static AuraHandledException error(String message) {
        AuraHandledException e = new AuraHandledException(message);
        e.setMessage(message);   // so callers and tests can read getMessage()
        return e;
    }
}
