/**
 * Sends one Reprice batch (Type__c = Reprice, Phase 17) to the Python service: POST /v1/reprices.
 * The service reprices the batch's jobs and writes the batch/job reprice fields itself.
 * Only HTTP 202 counts as success; anything else, or an exception, fails the reprice of the batch and its jobs.
 * A reprice never changes the migration status (Status__c) of the batch or its jobs.
 */
public with sharing class MigrationRepriceQueueable implements Queueable, Database.AllowsCallouts {

    public static final String ENDPOINT = 'callout:Migration_Service/v1/reprices';
    private static final Integer TIMEOUT_MS = 20000;
    private static final Integer MAX_TEXT = 32000;

    private final Id batchId;

    public MigrationRepriceQueueable(Id batchId) {
        this.batchId = batchId;
    }

    public void execute(QueueableContext ctx) {
        HttpRequest req = new HttpRequest();
        req.setEndpoint(ENDPOINT);
        req.setMethod('POST');
        req.setHeader('Content-Type', 'application/json');
        req.setTimeout(TIMEOUT_MS);
        // Decision (Phase 17): every selected quote is repriced, priced or not -> onlyUnpriced = false
        req.setBody(JSON.serialize(new Map<String, Object>{ 'batchId' => batchId, 'onlyUnpriced' => false }));

        String responseText;
        try {
            HttpResponse res = new Http().send(req);
            responseText = res.getStatusCode() + ' ' + res.getBody();
            if (res.getStatusCode() == 202) {
                update new Migration_Batch__c(Id = batchId, Submitted_At__c = System.now(),
                    Service_Request_Id__c = readRequestId(res.getBody()), Dispatch_Response__c = responseText.left(MAX_TEXT));
                return;
            }
        } catch (Exception e) {
            responseText = e.getTypeName() + ': ' + e.getMessage();
        }
        markFailed(responseText);
    }

    private static String readRequestId(String body) {
        try {
            Object v = ((Map<String, Object>) JSON.deserializeUntyped(body)).get('requestId');
            return v == null ? null : String.valueOf(v).left(64);
        } catch (Exception e) {
            return null;
        }
    }

    private void markFailed(String responseText) {
        String text = String.isBlank(responseText) ? 'No response' : responseText.left(MAX_TEXT - 20);
        update new Migration_Batch__c(Id = batchId, Reprice_Status__c = 'Completed With Errors',
            Reprice_Completed_At__c = System.now(), Dispatch_Response__c = text);
        List<Migration_Job__c> jobs = [SELECT Id FROM Migration_Job__c WHERE Migration_Batch__c = :batchId];
        for (Migration_Job__c j : jobs) {
            j.Reprice_Status__c = 'Failed';
            j.Reprice_Error__c = 'DISPATCH_FAILED: ' + text;
            j.Repriced_At__c = System.now();
        }
        update jobs;
    }
}
