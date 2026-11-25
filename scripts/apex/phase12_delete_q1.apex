// Phase 12, E3: delete the migrated RCA quote of MIGTEST Q1 through the controller (job -> Failed / DELETED_BY_USER).
//   sf apex run --file scripts/apex/phase12_delete_q1.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
Id q1 = [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__BillingName__c = 'MIGTEST Q1' LIMIT 1].Id;
Quote rca = [SELECT Id FROM Quote WHERE Legacy_Quote__c = :String.valueOf(q1) LIMIT 1];
MigrationConsoleController.deleteMigratedQuote(rca.Id);
System.debug(LoggingLevel.ERROR, 'E3 deleted RCA quote ' + rca.Id + ' of Q1 ' + q1);
