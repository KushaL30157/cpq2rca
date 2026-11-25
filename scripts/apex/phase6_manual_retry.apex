// Phases 5/6 manual check: retry the latest Dispatch Failed batch (same job record, Attempt + 1).
//   sf apex run --file scripts/apex/phase6_manual_retry.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
Id failedBatch = [SELECT Id FROM Migration_Batch__c WHERE Status__c = 'Dispatch Failed' ORDER BY CreatedDate DESC LIMIT 1].Id;
Id newBatch = MigrationConsoleController.retryFailed(failedBatch);
System.debug(LoggingLevel.ERROR, 'MANUAL retried ' + failedBatch + ' as new batch ' + newBatch);
