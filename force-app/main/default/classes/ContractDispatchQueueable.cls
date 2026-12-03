/**
 * Sends one Contract Migration batch to the Python service: POST callout:Migration_Service/v1/contract-migrations.
 * Same rules as MigrationDispatchQueueable (kept separate so the quote path is untouched): only HTTP 202 is success;
 * anything else, or an exception, marks the batch Dispatch Failed and its jobs Failed / DISPATCH_FAILED.
 */
public with sharing class ContractDispatchQueueable implements Queueable, Database.AllowsCallouts {

    public static final String ENDPOINT = 'callout:Migration_Service/v1/contract-migrations';
    private static final Integer TIMEOUT_MS = 20000;
    private static final Integer MAX_TEXT = 32000;

    private final Id batchId;

    public ContractDispatchQueueable(Id batchId) {
        this.batchId = batchId;
    }

    public void execute(QueueableContext ctx) {
        Migration_Batch__c batch = [SELECT Id, Requested_By__c FROM Migration_Batch__c WHERE Id = :batchId];
        List<Migration_Job__c> jobs = [SELECT Id, Idempotency_Key__c, Attempt__c FROM Migration_Job__c WHERE Migration_Batch__c = :batchId];

        HttpRequest req = new HttpRequest();
        req.setEndpoint(ENDPOINT);
        req.setMethod('POST');
        req.setHeader('Content-Type', 'application/json');
        req.setTimeout(TIMEOUT_MS);
        req.setBody(buildPayload(batch, jobs));

        String responseText;
        try {
            HttpResponse res = new Http().send(req);
            responseText = res.getStatusCode() + ' ' + res.getBody();
            if (res.getStatusCode() == 202) {
                batch.Status__c = 'Submitted';
                batch.Submitted_At__c = System.now();
                batch.Service_Request_Id__c = readRequestId(res.getBody());
                batch.Dispatch_Response__c = responseText.left(MAX_TEXT);
                update batch;
                return;
            }
        } catch (Exception e) {
            responseText = e.getTypeName() + ': ' + e.getMessage();
        }
        markFailed(batch, jobs, responseText);
    }

    @TestVisible
    private static String buildPayload(Migration_Batch__c batch, List<Migration_Job__c> jobs) {
        List<Map<String, Object>> jobList = new List<Map<String, Object>>();
        for (Migration_Job__c j : jobs) {
            jobList.add(new Map<String, Object>{
                'jobId' => j.Id,
                'cpqContractId' => j.Idempotency_Key__c,
                'attempt' => j.Attempt__c == null ? 1 : j.Attempt__c.intValue()
            });
        }
        return JSON.serialize(new Map<String, Object>{
            'batchId' => batch.Id,
            'orgId' => UserInfo.getOrganizationId(),
            'requestedBy' => batch.Requested_By__c,
            'jobs' => jobList
        });
    }

    private static String readRequestId(String body) {
        try {
            Object v = ((Map<String, Object>) JSON.deserializeUntyped(body)).get('requestId');
            return v == null ? null : String.valueOf(v).left(64);
        } catch (Exception e) {
            return null;
        }
    }

    private static void markFailed(Migration_Batch__c batch, List<Migration_Job__c> jobs, String responseText) {
        String text = String.isBlank(responseText) ? 'No response' : responseText.left(MAX_TEXT);
        batch.Status__c = 'Dispatch Failed';
        batch.Dispatch_Response__c = text;
        update batch;
        for (Migration_Job__c j : jobs) {
            j.Status__c = 'Failed';
            j.Error_Code__c = 'DISPATCH_FAILED';
            j.Error_Message__c = text;
            j.Completed_At__c = System.now();
        }
        update jobs;
    }
}
