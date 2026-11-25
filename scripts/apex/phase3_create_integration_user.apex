// Phase 3: create the migration integration user (DECISIONS D-11, D-23, D-25). Idempotent.
//   sf apex run --file scripts/apex/phase3_create_integration_user.apex --target-org cpq2rca
// No welcome email is sent: Apex DML does not trigger user emails by default.
final String ORG_ID   = '00DdN000012SXAg';
final String USERNAME = 'migration.integration@cpq2rca.tattvavid.dev';
final String EMAIL    = 'dipti.kalaria@tattvavid.com';
System.assert(UserInfo.getOrganizationId().startsWith(ORG_ID), 'Wrong org! Expected cpq2rca ' + ORG_ID);

List<User> existing = [SELECT Id, IsActive FROM User WHERE Username = :USERNAME LIMIT 1];
User u;
if (existing.isEmpty()) {
    Id profileId = [SELECT Id FROM Profile WHERE Name = 'Minimum Access - Salesforce' LIMIT 1].Id;
    u = new User(
        Username = USERNAME, Email = EMAIL,
        FirstName = 'Migration', LastName = 'Integration', Alias = 'migint',
        CommunityNickname = 'migration.integration.cpq2rca',
        ProfileId = profileId,
        TimeZoneSidKey = 'Asia/Kolkata', LocaleSidKey = 'en_IN',
        EmailEncodingKey = 'UTF-8', LanguageLocaleKey = 'en_US',
        DefaultCurrencyIsoCode = 'USD', CurrencyIsoCode = 'USD');
    insert u;
    System.debug(LoggingLevel.ERROR, 'CREATED user ' + u.Id);
} else {
    u = existing[0];
    if (!u.IsActive) { u.IsActive = true; update u; }
    System.debug(LoggingLevel.ERROR, 'EXISTS user ' + u.Id);
}

// Permission set licenses (D-25, D-31). The CPQ license is required because Migration_Integration grants SBQQ objects.
Set<String> pslNames = new Set<String>{ 'ProductCatalogManagementViewerPsl', 'RevenueLifecycleManagementUserPsl', 'SalesforceCPQ_CPQStandardPerm' };
Set<Id> havePsl = new Set<Id>();
for (PermissionSetLicenseAssign a : [SELECT PermissionSetLicenseId FROM PermissionSetLicenseAssign WHERE AssigneeId = :u.Id]) { havePsl.add(a.PermissionSetLicenseId); }
List<PermissionSetLicenseAssign> newPsl = new List<PermissionSetLicenseAssign>();
for (PermissionSetLicense l : [SELECT Id, DeveloperName FROM PermissionSetLicense WHERE DeveloperName IN :pslNames]) {
    if (!havePsl.contains(l.Id)) { newPsl.add(new PermissionSetLicenseAssign(AssigneeId = u.Id, PermissionSetLicenseId = l.Id)); }
}
insert newPsl;
System.debug(LoggingLevel.ERROR, 'PSL assigned now: ' + newPsl.size() + ' (target ' + pslNames + ')');

// Permission sets. RevLifecycleManagementQuotePricesTaxes is the standard RCA quoting set (CoreCPQUser and the QLI subscription fields).
// Without it, Quote inserts fail with an internal error and the QLI StartDate/EndDate/BillingFrequency fields stay hidden (D-32).
Set<String> psNames = new Set<String>{ 'Migration_Integration', 'ProductCatalogManagementViewer', 'RevLifecycleManagementQuotePricesTaxes' };
Set<Id> havePs = new Set<Id>();
for (PermissionSetAssignment a : [SELECT PermissionSetId FROM PermissionSetAssignment WHERE AssigneeId = :u.Id]) { havePs.add(a.PermissionSetId); }
List<PermissionSetAssignment> newPs = new List<PermissionSetAssignment>();
for (PermissionSet ps : [SELECT Id, Name FROM PermissionSet WHERE Name IN :psNames]) {
    if (!havePs.contains(ps.Id)) { newPs.add(new PermissionSetAssignment(AssigneeId = u.Id, PermissionSetId = ps.Id)); }
}
insert newPs;
System.debug(LoggingLevel.ERROR, 'Permission sets assigned now: ' + newPs.size() + ' (target ' + psNames + ')');
System.debug(LoggingLevel.ERROR, 'INTEGRATION USER READY: ' + u.Id);
