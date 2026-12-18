// Phase 44b spike: upsert one Automation_Scope_Object__mdt record with an Apex metadata deploy.
// Placeholders, replaced by spike_scope_deploy.ps1: __ACTIVE__ (true/false), __FIELD__ (the Active field's API name).
Metadata.CustomMetadata rec = new Metadata.CustomMetadata();
rec.fullName = 'Automation_Scope_Object.AssetContractRelationship';
rec.label = 'AssetContractRelationship';
rec.protected_x = false;
Map<String, Object> values = new Map<String, Object>{
    'Object_API_Name__c' => 'AssetContractRelationship',
    '__FIELD__' => __ACTIVE__,
    'Reason__c' => 'Created by RCA assetization'
};
for (String f : values.keySet()) {
    Metadata.CustomMetadataValue v = new Metadata.CustomMetadataValue();
    v.field = f;
    v.value = values.get(f);
    rec.values.add(v);
}
Metadata.DeployContainer c = new Metadata.DeployContainer();
c.addMetadata(rec);
Id jobId = Metadata.Operations.enqueueDeployment(c, null);
System.debug(LoggingLevel.ERROR, 'SPIKE_JOB_ID=' + jobId);
