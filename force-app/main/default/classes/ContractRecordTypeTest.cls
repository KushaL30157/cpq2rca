@IsTest
private class ContractRecordTypeTest {
    @IsTest
    static void cpqAndRcaContractsGetTheirRecordTypes() {
        Account acc = new Account(Name = 'RTTEST Account');
        insert acc;
        SBQQ.TriggerControl.disable();
        try {
            SBQQ__Quote__c q = new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Account__c = acc.Id);
            insert q;
            Contract cpq = new Contract(AccountId = acc.Id, StartDate = Date.newInstance(2026, 1, 1), ContractTerm = 12, SBQQ__Quote__c = q.Id);
            Contract rca = new Contract(AccountId = acc.Id, StartDate = Date.newInstance(2026, 1, 1), ContractTerm = 12);
            Contract migrated = new Contract(AccountId = acc.Id, StartDate = Date.newInstance(2026, 1, 1), ContractTerm = 12,
                SBQQ__Quote__c = q.Id, Legacy_CPQ_Contract__c = '800000000000009AAA');
            insert new List<Contract>{ cpq, rca, migrated };
            Map<Id, Contract> got = new Map<Id, Contract>([SELECT Id, RecordType.DeveloperName FROM Contract WHERE AccountId = :acc.Id]);
            Assert.areEqual('CPQ_Contract', got.get(cpq.Id).RecordType.DeveloperName);
            Assert.areEqual('RCA_Contract', got.get(rca.Id).RecordType.DeveloperName);
            Assert.areEqual('RCA_Contract', got.get(migrated.Id).RecordType.DeveloperName);
            rca.SBQQ__Quote__c = q.Id;
            update rca;
            Assert.areEqual('CPQ_Contract', [SELECT RecordType.DeveloperName FROM Contract WHERE Id = :rca.Id].RecordType.DeveloperName);
            // Phase 39 (D-160): the migration marks a CPQ contract migrated in place; it moves to the RCA page
            cpq.RCA_Managed__c = true;
            update cpq;
            Assert.areEqual('RCA_Contract', [SELECT RecordType.DeveloperName FROM Contract WHERE Id = :cpq.Id].RecordType.DeveloperName);
        } finally {
            SBQQ.TriggerControl.enable();
        }
    }
}
