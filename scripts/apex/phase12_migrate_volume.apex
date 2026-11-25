// Phase 12, E6: migrate all "MIGTEST Volume Account" quotes in ONE batch.
//   sf apex run --file scripts/apex/phase12_migrate_volume.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');
List<Id> ids = new List<Id>(new Map<Id, SBQQ__Quote__c>([SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Volume Account']).keySet());
Id batchId = MigrationConsoleController.startMigration(ids);
System.debug(LoggingLevel.ERROR, 'VOLUME started batch ' + batchId + ' for ' + ids.size() + ' quotes');
