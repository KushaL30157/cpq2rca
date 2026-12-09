@IsTest
private class MappingReviewControllerTest {

    private class CapturingMock implements HttpCalloutMock {
        Integer status; String body; HttpRequest seen;
        CapturingMock(Integer status, String body) { this.status = status; this.body = body; }
        public HttpResponse respond(HttpRequest req) {
            seen = req;
            if (status == null) { throw new CalloutException('Unable to reach host'); }
            HttpResponse res = new HttpResponse();
            res.setStatusCode(status);
            res.setBody(body);
            return res;
        }
    }

    private static String fakeMappingId() {
        return Migration_Field_Mapping__c.SObjectType.getDescribe().getKeyPrefix() + '000000000001AAA';
    }

    @IsTest
    static void getMappingsReturnsTheServiceBodyAsIs() {
        String body = '{"partitions":[{"key":"quote","label":"Quote Migration","endpoint":"/v1/migrations","objects":[]}]}';
        CapturingMock mock = new CapturingMock(200, body);
        Test.setMock(HttpCalloutMock.class, mock);
        Test.startTest();
        String result = MappingReviewController.getMappings(false);
        Test.stopTest();
        Assert.areEqual(body, result);
        Assert.areEqual('GET', mock.seen.getMethod());
        Assert.areEqual(MappingReviewController.BASE, mock.seen.getEndpoint());
    }

    @IsTest
    static void includeInactiveIsPassedOn() {
        CapturingMock mock = new CapturingMock(200, '{}');
        Test.setMock(HttpCalloutMock.class, mock);
        MappingReviewController.getMappings(true);
        Assert.areEqual(MappingReviewController.BASE + '?includeInactive=true', mock.seen.getEndpoint());
    }

    @IsTest
    static void unreachableServiceGivesAClearMessage() {
        Test.setMock(HttpCalloutMock.class, new CapturingMock(null, null));
        try {
            MappingReviewController.getMappings(false);
            Assert.fail('expected an AuraHandledException');
        } catch (AuraHandledException e) {
            Assert.areEqual(MappingReviewController.UNREACHABLE, e.getMessage());
        }
    }

    @IsTest
    static void refusedTokenNamesTheCredential() {
        Test.setMock(HttpCalloutMock.class, new CapturingMock(401, '{"detail":"invalid token"}'));
        try {
            MappingReviewController.getMappings(false);
            Assert.fail('expected an AuraHandledException');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('HTTP 401') && e.getMessage().contains('Migration_Service'), e.getMessage());
        }
    }

    @IsTest
    static void serviceErrorsShowTheDetail() {
        Test.setMock(HttpCalloutMock.class, new CapturingMock(403, '{"detail":"Custom mappings are not enabled on this service"}'));
        try {
            MappingReviewController.getCandidates('quote');
            Assert.fail('expected an AuraHandledException');
        } catch (AuraHandledException e) {
            Assert.areEqual('The migration service returned HTTP 403: Custom mappings are not enabled on this service', e.getMessage());
        }
    }

    @IsTest
    static void candidatesOnlyForTheFivePairs() {
        CapturingMock mock = new CapturingMock(200, '{"sources":[],"targets":[]}');
        Test.setMock(HttpCalloutMock.class, mock);
        MappingReviewController.getCandidates('quote_line');
        Assert.areEqual(MappingReviewController.BASE + '/candidates?pair=quote_line', mock.seen.getEndpoint());
        try {
            MappingReviewController.getCandidates('quote_line_group');
            Assert.fail('expected an AuraHandledException');
        } catch (AuraHandledException e) {
            Assert.isTrue(e.getMessage().contains('Unknown object pair'), e.getMessage());
        }
    }

    @IsTest
    static void requesterAndOrgComeFromUserInfoNotTheBrowser() {
        CapturingMock mock = new CapturingMock(201, '{"ok":true}');
        Test.setMock(HttpCalloutMock.class, mock);
        String input = '{"pair":"quote","mappingType":"Constant","targetField":"Description","constantValue":"x",'
            + '"requestedBy":"005000000000000AAA","orgId":"00D000000000000AAA"}';
        Assert.areEqual('{"ok":true}', MappingReviewController.createMapping(input));
        Map<String, Object> sent = (Map<String, Object>) JSON.deserializeUntyped(mock.seen.getBody());
        Assert.areEqual(UserInfo.getUserId(), sent.get('requestedBy'));
        Assert.areEqual(UserInfo.getOrganizationId(), sent.get('orgId'));
        Assert.areEqual('Description', sent.get('targetField'));
        Assert.areEqual(MappingReviewController.BASE + '/custom', mock.seen.getEndpoint());
        Assert.areEqual('POST', mock.seen.getMethod());
    }

    @IsTest
    static void validationIssuesAreReturnedNotThrown() {
        String issues = '{"ok":false,"issues":[{"rule":"TARGET_RESERVED","message":"no"}]}';
        Test.setMock(HttpCalloutMock.class, new CapturingMock(422, issues));
        Assert.areEqual(issues, MappingReviewController.createMapping('{"pair":"quote","mappingType":"Constant","targetField":"Status"}'));
        Test.setMock(HttpCalloutMock.class, new CapturingMock(409, issues));
        Assert.areEqual(issues, MappingReviewController.createMapping('{"pair":"quote","mappingType":"Constant","targetField":"Status"}'));
        CapturingMock mock = new CapturingMock(200, issues);
        Test.setMock(HttpCalloutMock.class, mock);
        Assert.areEqual(issues, MappingReviewController.validateMapping('{"pair":"quote","mappingType":"Constant","targetField":"Status"}'));
        Assert.areEqual(MappingReviewController.BASE + '/custom/validate', mock.seen.getEndpoint());
    }

    @IsTest
    static void badJsonIsRefused() {
        try {
            MappingReviewController.validateMapping('not json');
            Assert.fail('expected an AuraHandledException');
        } catch (AuraHandledException e) {
            Assert.areEqual('The mapping is not valid JSON.', e.getMessage());
        }
    }

    @IsTest
    static void deactivateAndDeleteUseTheirMethodAndPath() {
        String id = fakeMappingId();
        CapturingMock mock = new CapturingMock(200, '{"ok":true}');
        Test.setMock(HttpCalloutMock.class, mock);
        MappingReviewController.deactivateMapping(id);
        Assert.areEqual('POST', mock.seen.getMethod());
        Assert.areEqual(MappingReviewController.BASE + '/custom/' + id + '/deactivate', mock.seen.getEndpoint());
        Assert.areEqual(UserInfo.getUserId(), ((Map<String, Object>) JSON.deserializeUntyped(mock.seen.getBody())).get('requestedBy'));

        MappingReviewController.deleteMapping(id);
        Assert.areEqual('DELETE', mock.seen.getMethod());
        Assert.areEqual(MappingReviewController.BASE + '/custom/' + id + '?orgId=' + UserInfo.getOrganizationId()
            + '&requestedBy=' + UserInfo.getUserId(), mock.seen.getEndpoint());

        MappingReviewController.reloadMappings();
        Assert.areEqual(MappingReviewController.BASE + '/reload', mock.seen.getEndpoint());
    }

    @IsTest
    static void onlyMappingIdsAreAccepted() {
        for (String bad : new List<String>{ null, 'quote:1', '001000000000001AAA', 'a1R/../x' }) {
            try {
                MappingReviewController.deleteMapping(bad);
                Assert.fail('expected an AuraHandledException for ' + bad);
            } catch (AuraHandledException e) {
                Assert.isTrue(e.getMessage().startsWith('Not a custom mapping Id'), e.getMessage());
            }
        }
    }
}
