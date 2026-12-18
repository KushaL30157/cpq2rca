/** Products tab configuration, dispatch, tracking and report access. */
public with sharing class ProductMigrationController {
    public static final String PREVIEW_TYPE = 'Product Preview';
    public static final String MIGRATION_TYPE = 'Product Migration';
    public static final String QUEUED = 'PRODUCT_QUEUED:';
    private static final Integer PRODUCT_PAGE = 100;
    private static final Integer ARTIFACT_PAGE = 50;
    private static final Integer INLINE_LIMIT = 750000;
    private static final Set<String> TYPES = new Set<String>{ PREVIEW_TYPE, MIGRATION_TYPE };

    public static Boolean isProductBatch(String batchType) {
        return batchType == PREVIEW_TYPE || batchType == MIGRATION_TYPE;
    }

    public static String jobKey(Id batchId, Id sourceProductId) {
        return 'product:' + batchId + ':' + sourceProductId;
    }

    public class Options {
        @AuraEnabled public List<Pricebook2> books { get; set; }
        @AuraEnabled public List<ProductCatalog> catalogs { get; set; }
    }

    public class ProductPage {
        @AuraEnabled public List<Product2> products { get; set; }
        @AuraEnabled public Id nextCursor { get; set; }
    }

    public class BatchView {
        @AuraEnabled public Migration_Batch__c batch { get; set; }
        @AuraEnabled public List<Migration_Job__c> jobs { get; set; }
        @AuraEnabled public List<ContentVersion> files { get; set; }
        @AuraEnabled public Boolean canExecute { get; set; }
        @AuraEnabled public Boolean canRetry { get; set; }
        @AuraEnabled public Boolean canRollback { get; set; }
    }

    public class ArtifactPage {
        @AuraEnabled public String summary { get; set; }
        @AuraEnabled public String rows { get; set; }
        @AuraEnabled public Integer total { get; set; }
        @AuraEnabled public Boolean downloadOnly { get; set; }
    }

    @AuraEnabled(cacheable=true)
    public static Options getOptions() {
        Options result = new Options();
        result.books = [SELECT Id, Name, IsStandard FROM Pricebook2 WHERE IsActive = true WITH USER_MODE ORDER BY IsStandard DESC, Name];
        result.catalogs = [SELECT Id, Name FROM ProductCatalog WHERE CatalogType = 'Sales' WITH USER_MODE ORDER BY Name];
        return result;
    }

    @AuraEnabled
    public static ProductPage getProducts(String search, Boolean testOnly, Id cursor) {
        String term = '%' + (search == null ? '' : search.trim().left(100).replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')) + '%';
        Map<String, Object> bindings = new Map<String, Object>{ 'term' => term, 'cursor' => cursor, 'pageSize' => PRODUCT_PAGE + 1 };
        String filter = (testOnly == true ? ' AND Migration_Test_Case__c != null' : '')
            + (cursor == null ? '' : ' AND Id > :cursor');
        ProductPage result = new ProductPage();
        result.products = Database.queryWithBinds(
            'SELECT Id, Name, ProductCode, Family, SBQQ__SubscriptionType__c, Migration_Test_Case__c FROM Product2 '
            + 'WHERE IsActive = true AND Legacy_CPQ_Product__c = null AND SBQQ__SubscriptionType__c != null '
            + 'AND (Name LIKE :term OR ProductCode LIKE :term OR Migration_Test_Case__c LIKE :term)'
            + filter + ' ORDER BY Id LIMIT :pageSize', bindings, AccessLevel.USER_MODE
        );
        if (result.products.size() > PRODUCT_PAGE) {
            result.products.remove(PRODUCT_PAGE);
            result.nextCursor = result.products[PRODUCT_PAGE - 1].Id;
        }
        return result;
    }

    @AuraEnabled
    public static List<Migration_Batch__c> getRecentBatches() {
        Id actor = UserInfo.getUserId();
        return [SELECT Id, Name, Type__c, Status__c, CreatedDate FROM Migration_Batch__c
                WHERE Type__c IN :TYPES AND Requested_By__c = :actor WITH USER_MODE ORDER BY CreatedDate DESC, Id DESC LIMIT 30];
    }

    @AuraEnabled
    public static Id startPreview(String configuration) {
        try {
            validateConfig(configuration);
        } catch (AuraHandledException e) {
            throw e;
        } catch (Exception e) {
            throw problem('Choose valid products, structures, a catalog and price book mappings.');
        }
        return startBatch(PREVIEW_TYPE, configuration, null);
    }

    @AuraEnabled
    public static Id startExecution(Id previewId) {
        Migration_Batch__c preview = ownBatch(previewId, true);
        if (!executable(preview, files(previewId))) {
            throw problem('Choose a completed product preview with eligible jobs and zero blockers.');
        }
        List<Migration_Batch__c> previous = [SELECT Id FROM Migration_Batch__c WHERE Preview_Batch__c = :previewId
                                             AND Type__c = :MIGRATION_TYPE LIMIT 1];
        return previous.isEmpty() ? startBatch(MIGRATION_TYPE, preview.Configuration__c, previewId) : previous[0].Id;
    }

    @AuraEnabled
    public static void retryExecution(Id batchId) {
        Migration_Batch__c batch = ownBatch(batchId, true);
        if (!retryable(batch)) {
            throw problem('This product batch is unavailable for retry.');
        }
        queue(batch, 'RETRY');
    }

    @AuraEnabled
    public static void rollbackExecution(Id batchId, Boolean confirm) {
        Migration_Batch__c batch = ownBatch(batchId, true);
        if (confirm != true || !rollbackable(batch)) {
            throw problem('Choose a recoverable or completed product migration and confirm rollback.');
        }
        queue(batch, 'ROLLBACK');
    }

    @AuraEnabled
    public static BatchView getBatch(Id batchId) {
        BatchView view = new BatchView();
        view.batch = ownBatch(batchId, false);
        view.files = files(batchId);
        view.canExecute = executable(view.batch, view.files);
        view.canRetry = retryable(view.batch);
        view.canRollback = rollbackable(view.batch);
        view.jobs = [SELECT Id, Name, CPQ_Product__c, CPQ_Product__r.Name, RCA_Product__c, RCA_Product__r.Name,
                     Status__c, Outcome__c, Runtime_Ready__c, Error_Code__c, Error_Message__c, Pending_Dependencies__c
                     FROM Migration_Job__c WHERE Migration_Batch__c = :batchId AND Source_Type__c = 'Product'
                     WITH USER_MODE ORDER BY Name LIMIT 200];
        return view;
    }

    @AuraEnabled
    public static ArtifactPage getArtifactPage(Id batchId, Id versionId, String section, Integer page) {
        ownBatch(batchId, false);
        ContentVersion chosen;
        for (ContentVersion candidate : files(batchId)) {
            if (candidate.Id == versionId) {
                chosen = candidate;
                break;
            }
        }
        if (chosen == null || !new Set<String>{'records', 'issues', 'products', 'removedOrRestored', 'retained', 'errors'}.contains(section)) {
            throw problem('Choose an available product batch File and report section.');
        }
        ArtifactPage result = new ArtifactPage();
        result.downloadOnly = chosen.ContentSize > INLINE_LIMIT;
        result.total = 0;
        result.rows = '[]';
        if (result.downloadOnly) {
            return result;
        }
        Blob data = [SELECT VersionData FROM ContentVersion WHERE Id = :versionId WITH USER_MODE].VersionData;
        Map<String, Object> artifact = (Map<String, Object>) JSON.deserializeUntyped(data.toString());
        result.summary = JSON.serialize(new Map<String, Object>{
            'summary' => artifact.get('summary'), 'refresh' => artifact.get('refresh'),
            'refreshPending' => artifact.get('refreshPending'), 'complete' => artifact.get('complete')
        });
        List<Object> allRows = (List<Object>) artifact.get(section);
        if (allRows == null) {
            return result;
        }
        result.total = allRows.size();
        List<Object> visible = new List<Object>();
        Integer first = Math.min(result.total, Math.max(0, Math.min(100000, page == null ? 0 : page)) * ARTIFACT_PAGE);
        for (Integer i = first; i < Math.min(first + ARTIFACT_PAGE, result.total); i++) {
            Map<String, Object> item = (Map<String, Object>) allRows[i];
            item.remove('source'); // The File retains complete source evidence.
            item.remove('before');
            item.remove('fields');
            visible.add(item);
        }
        result.rows = JSON.serialize(visible);
        return result;
    }

    private static Id startBatch(String batchType, String configuration, Id previewId) {
        Migration_Batch__c batch = new Migration_Batch__c(Type__c = batchType, Status__c = 'Submitted',
            Submitted_At__c = System.now(), Requested_By__c = UserInfo.getUserId(), Configuration__c = configuration,
            Preview_Batch__c = previewId);
        insert as user batch;
        queue(batch, batchType == PREVIEW_TYPE ? 'PREVIEW' : 'EXECUTE');
        return batch.Id;
    }

    private static void queue(Migration_Batch__c batch, String mode) {
        String marker = QUEUED + mode + ':' + String.valueOf(System.now().getTime());
        // These bookkeeping fields belong to the dispatcher and the service.
        update new Migration_Batch__c(Id = batch.Id, Dispatch_Response__c = marker);
        System.enqueueJob(new ProductDispatchQueueable(batch.Id, mode, marker));
    }

    private static Migration_Batch__c ownBatch(Id batchId, Boolean lockRow) {
        List<Migration_Batch__c> rows = Database.queryWithBinds(
            'SELECT Id, Name, Type__c, Status__c, Requested_By__c, Configuration__c, Dispatch_Response__c, '
            + 'Preview_Hash__c, Preview_Blocker_Count__c, Preview_Warning_Count__c, Preview_Batch__c, '
            + 'Total_Jobs__c, Succeeded_Jobs__c, Failed_Jobs__c, Product_Migrated_Count__c, Product_Reused_Count__c, '
            + 'Product_Skipped_Count__c, Product_Partial_Count__c, Product_Runtime_Ready_Count__c '
            + 'FROM Migration_Batch__c WHERE Id = :batchId AND Type__c IN :types AND Requested_By__c = :actor'
            + (lockRow ? ' FOR UPDATE' : ''),
            new Map<String, Object>{'batchId' => batchId, 'types' => TYPES, 'actor' => UserInfo.getUserId()},
            AccessLevel.USER_MODE
        );
        if (rows.isEmpty()) {
            throw problem('Product batch is unavailable.');
        }
        return rows[0];
    }

    private static List<ContentVersion> files(Id batchId) {
        Set<Id> documentIds = new Set<Id>();
        for (ContentDocumentLink link : [SELECT ContentDocumentId FROM ContentDocumentLink WHERE LinkedEntityId = :batchId WITH USER_MODE]) {
            documentIds.add(link.ContentDocumentId);
        }
        List<ContentVersion> result = new List<ContentVersion>();
        Set<String> seen = new Set<String>();
        for (ContentVersion version : [
            SELECT Id, Title, ContentSize, ContentDocumentId FROM ContentVersion
            WHERE IsLatest = true AND ContentDocumentId IN :documentIds
                AND Title IN ('D1 Product Preview', 'D1 Migration Report', 'D1 Rollback Report')
            WITH USER_MODE ORDER BY CreatedDate DESC, Id DESC
        ]) {
            if (seen.add(version.Title)) {
                result.add(version);
            }
        }
        return result;
    }

    private static Boolean executable(Migration_Batch__c batch, List<ContentVersion> artifacts) {
        return batch.Type__c == PREVIEW_TYPE && batch.Status__c == 'Completed' && batch.Preview_Blocker_Count__c == 0
            && String.isNotBlank(batch.Preview_Hash__c) && !artifacts.isEmpty()
            && batch.Succeeded_Jobs__c > (batch.Product_Skipped_Count__c == null ? 0 : batch.Product_Skipped_Count__c);
    }

    private static Boolean available(Migration_Batch__c batch) {
        if (batch.Type__c != MIGRATION_TYPE) {
            return false;
        }
        String marker = batch.Dispatch_Response__c;
        if (marker == null || !marker.startsWith(QUEUED)) {
            return true;
        }
        Long queuedAt = Long.valueOf(marker.substringAfterLast(':'));
        return System.now().getTime() - queuedAt > 120000;
    }

    private static Boolean retryable(Migration_Batch__c batch) {
        String detail = batch.Dispatch_Response__c == null ? '' : batch.Dispatch_Response__c;
        return available(batch) && !detail.startsWith('ROLL') && !detail.startsWith('PREVIEW_STALE')
            && !detail.startsWith('SOURCE_CHANGED') && (batch.Status__c == 'Dispatch Failed'
            || batch.Status__c == 'Completed With Errors' || batch.Status__c == 'Completed'
            || batch.Status__c == 'In Progress' || detail.startsWith(QUEUED)
            || detail.startsWith('RECOVERY_REQUIRED') || detail.startsWith('PRODUCT_DISPATCH_UNCONFIRMED')
            || detail.startsWith('PRODUCT_BATCH_BUSY'));
    }

    private static Boolean rollbackable(Migration_Batch__c batch) {
        String detail = batch.Dispatch_Response__c == null ? '' : batch.Dispatch_Response__c;
        return available(batch) && String.isNotBlank(batch.Preview_Hash__c) && detail != 'ROLLED_BACK'
            && (batch.Status__c == 'Completed' || batch.Status__c == 'Completed With Errors'
                || detail.startsWith('RECOVERY_REQUIRED') || detail.startsWith('PRODUCT_DISPATCH_UNCONFIRMED'));
    }

    private static void validateConfig(String raw) {
        if (String.isBlank(raw) || raw.length() > 32000) {
            throw problem('Product configuration is missing or too large.');
        }
        Map<String, Object> config = (Map<String, Object>) JSON.deserializeUntyped(raw);
        String scope = (String) config.get('selection');
        List<Object> products = (List<Object>) config.get('product_ids');
        List<Object> structures = (List<Object>) config.get('structures');
        if (config.get('strategy') != 'create_new' || !new Set<String>{'all', 'selected'}.contains(scope)
            || products == null || (scope == 'selected') != !products.isEmpty() || structures == null || structures.isEmpty()
            || config.get('include_price_entries') == null) {
            throw problem('Choose a product selection, structure and price entry option.');
        }
        for (Object item : structures) {
            if (item != 'standalone' && item != 'bundle') {
                throw problem('Choose a supported product structure.');
            }
        }
        Set<Id> ids = new Set<Id>();
        for (Object item : products) {
            ids.add(Id.valueOf((String) item));
        }
        if (!ids.isEmpty() && (ids.size() != products.size() || ids.size() != [
            SELECT COUNT() FROM Product2 WHERE Id IN :ids AND IsActive = true AND Legacy_CPQ_Product__c = null
                AND SBQQ__SubscriptionType__c != null WITH USER_MODE
        ])) {
            throw problem('Select unique active CPQ products from the product list.');
        }
        validateTargets(config);
    }

    private static void validateTargets(Map<String, Object> config) {
        Map<Id, Pricebook2> books = new Map<Id, Pricebook2>([SELECT Id, IsStandard FROM Pricebook2 WHERE IsActive = true WITH USER_MODE]);
        List<Object> mappings = (List<Object>) config.get('price_books');
        if (mappings == null || mappings.isEmpty()) {
            throw problem('Add at least one active source price book.');
        }
        Set<Id> sources = new Set<Id>();
        for (Object item : mappings) {
            Map<String, Object> mapping = (Map<String, Object>) item;
            Id sourceId = Id.valueOf((String) mapping.get('source_id'));
            String mode = (String) mapping.get('mode');
            if (!books.containsKey(sourceId) || !sources.add(sourceId)
                || !new Set<String>{'reuse', 'existing', 'create'}.contains(mode)
                || (books.get(sourceId).IsStandard && mode != 'reuse')
                || (mode == 'existing' && !books.containsKey(Id.valueOf((String) mapping.get('target_id'))))
                || (mode == 'create' && String.isBlank((String) mapping.get('name')))) {
                throw problem('Choose one valid mapping per source price book. The Standard Price Book can only be reused.');
            }
        }
        Map<String, Object> catalog = (Map<String, Object>) config.get('catalog');
        if (catalog.get('mode') == 'create') {
            if (String.isBlank((String) catalog.get('name'))) {
                throw problem('Enter the name of the new Sales catalog.');
            }
        } else {
            Id targetId = Id.valueOf((String) catalog.get('target_id'));
            if (catalog.get('mode') != 'reuse' || [SELECT COUNT() FROM ProductCatalog WHERE Id = :targetId
                                                  AND CatalogType = 'Sales' WITH USER_MODE] != 1) {
                throw problem('Choose an existing Sales catalog.');
            }
        }
    }

    private static AuraHandledException problem(String text) {
        AuraHandledException error = new AuraHandledException(text);
        error.setMessage(text);
        return error;
    }
}
