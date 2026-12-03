// Phase 31: catalog prep for MDQ / ramp contracts (idempotent). The RCA targets of the CPQ MDQ / ramped-bundle products
// must be able to ramp: Product2.CanRamp = true and a Yearly ProductRampSegment per selling model (as phase19_console_catalog).
//   sf apex run --file scripts/apex/phase31_catalog.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Id term = [SELECT Id FROM ProductSellingModel WHERE Name = 'Term Annual' LIMIT 1].Id;
List<String> codes = new List<String>{ 'MIG20-RCA-MDQ', 'MIG20-RCA-PARENT', 'MIG20-RCA-SIBLING' };
List<String> done = new List<String>();
for (Product2 p : [SELECT Id, ProductCode, CanRamp, Type FROM Product2 WHERE ProductCode IN :codes]) {
    // RCA: 'You can associate only simple products with ramp segments' - a bundle parent ramps as a group (Phase 20)
    if (p.Type != 'Bundle' && [SELECT COUNT() FROM ProductRampSegment WHERE ProductId = :p.Id AND ProductSellingModelId = :term AND SegmentType = 'Yearly'] == 0) {
        insert new ProductRampSegment(ProductId = p.Id, ProductSellingModelId = term, SegmentType = 'Yearly');
    }
    done.add(p.ProductCode + ' CanRamp=' + [SELECT CanRamp FROM Product2 WHERE Id = :p.Id].CanRamp);
}
System.assertEquals(3, done.size(), 'Missing Phase 20 RCA products');
// CPQ MDQ product: Year dimension (Phase 20 seed already created it; assert)
System.assert([SELECT COUNT() FROM SBQQ__Dimension__c WHERE SBQQ__Product__r.ProductCode = 'MIG20-CPQ-MDQ' AND SBQQ__Type__c = 'Year'] > 0,
    'MIG20-CPQ-MDQ has no Year dimension; run phase20_seed_ramped_bundle.apex');
System.debug(LoggingLevel.ERROR, 'P31 CATALOG ' + String.join(done, ', '));
