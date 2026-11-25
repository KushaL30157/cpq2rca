@IsTest
public class MigrationDispatchQueueableTest {

    /** Shared callout mock: returns a status and body, or throws when status is null. */
    public class MockService implements HttpCalloutMock {
        Integer status; String body;
        public MockService(Integer status, String body) { this.status = status; this.body = body; }
        public HttpResponse respond(HttpRequest req) {
            if (status == null) { throw new CalloutException('Unable to reach host'); }
            HttpResponse res = new HttpResponse();
            res.setStatusCode(status);
            res.setBody(body);
            return res;
        }
    }

    @TestSetup
    static void setup() {
        Migration_Batch__c b = new Migration_Batch__c(Status__c = 'Draft', Requested_By__c = UserInfo.getUserId());
        insert b;
        insert new List<Migration_Job__c>{
            new Migration_Job__c(Migration_Batch__c = b.Id, Idempotency_Key__c = 'a0zKEY000000000001', Status__c = 'Queued', Attempt__c = 1),
            new Migration_Job__c(Migration_Batch__c = b.Id, Idempotency_Key__c = 'a0zKEY000000000002', Status__c = 'Queued', Attempt__c = 2)
        };
    }

    static Id batchId() { return [SELECT Id FROM Migration_Batch__c LIMIT 1].Id; }

    @IsTest
    static void accepted202MarksBatchSubmitted() {
        Test.setMock(HttpCalloutMock.class, new MockService(202, '{"requestId":"req-123","accepted":2}'));
        Test.startTest();
        System.enqueueJob(new MigrationDispatchQueueable(batchId()));
        Test.stopTest();

        Migration_Batch__c b = [SELECT Status__c, Service_Request_Id__c, Submitted_At__c FROM Migration_Batch__c];
        Assert.areEqual('Submitted', b.Status__c);
        Assert.areEqual('req-123', b.Service_Request_Id__c);
        Assert.isNotNull(b.Submitted_At__c);
        Assert.areEqual(2, [SELECT COUNT() FROM Migration_Job__c WHERE Status__c = 'Queued'], 'jobs stay Queued for the worker');
    }

    @IsTest
    static void serverErrorMarksDispatchFailed() {
        Test.setMock(HttpCalloutMock.class, new MockService(500, 'boom'));
        Test.startTest();
        System.enqueueJob(new MigrationDispatchQueueable(batchId()));
        Test.stopTest();

        Migration_Batch__c b = [SELECT Status__c, Dispatch_Response__c FROM Migration_Batch__c];
        Assert.areEqual('Dispatch Failed', b.Status__c);
        Assert.isTrue(b.Dispatch_Response__c.startsWith('500'), b.Dispatch_Response__c);
        Assert.areEqual(2, [SELECT COUNT() FROM Migration_Job__c WHERE Status__c = 'Failed' AND Error_Code__c = 'DISPATCH_FAILED']);
    }

    @IsTest
    static void conflict409IsAlsoAFailure() {
        Test.setMock(HttpCalloutMock.class, new MockService(409, '{"requestId":"old"}'));
        Test.startTest();
        System.enqueueJob(new MigrationDispatchQueueable(batchId()));
        Test.stopTest();
        Assert.areEqual('Dispatch Failed', [SELECT Status__c FROM Migration_Batch__c].Status__c, 'D-41: only 202 is success');
    }

    @IsTest
    static void calloutExceptionMarksDispatchFailed() {
        Test.setMock(HttpCalloutMock.class, new MockService(null, null));
        Test.startTest();
        System.enqueueJob(new MigrationDispatchQueueable(batchId()));
        Test.stopTest();

        Migration_Batch__c b = [SELECT Status__c, Dispatch_Response__c FROM Migration_Batch__c];
        Assert.areEqual('Dispatch Failed', b.Status__c);
        Assert.isTrue(b.Dispatch_Response__c.contains('Unable to reach host'), b.Dispatch_Response__c);
        Assert.areEqual(2, [SELECT COUNT() FROM Migration_Job__c WHERE Error_Code__c = 'DISPATCH_FAILED']);
    }

    @IsTest
    static void payloadMatchesContract() {
        Migration_Batch__c b = [SELECT Id, Requested_By__c FROM Migration_Batch__c];
        List<Migration_Job__c> jobs = [SELECT Id, Idempotency_Key__c, Attempt__c FROM Migration_Job__c ORDER BY Idempotency_Key__c];
        Map<String, Object> p = (Map<String, Object>) JSON.deserializeUntyped(MigrationDispatchQueueable.buildPayload(b, jobs));

        Assert.areEqual(b.Id, (String) p.get('batchId'));
        Assert.areEqual(UserInfo.getOrganizationId(), (String) p.get('orgId'));
        Assert.areEqual(UserInfo.getUserId(), (String) p.get('requestedBy'));
        List<Object> js = (List<Object>) p.get('jobs');
        Assert.areEqual(2, js.size());
        Map<String, Object> j2 = (Map<String, Object>) js[1];
        Assert.areEqual('a0zKEY000000000002', j2.get('cpqQuoteId'));
        Assert.areEqual(2, j2.get('attempt'));
        Assert.areEqual(jobs[1].Id, (String) j2.get('jobId'));
    }
}
