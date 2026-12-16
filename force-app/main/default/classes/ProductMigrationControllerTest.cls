@IsTest
private class ProductMigrationControllerTest {
    private class DispatchMock implements HttpCalloutMock {
        private final Integer code;
        private final String operation;

        DispatchMock(Integer code, String operation) {
            this.code = code;
            this.operation = operation;
        }

        public HttpResponse respond(HttpRequest request) {
            Assert.areEqual('POST', request.getMethod());
            Map<String, Object> payload = (Map<String, Object>) JSON.deserializeUntyped(request.getBody());
            Assert.areEqual(UserInfo.getOrganizationId(), payload.get('orgId'));
            if (operation == 'ROLLBACK') {
                Assert.isTrue(request.getEndpoint().endsWith('/rollback'));
                Assert.areEqual(true, payload.get('confirm'));
            } else {
                Assert.areEqual(ProductDispatchQueueable.ENDPOINT, request.getEndpoint());
                Assert.areEqual(operation, payload.get('mode'));
                Assert.isNotNull(payload.get('batchId'));
            }
            HttpResponse response = new HttpResponse();
            response.setStatusCode(code);
            response.setBody('{"requestId":"test-product-request"}');
            return response;
        }
    }

    @TestSetup
    static void setup() {
        insert new Product2(Name='D1 Batch Fixture', ProductCode='D1-CTRL', IsActive=true,
                            SBQQ__SubscriptionType__c='One-time', Migration_Test_Case__c='TP-control');
        insert new ProductCatalog(Name='D1 Controller Catalog', CatalogType='Sales');
        update new Pricebook2(Id=Test.getStandardPricebookId(), IsActive=true);
    }

    private static String configuration(Boolean selected) {
        Id product = [SELECT Id FROM Product2 WHERE ProductCode='D1-CTRL'].Id;
        Id catalog = [SELECT Id FROM ProductCatalog WHERE Name='D1 Controller Catalog'].Id;
        return JSON.serialize(new Map<String, Object>{
            'strategy' => 'create_new', 'selection' => selected ? 'selected' : 'all',
            'product_ids' => selected ? new List<Id>{product} : new List<Id>(),
            'structures' => new List<String>{'standalone','bundle'},
            'catalog' => new Map<String, Object>{'mode'=>'reuse', 'target_id'=>catalog},
            'price_books' => new List<Object>{new Map<String, Object>{'source_id'=>Test.getStandardPricebookId(),'mode'=>'reuse'}},
            'include_price_entries' => true
        });
    }

    private static Migration_Batch__c batch(String type, String state) {
        Migration_Batch__c record = new Migration_Batch__c(Type__c=type, Status__c=state,
            Requested_By__c=UserInfo.getUserId(), Preview_Hash__c='test-hash', Preview_Blocker_Count__c=0,
            Product_Skipped_Count__c=0, Configuration__c=configuration(true));
        insert record;
        return record;
    }

    @IsTest
    static void readOptionsAndDispatchPreview() {
        ProductMigrationController.Options options = ProductMigrationController.getOptions();
        Assert.isFalse(options.catalogs.isEmpty());
        Assert.isFalse(options.books.isEmpty());
        Assert.areEqual(1, ProductMigrationController.getProducts('D1-CTRL', true, null).products.size());
        Assert.areEqual(0, ProductMigrationController.getProducts('%', false, null).products.size());
        try {
            ProductMigrationController.startPreview('{}');
            Assert.fail('Invalid configuration accepted');
        } catch (AuraHandledException expected) {}
        Test.setMock(HttpCalloutMock.class, new DispatchMock(202, 'PREVIEW'));
        Test.startTest();
        Id id = ProductMigrationController.startPreview(configuration(false));
        Test.stopTest();
        ProductMigrationController.BatchView view = ProductMigrationController.getBatch(id);
        Assert.areEqual('Submitted', view.batch.Status__c);
        Assert.isFalse(view.canExecute);
        Assert.areEqual(id, ProductMigrationController.getRecentBatches()[0].Id);
    }

    @IsTest
    static void approvedPreviewStartsOnceAndReadsArtifactPage() {
        Migration_Batch__c preview = batch('Product Preview', 'Completed');
        Id product = [SELECT Id FROM Product2 WHERE ProductCode='D1-CTRL'].Id;
        insert new Migration_Job__c(Migration_Batch__c=preview.Id, CPQ_Product__c=product, Source_Type__c='Product',
            Status__c='Succeeded', Idempotency_Key__c=ProductMigrationController.jobKey(preview.Id, product));
        ContentVersion file = new ContentVersion(Title='D1 Product Preview', PathOnClient='preview.json',
            FirstPublishLocationId=preview.Id, VersionData=Blob.valueOf(
                '{"summary":{"blockers":0},"records":[{"object":"Product2","action":"create"}]}'));
        insert file;
        Assert.isTrue(ProductMigrationController.getBatch(preview.Id).canExecute);
        ProductMigrationController.ArtifactPage page = ProductMigrationController.getArtifactPage(preview.Id, file.Id, 'records', 0);
        Assert.areEqual(1, page.total);
        Assert.isTrue(page.rows.contains('Product2'));
        Assert.areEqual('[]', ProductMigrationController.getArtifactPage(preview.Id, file.Id, 'issues', 1).rows);
        Test.setMock(HttpCalloutMock.class, new DispatchMock(403, 'EXECUTE'));
        Test.startTest();
        Id execution = ProductMigrationController.startExecution(preview.Id);
        Assert.areEqual(execution, ProductMigrationController.startExecution(preview.Id));
        Test.stopTest();
        ProductMigrationController.BatchView view = ProductMigrationController.getBatch(execution);
        Assert.areEqual('Dispatch Failed', view.batch.Status__c);
        Assert.isTrue(view.canRetry);
        Assert.isFalse(view.canRollback);
    }

    @IsTest
    static void rollbackRequiresConfirmationAndDispatchesScopedPath() {
        Migration_Batch__c execution = batch('Product Migration', 'Completed');
        try {
            ProductMigrationController.rollbackExecution(execution.Id, false);
            Assert.fail('Rollback accepted without confirmation');
        } catch (AuraHandledException expected) {}
        Test.setMock(HttpCalloutMock.class, new DispatchMock(202, 'ROLLBACK'));
        Test.startTest();
        ProductMigrationController.rollbackExecution(execution.Id, true);
        Test.stopTest();
        Assert.isFalse(ProductMigrationController.getBatch(execution.Id).canRollback, 'The queued operation must suppress duplicates');
    }

    @IsTest
    static void retryKeepsRecoveryStateOnUnconfirmedDispatch() {
        Migration_Batch__c execution = batch('Product Migration', 'In Progress');
        update new Migration_Batch__c(Id=execution.Id, Dispatch_Response__c='RECOVERY_REQUIRED: test');
        Test.setMock(HttpCalloutMock.class, new DispatchMock(502, 'RETRY'));
        Test.startTest();
        ProductMigrationController.retryExecution(execution.Id);
        Test.stopTest();
        ProductMigrationController.BatchView view = ProductMigrationController.getBatch(execution.Id);
        Assert.areEqual('In Progress', view.batch.Status__c);
        Assert.isTrue(view.batch.Dispatch_Response__c.startsWith('PRODUCT_DISPATCH_UNCONFIRMED:'));
        Assert.isTrue(view.canRetry);
    }

    @IsTest
    static void resumeIsAvailableAfterWorkerInterruptionOrAnExpiredDispatch() {
        Migration_Batch__c interrupted = batch('Product Migration', 'In Progress');
        Assert.isTrue(ProductMigrationController.getBatch(interrupted.Id).canRetry);
        Migration_Batch__c expired = batch('Product Migration', 'Submitted');
        Long earlier = System.now().getTime() - 121000;
        update new Migration_Batch__c(Id=expired.Id, Dispatch_Response__c='PRODUCT_QUEUED:EXECUTE:' + earlier);
        Assert.isTrue(ProductMigrationController.getBatch(expired.Id).canRetry);
    }

    @IsTest
    static void productJobsStayOutOfQuoteAndContractBatches() {
        Product2 product = new Product2(Name = 'D1 test product', IsActive = true);
        insert product;
        List<Migration_Batch__c> batches = new List<Migration_Batch__c>{
            new Migration_Batch__c(Type__c = ProductMigrationController.PREVIEW_TYPE, Status__c = 'Draft'),
            new Migration_Batch__c(Type__c = ProductMigrationController.MIGRATION_TYPE, Status__c = 'Draft'),
            new Migration_Batch__c(Type__c = 'Migration', Status__c = 'Draft'),
            new Migration_Batch__c(Type__c = ContractMigrationController.BATCH_TYPE, Status__c = 'Draft')
        };
        insert batches;
        List<Migration_Job__c> jobs = new List<Migration_Job__c>();
        for (Migration_Batch__c batch : batches) {
            jobs.add(new Migration_Job__c(Migration_Batch__c = batch.Id, CPQ_Product__c = product.Id,
                Source_Type__c = 'Product', Outcome__c = 'Failed', Status__c = 'Failed',
                Idempotency_Key__c = ProductMigrationController.jobKey(batch.Id, product.Id)));
        }
        insert jobs;

        for (Integer i = 0; i < 2; i++) {
            Id batchId = batches[i].Id;
            try {
                MigrationConsoleController.getBatchStatus(batchId);
                Assert.fail('Quote status accepted a product batch');
            } catch (AuraHandledException expected) {}
            try {
                ContractMigrationController.getContractBatchStatus(batchId);
                Assert.fail('Contract status accepted a product batch');
            } catch (AuraHandledException expected) {}
            try {
                MigrationConsoleController.retryFailed(batchId);
                Assert.fail('Quote retry accepted a product batch');
            } catch (AuraHandledException expected) {}
            try {
                ContractMigrationController.retryContractFailed(batchId);
                Assert.fail('Contract retry accepted a product batch');
            } catch (AuraHandledException expected) {}
        }
        Assert.areEqual(0, MigrationConsoleController.getBatchStatus(batches[2].Id).jobs.size());
        Assert.areEqual(0, ContractMigrationController.getContractBatchStatus(batches[3].Id).jobs.size());
    }
}
