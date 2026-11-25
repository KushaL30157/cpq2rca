// Phases 5/6 manual check: start a real migration for MIGTEST Q1. The Queueable then calls the real Named Credential.
// Until the Python service exists (Phase 8/12), the expected result is batch "Dispatch Failed", job "Failed / DISPATCH_FAILED".
//   sf apex run --file scripts/apex/phase6_manual_dispatch.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
Id q1 = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c = 'MIGTEST Q1' LIMIT 1].Id;
Id batchId = MigrationConsoleController.startMigration(new List<Id>{ q1 });
System.debug(LoggingLevel.ERROR, 'MANUAL started batch ' + batchId + ' for Q1 ' + q1);
