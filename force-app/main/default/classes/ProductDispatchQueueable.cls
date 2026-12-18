/** Dispatches a product action through the existing OAuth Named Credential. */
public with sharing class ProductDispatchQueueable implements Queueable, Database.AllowsCallouts {
    public static final String ENDPOINT = 'callout:Migration_Service/v1/product-migrations';
    private final Id batchId;
    private final String mode;
    private final String marker;

    public ProductDispatchQueueable(Id batchId, String mode, String marker) {
        this.batchId = batchId;
        this.mode = mode;
        this.marker = marker;
    }

    public void execute(QueueableContext context) {
        Migration_Batch__c batch = [SELECT Id, Type__c, Dispatch_Response__c FROM Migration_Batch__c WHERE Id = :batchId];
        if (!ProductMigrationController.isProductBatch(batch.Type__c) || batch.Dispatch_Response__c != marker
            || (mode == 'PREVIEW') != (batch.Type__c == ProductMigrationController.PREVIEW_TYPE)) {
            return;
        }
        Map<String, Object> payload = new Map<String, Object>{'orgId' => UserInfo.getOrganizationId()};
        HttpRequest request = new HttpRequest();
        if (mode == 'ROLLBACK') {
            request.setEndpoint(ENDPOINT + '/' + batchId + '/rollback');
            payload.put('confirm', true);
        } else {
            request.setEndpoint(ENDPOINT);
            payload.put('batchId', batchId);
            payload.put('mode', mode);
        }
        request.setMethod('POST');
        request.setHeader('Content-Type', 'application/json');
        request.setTimeout(20000);
        request.setBody(JSON.serialize(payload));
        String detail;
        Boolean definiteRejection = false;
        try {
            HttpResponse response = new Http().send(request);
            Integer code = response.getStatusCode();
            if (code == 202) {
                return; // The service owns subsequent batch state, even if it finished during the callout.
            }
            detail = String.valueOf(code) + ' ' + response.getBody();
            definiteRejection = code >= 400 && code < 500 && code != 408
                && (code != 409 || detail.contains('PRODUCT_BATCH_BUSY'));
        } catch (CalloutException e) {
            detail = e.getMessage();
        }
        batch = [SELECT Id, Status__c, Dispatch_Response__c FROM Migration_Batch__c WHERE Id = :batchId FOR UPDATE];
        if (batch.Dispatch_Response__c != marker) {
            return; // A fast worker already took ownership.
        }
        String prefix = definiteRejection ? 'PRODUCT_DISPATCH_FAILED: ' : 'PRODUCT_DISPATCH_UNCONFIRMED: ';
        if (definiteRejection && (mode == 'PREVIEW' || mode == 'EXECUTE')) {
            batch.Status__c = 'Dispatch Failed';
        }
        batch.Dispatch_Response__c = (prefix + detail).left(32000);
        update batch;
    }
}
