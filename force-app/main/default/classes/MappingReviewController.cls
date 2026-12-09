/**
 * Phase 36: the Review Mapping screen of the Migration Console.
 * D-151: reads the CPQ -> RCA field mapping from the migration service (built-in rows come from its code).
 * D-152/D-153/D-155: custom mappings are added, validated, deactivated and deleted through the service, which
 * validates them against the integration user's describes and writes Migration_Field_Mapping__c; console users only
 * read that object. The org and the requesting user are always taken from UserInfo here, never from the browser.
 * Synchronous callouts: none of these methods does DML before its callout.
 */
public with sharing class MappingReviewController {

    public static final String BASE = 'callout:Migration_Service/v1/mappings';
    private static final Integer TIMEOUT_MS = 30000;
    @TestVisible
    private static final String UNREACHABLE = 'The migration service is not reachable. Start the service and tunnel, then retry.';
    private static final Set<String> PAIRS = new Set<String>{ 'quote', 'quote_line', 'contract', 'order', 'order_item' };

    /** What the LWC may send for a new mapping. Org and requester are not part of it. */
    public class MappingInput {
        @AuraEnabled public String pair { get; set; }
        @AuraEnabled public String mappingType { get; set; }
        @AuraEnabled public String sourceField { get; set; }
        @AuraEnabled public String targetField { get; set; }
        @AuraEnabled public String constantValue { get; set; }
        @AuraEnabled public String description { get; set; }
    }

    /** Partitions (per migration endpoint) -> objects -> rows, built-in and custom. */
    @AuraEnabled
    public static String getMappings(Boolean includeInactive) {
        return send('GET', BASE + (includeInactive == true ? '?includeInactive=true' : ''), null, new Set<Integer>{ 200 });
    }

    /** The source and target fields the user may pick for one object pair. */
    @AuraEnabled
    public static String getCandidates(String pair) {
        if (!PAIRS.contains(pair)) { throw error('Unknown object pair: ' + pair); }
        return send('GET', BASE + '/candidates?pair=' + EncodingUtil.urlEncode(pair, 'UTF-8'), null, new Set<Integer>{ 200 });
    }

    /** Dry run: {ok, issues[], resolved}. */
    @AuraEnabled
    public static String validateMapping(String mappingJson) {
        return send('POST', BASE + '/custom/validate', body(parse(mappingJson)), new Set<Integer>{ 200 });
    }

    /** 201 {ok, mapping}; 422 / 409 {ok: false, issues[]} are returned as is for the editor to show. */
    @AuraEnabled
    public static String createMapping(String mappingJson) {
        return send('POST', BASE + '/custom', body(parse(mappingJson)), new Set<Integer>{ 201, 409, 422 });
    }

    @AuraEnabled
    public static String deactivateMapping(String mappingId) {
        checkId(mappingId);
        return send('POST', BASE + '/custom/' + mappingId + '/deactivate', JSON.serialize(identity()), new Set<Integer>{ 200 });
    }

    @AuraEnabled
    public static String deleteMapping(String mappingId) {
        checkId(mappingId);
        String query = '?orgId=' + UserInfo.getOrganizationId() + '&requestedBy=' + UserInfo.getUserId();
        return send('DELETE', BASE + '/custom/' + mappingId + query, null, new Set<Integer>{ 200 });
    }

    /** Re-reads Migration_Field_Mapping__c into the service's in-memory copy. */
    @AuraEnabled
    public static String reloadMappings() {
        return send('POST', BASE + '/reload', JSON.serialize(new Map<String, Object>{ 'orgId' => UserInfo.getOrganizationId() }),
                    new Set<Integer>{ 200 });
    }

    // ------------------------------------------------------------------ helpers

    private static MappingInput parse(String mappingJson) {
        try {
            MappingInput input = (MappingInput) JSON.deserialize(mappingJson, MappingInput.class);
            if (input == null) { throw error('No mapping given.'); }
            return input;
        } catch (JSONException e) {
            throw error('The mapping is not valid JSON.');
        }
    }

    private static Map<String, Object> identity() {
        return new Map<String, Object>{ 'orgId' => UserInfo.getOrganizationId(), 'requestedBy' => UserInfo.getUserId() };
    }

    @TestVisible
    private static String body(MappingInput input) {
        Map<String, Object> m = identity();
        m.put('pair', input.pair);
        m.put('mappingType', input.mappingType);
        m.put('sourceField', input.sourceField);
        m.put('targetField', input.targetField);
        m.put('constantValue', input.constantValue);
        m.put('description', input.description);
        return JSON.serialize(m);
    }

    private static void checkId(String mappingId) {
        Boolean ok = mappingId != null && Pattern.matches('[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?', mappingId)
            && mappingId.startsWith(Migration_Field_Mapping__c.SObjectType.getDescribe().getKeyPrefix());
        if (!ok) { throw error('Not a custom mapping Id: ' + mappingId); }
    }

    private static String send(String method, String endpoint, String payload, Set<Integer> accepted) {
        HttpRequest req = new HttpRequest();
        req.setEndpoint(endpoint);
        req.setMethod(method);
        req.setHeader('Accept', 'application/json');
        if (payload != null) {
            req.setHeader('Content-Type', 'application/json');
            req.setBody(payload);
        }
        req.setTimeout(TIMEOUT_MS);
        HttpResponse res;
        try {
            res = new Http().send(req);
        } catch (CalloutException e) {
            throw error(UNREACHABLE);
        }
        Integer code = res.getStatusCode();
        if (accepted.contains(code)) { return res.getBody(); }
        if (code == 401) {
            throw error('The migration service refused the request (HTTP 401). Check the Migration_Service credential.');
        }
        throw error('The migration service returned HTTP ' + code + ': ' + detail(res.getBody()));
    }

    /** FastAPI errors are {"detail": "..."}; show the message, not the JSON. */
    private static String detail(String responseBody) {
        String text = String.valueOf(responseBody);
        try {
            Object parsed = JSON.deserializeUntyped(text);
            if (parsed instanceof Map<String, Object> && ((Map<String, Object>) parsed).get('detail') instanceof String) {
                return (String) ((Map<String, Object>) parsed).get('detail');
            }
        } catch (Exception e) {
            // not JSON: fall through
        }
        return text.left(500);
    }

    private static AuraHandledException error(String message) {
        AuraHandledException e = new AuraHandledException(message);
        e.setMessage(message);   // so callers and tests can read getMessage()
        return e;
    }
}
