// Phase 4: remove ALL MIGTEST test data from cpq2rca, in dependency order (DECISIONS D-28).
// It also removes any RCA quotes and migration jobs created from the MIGTEST CPQ quotes in later phases.
// It does NOT remove the validation rule MIGTEST_Reject_Qty_13 (metadata; see Phase-04 doc, rollback).
//   sf apex run --file scripts/apex/phase4_cleanup.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Wrong org! Expected cpq2rca');

List<Account> accs = [SELECT Id FROM Account WHERE Name = 'MIGTEST Account'];
Set<String> keys = new Set<String>();
List<SBQQ__Quote__c> cpq = accs.isEmpty() ? new List<SBQQ__Quote__c>() : [SELECT Id FROM SBQQ__Quote__c WHERE SBQQ__Account__c IN :accs];
for (SBQQ__Quote__c x : cpq) { keys.add(String.valueOf(x.Id)); }

List<Quote> rca = [SELECT Id FROM Quote WHERE Legacy_Quote__c IN :keys OR Opportunity.Account.Name = 'MIGTEST Account'];
delete rca;
List<Migration_Job__c> jobs = [SELECT Id FROM Migration_Job__c WHERE Idempotency_Key__c IN :keys];
delete jobs;

SBQQ.TriggerControl.disable();
try { delete cpq; } finally { SBQQ.TriggerControl.enable(); }

List<Product2> prods = [SELECT Id FROM Product2 WHERE ProductCode IN ('P-CPQ-SUB','P-CPQ-ONE','P-CPQ-UNMAPPED','P-RCA-SUB','P-RCA-ONE')];
List<PricebookEntry> pbes = [SELECT Id FROM PricebookEntry WHERE Product2Id IN :prods];
List<ProductSellingModelOption> psmos = [SELECT Id FROM ProductSellingModelOption WHERE Product2Id IN :prods];
delete pbes;
delete psmos;
delete prods;

List<Contact> cons = [SELECT Id FROM Contact WHERE AccountId IN :accs];
List<Opportunity> opps = [SELECT Id FROM Opportunity WHERE AccountId IN :accs];
delete cons;
delete opps;
delete accs;

System.debug(LoggingLevel.ERROR, 'CLEANUP removed: rcaQuotes=' + rca.size() + ' jobs=' + jobs.size() + ' cpqQuotes=' + cpq.size()
    + ' pbe=' + pbes.size() + ' psmo=' + psmos.size() + ' products=' + prods.size()
    + ' contacts=' + cons.size() + ' opps=' + opps.size() + ' accounts=' + accs.size());
System.debug(LoggingLevel.ERROR, 'PHASE 4 CLEANUP: DONE');
