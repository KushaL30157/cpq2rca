/**
 * Phase 29b: selects the Contract view by record type.
 * CPQ_Contract = created by Salesforce CPQ (SBQQ__Quote__c set) and not a migration target;
 * RCA_Contract = everything else (RCA contracts, and RCA contracts created by the CPQ to RCA migration).
 * Phase 39 (D-160): a CPQ contract migrated in place (RCA_Managed__c) moves to RCA_Contract: it now carries the RCA
 * orders and assets, and the RCA page has no CPQ Amend or Renew actions.
 */
public with sharing class ContractRecordType {
    public static final String CPQ = 'CPQ_Contract';
    public static final String RCA = 'RCA_Contract';

    public static void assign(List<Contract> contracts) {
        Map<String, Schema.RecordTypeInfo> types = Schema.SObjectType.Contract.getRecordTypeInfosByDeveloperName();
        Id cpqType = types.get(CPQ)?.getRecordTypeId();
        Id rcaType = types.get(RCA)?.getRecordTypeId();
        if (cpqType == null || rcaType == null) { return; }
        for (Contract c : contracts) {
            c.RecordTypeId = isCpq(c) ? cpqType : rcaType;
        }
    }

    public static Boolean isCpq(Contract c) {
        return c.SBQQ__Quote__c != null && String.isBlank(c.Legacy_CPQ_Contract__c) && c.RCA_Managed__c != true;
    }
}
