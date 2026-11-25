// Phase 3, T3-9: proves that callout:Migration_Service resolves (Named Credential -> External Credential -> principal access).
// The service does not exist yet (placeholder URL, no client secret), so the callout is EXPECTED to fail at the auth/network stage.
// A "named credential not found" style error would be a failure of this test.
//   sf apex run --file scripts/apex/phase3_verify_named_credential.apex --target-org cpq2rca
HttpRequest req = new HttpRequest();
req.setEndpoint('callout:Migration_Service/healthz');
req.setMethod('GET');
req.setTimeout(10000);
try {
    HttpResponse res = new Http().send(req);
    System.debug(LoggingLevel.ERROR, 'T3-9 RESULT: HTTP ' + res.getStatusCode() + ' ' + res.getStatus());
} catch (Exception e) {
    String msg = e.getMessage();
    Boolean ncMissing = msg.containsIgnoreCase('named credential') && msg.containsIgnoreCase('not');
    System.debug(LoggingLevel.ERROR, 'T3-9 RESULT: ' + e.getTypeName() + ': ' + msg);
    System.debug(LoggingLevel.ERROR, ncMissing ? 'T3-9 FAIL (named credential did not resolve)' : 'T3-9 PASS (named credential resolved; failure is at the auth/network stage, as expected)');
}
