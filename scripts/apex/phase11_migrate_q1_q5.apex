// Phase 11 end-to-end: migrate MIGTEST Q1-Q5 in ONE batch through the real Named Credential -> tunnel -> Python service.
// Prerequisites: Start-LocalService.ps1 + Set-ServiceEndpoint.ps1 (scripts/phase8).
//   sf apex run --file scripts/apex/phase11_migrate_q1_q5.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
List<Id> ids = new List<Id>();
for (SBQQ__Quote__c q : [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Account' ORDER BY SBQQ__BillingName__c]) { ids.add(q.Id); }
System.assertEquals(5, ids.size(), 'Expected the 5 MIGTEST quotes; run the Phase 4 seed first');
Id batchId = MigrationConsoleController.startMigration(ids);
System.debug(LoggingLevel.ERROR, 'PHASE11 started batch ' + batchId + ' for ' + ids.size() + ' quotes');
