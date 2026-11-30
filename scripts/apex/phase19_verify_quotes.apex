// Run after CPQ calculation. Set quote-only fixture flags using the Phase 4 pattern.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
String tag = 'MIGTEST Phase 19';
String pattern = tag + ' %';
List<SBQQ__Quote__c> quotes = [
    SELECT Id, SBQQ__BillingName__c, SBQQ__Ordered__c, SBQQ__Type__c, SBQQ__Uncalculated__c, SBQQ__NetAmount__c,
        (SELECT Id, SBQQ__Group__c, SBQQ__Quantity__c, SBQQ__NetTotal__c, SBQQ__SegmentKey__c,
            SBQQ__SegmentIndex__c, SBQQ__RequiredBy__c, SBQQ__Product__r.ProductCode, SBQQ__Discount__c
            FROM SBQQ__LineItems__r)
    FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = :tag AND SBQQ__BillingName__c LIKE :pattern
];
for (Integer i = quotes.size() - 1; i >= 0; i--) {
    if (quotes[i].SBQQ__BillingName__c.substring(tag.length() + 1).contains(' ')) { quotes.remove(i); }
}
System.assert(quotes.size() >= 12, 'Run the dedicated Phase 19 seed first');
Map<String, String> types = new Map<String, String>{ 'AMENDMENT' => 'Amendment', 'RENEWAL' => 'Renewal', 'REQUOTE' => 'Re-Quote' };
Boolean discountAttribute = [SELECT COUNT() FROM SBQQ__ConfigurationAttribute__c
    WHERE SBQQ__Product__r.ProductCode = 'MIG19-CONTROLLER' AND SBQQ__TargetField__c = 'Discount (%)'] > 0;
List<SBQQ__Quote__c> updates = new List<SBQQ__Quote__c>();
for (SBQQ__Quote__c q : quotes) {
    String fixture = q.SBQQ__BillingName__c.substring(tag.length() + 1);
    System.assertEquals(false, q.SBQQ__Uncalculated__c, 'Wait for the CPQ calculator on ' + fixture);
    System.assert(q.SBQQ__NetAmount__c != null && !q.SBQQ__LineItems__r.isEmpty(), 'Missing CPQ amounts or lines on ' + fixture);
    Integer n = fixture == 'BASE' ? 2 : fixture == 'MDQ' ? 3 : fixture == 'MULTI' ? 4 : fixture == 'BUNDLE' ? 3 : 1;
    System.assertEquals(n, q.SBQQ__LineItems__r.size(), 'Unexpected line count on ' + fixture);
    Integer links = 0;
    for (SBQQ__QuoteLine__c line : q.SBQQ__LineItems__r) {
        System.assert(line.SBQQ__NetTotal__c != null, 'Missing CPQ calculated line total on ' + fixture);
        if (fixture == 'GROUP' || fixture == 'MULTI') { System.assert(line.SBQQ__Group__c != null, 'Missing group'); }
        if (fixture == 'MULTI') { System.assert(line.SBQQ__SegmentKey__c != null, 'Missing segment key'); }
        if (line.SBQQ__RequiredBy__c != null) { links++; }
        if (fixture == 'BUNDLE' && line.SBQQ__Product__r.ProductCode == 'MIG19-CONTROLLER' && discountAttribute) {
            System.assert(line.SBQQ__Discount__c == 10, 'Saved Discount (%) configuration value differs');
        }
    }
    if (fixture == 'BUNDLE') { System.assertEquals(2, links, 'Expected two nested bundle relationships'); }
    Boolean ordered = fixture.endsWith('-ORDERED');
    String stem = fixture.replace('-ORDERED', '');
    String quoteType = types.containsKey(stem) ? types.get(stem) : 'Quote';
    if (q.SBQQ__Ordered__c != ordered || q.SBQQ__Type__c != quoteType) {
        updates.add(new SBQQ__Quote__c(Id = q.Id, SBQQ__Ordered__c = ordered, SBQQ__Type__c = quoteType));
    }
    System.debug(LoggingLevel.ERROR, fixture + ' | ' + quoteType + ' | ordered=' + ordered
        + ' | lines=' + n + ' | source subtotal=' + q.SBQQ__NetAmount__c);
}
SBQQ.TriggerControl.disable();
try { update updates; } finally { SBQQ.TriggerControl.enable(); }
