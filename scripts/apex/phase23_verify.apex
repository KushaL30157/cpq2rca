// Phase 23: verify the CPQ contract fixtures (read-only). Prints one PASS / FAIL line per check and a final
// "P23 VERIFY pass=<n> fail=<n>". Run after scripts/phase23/seed_contracts.py has finished.
//   sf apex run --file scripts/apex/phase23_verify.apex --target-org cpq2rca
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String P = 'MIGTEST P23 ';
Date jan = Date.newInstance(2026, 1, 1);
Date dec = Date.newInstance(2026, 12, 31);
Integer pass = 0;
Integer fail = 0;
List<String> lines = new List<String>();

// Contracts, orders, subscriptions and assets per fixture label (quote billing name without the prefix).
Map<String, List<Contract>> contracts = new Map<String, List<Contract>>();
for (Contract c : [SELECT Id, StartDate, EndDate, SBQQ__Quote__r.SBQQ__BillingName__c FROM Contract
        WHERE SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%' ORDER BY ContractNumber]) {
    String k = c.SBQQ__Quote__r.SBQQ__BillingName__c.removeStart(P);
    if (!contracts.containsKey(k)) { contracts.put(k, new List<Contract>()); }
    contracts.get(k).add(c);
}
Map<String, List<Order>> orders = new Map<String, List<Order>>();
for (Order o : [SELECT Id, Type, Status, EffectiveDate, SBQQ__Contracted__c, SBQQ__Quote__r.SBQQ__BillingName__c,
        (SELECT Id, Product2.ProductCode, Quantity, ServiceDate, SBQQ__Contract__c, SBQQ__Asset__c, SBQQ__RevisedOrderProduct__c
         FROM OrderItems) FROM Order WHERE SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%' ORDER BY OrderNumber]) {
    String k = o.SBQQ__Quote__r.SBQQ__BillingName__c.removeStart(P);
    if (!orders.containsKey(k)) { orders.put(k, new List<Order>()); }
    orders.get(k).add(o);
}
Map<Id, Map<String, Decimal>> subQty = new Map<Id, Map<String, Decimal>>();   // contract -> product -> summed qty
Map<Id, Integer> revisions = new Map<Id, Integer>();
for (SBQQ__Subscription__c s : [SELECT SBQQ__Contract__c, SBQQ__Product__r.ProductCode, SBQQ__Quantity__c, SBQQ__RevisedSubscription__c,
        SBQQ__OrderProduct__c FROM SBQQ__Subscription__c WHERE SBQQ__Contract__r.SBQQ__Quote__r.SBQQ__BillingName__c LIKE 'MIGTEST P23 K%']) {
    if (!subQty.containsKey(s.SBQQ__Contract__c)) { subQty.put(s.SBQQ__Contract__c, new Map<String, Decimal>()); }
    Map<String, Decimal> m = subQty.get(s.SBQQ__Contract__c);
    String code = s.SBQQ__Product__r.ProductCode;
    m.put(code, (m.containsKey(code) ? m.get(code) : 0) + s.SBQQ__Quantity__c);
    if (s.SBQQ__RevisedSubscription__c != null) {
        revisions.put(s.SBQQ__Contract__c, (revisions.containsKey(s.SBQQ__Contract__c) ? revisions.get(s.SBQQ__Contract__c) : 0) + 1);
    }
}
Map<String, Decimal> assetQty = new Map<String, Decimal>();   // fixture|product -> qty, assets reached from order items
Set<Id> assetIds = new Set<Id>();
Map<Id, String> assetFixture = new Map<Id, String>();
for (String k : orders.keySet()) {
    for (Order o : orders.get(k)) { for (OrderItem i : o.OrderItems) { if (i.SBQQ__Asset__c != null) { assetFixture.put(i.SBQQ__Asset__c, k); } } }
}
for (Asset a : [SELECT Id, Product2.ProductCode, Quantity, SBQQ__RequiredByAsset__c, SBQQ__RequiredBySubscription__c FROM Asset
        WHERE Id IN :assetFixture.keySet()]) {
    String key = assetFixture.get(a.Id).left(3) + '|' + a.Product2.ProductCode;
    assetQty.put(key, (assetQty.containsKey(key) ? assetQty.get(key) : 0) + a.Quantity);
}

// ---------- checks ----------
check(lines, 'K01..K10,K12 contract dates 2026-01-01..2026-12-31', allDated(contracts, jan, dec, new List<String>{
    'K01 ANNUAL', 'K02 MONTHLY', 'K04 MIXED', 'K05 BUNDLE-MIXED', 'K06 BUNDLE-NESTED', 'K07 AMEND-UP', 'K08 AMEND-DOWN',
    'K09 AMEND-NEW', 'K10 CANCEL' }));
check(lines, 'K01 sub P-CPQ-SUB 10', qty(contracts, subQty, 'K01 ANNUAL', 'P-CPQ-SUB') == 10);
check(lines, 'K02 sub MIG23-SUB-M 5', qty(contracts, subQty, 'K02 MONTHLY', 'MIG23-SUB-M') == 5);
check(lines, 'K03 one-time only: order contracted, no contract', orders.containsKey('K03 ONETIME')
    && orders.get('K03 ONETIME')[0].SBQQ__Contracted__c && !contracts.containsKey('K03 ONETIME'));
check(lines, 'K03 asset P-CPQ-ONE 2', assetQty.get('K03|P-CPQ-ONE') == 2);
check(lines, 'K04 sub 5 + asset P-CPQ-ONE 1 on a line without contract (D-118)', qty(contracts, subQty, 'K04 MIXED', 'P-CPQ-SUB') == 5
    && assetQty.get('K04|P-CPQ-ONE') == 1 && noContractLine(orders.get('K04 MIXED'), 'P-CPQ-ONE'));
check(lines, 'K05 subs SUITE 1 + LIC 5, asset DEV 1', qty(contracts, subQty, 'K05 BUNDLE-MIXED', 'MIG23-SUITE') == 1
    && qty(contracts, subQty, 'K05 BUNDLE-MIXED', 'MIG23-LIC') == 5 && assetQty.get('K05|MIG23-DEV') == 1);
check(lines, 'K06 sub 1, assets KIT 2 / CONTROLLER 2 / MODULE 4', qty(contracts, subQty, 'K06 BUNDLE-NESTED', 'P-CPQ-SUB') == 1
    && assetQty.get('K06|MIG19C-KIT') == 2 && assetQty.get('K06|MIG19C-CONTROLLER') == 2 && assetQty.get('K06|MIG19C-MODULE') == 4);
check(lines, 'K07 amended 10 -> 15 from 2026-07-01', amended(orders, 'K07 AMEND-UP', Date.newInstance(2026, 7, 1))
    && qty(contracts, subQty, 'K07 AMEND-UP', 'P-CPQ-SUB') == 15 && revisions.get(contracts.get('K07 AMEND-UP')[0].Id) >= 1);
check(lines, 'K08 amended 10 -> 7 from 2026-07-01', amended(orders, 'K08 AMEND-DOWN', Date.newInstance(2026, 7, 1))
    && qty(contracts, subQty, 'K08 AMEND-DOWN', 'P-CPQ-SUB') == 7);
check(lines, 'K09 net-new MIG19C-SUB 2 + P-CPQ-ONE 1 from 2026-07-01', amended(orders, 'K09 AMEND-NEW', Date.newInstance(2026, 7, 1))
    && qty(contracts, subQty, 'K09 AMEND-NEW', 'P-CPQ-SUB') == 5 && qty(contracts, subQty, 'K09 AMEND-NEW', 'MIG19C-SUB') == 2
    && assetQty.get('K09|P-CPQ-ONE') == 1);
check(lines, 'K10 cancelled 5 -> 0 from 2026-09-01', amended(orders, 'K10 CANCEL', Date.newInstance(2026, 9, 1))
    && qty(contracts, subQty, 'K10 CANCEL', 'P-CPQ-SUB') == 0);
check(lines, 'K11 contract 2025-12-01..2026-11-30, sub 3', contracts.containsKey('K11 RENEWAL')
    && contracts.get('K11 RENEWAL')[0].StartDate == Date.newInstance(2025, 12, 1) && contracts.get('K11 RENEWAL')[0].EndDate == Date.newInstance(2026, 11, 30)
    && qty(contracts, subQty, 'K11 RENEWAL', 'P-CPQ-SUB') == 3);
check(lines, 'K11 renewal contract 2026-12-01..2027-11-30, sub 3', contracts.containsKey('K11 RENEWAL-Q')
    && contracts.get('K11 RENEWAL-Q')[0].StartDate == Date.newInstance(2026, 12, 1)
    && qty(contracts, subQty, 'K11 RENEWAL-Q', 'P-CPQ-SUB') == 3);
check(lines, 'K12 one order -> two contracts (shared order)', orders.containsKey('K12 SHARED') && orders.get('K12 SHARED').size() == 1
    && contracts.containsKey('K12 SHARED') && contracts.get('K12 SHARED').size() == 2);
check(lines, 'All fixture orders Activated + contracted', allContracted(orders));

for (String l : lines) {
    if (l.startsWith('PASS')) { pass++; } else { fail++; }
    System.debug(LoggingLevel.ERROR, 'P23 ' + l);
}
System.debug(LoggingLevel.ERROR, 'P23 VERIFY pass=' + pass + ' fail=' + fail);

void check(List<String> out, String name, Boolean ok) { out.add((ok == true ? 'PASS ' : 'FAIL ') + name); }
Decimal qty(Map<String, List<Contract>> cs, Map<Id, Map<String, Decimal>> sq, String k, String code) {
    if (!cs.containsKey(k)) { return -1; }
    Decimal total = 0;
    for (Contract c : cs.get(k)) { if (sq.containsKey(c.Id) && sq.get(c.Id).containsKey(code)) { total += sq.get(c.Id).get(code); } }
    return total;
}
Boolean allDated(Map<String, List<Contract>> cs, Date s, Date e, List<String> keys) {
    for (String k : keys) {
        if (!cs.containsKey(k)) { return false; }
        for (Contract c : cs.get(k)) { if (c.StartDate != s || c.EndDate != e) { return false; } }
    }
    return true;
}
Boolean noContractLine(List<Order> os, String code) {
    if (os == null) { return false; }
    for (Order o : os) { for (OrderItem i : o.OrderItems) { if (i.Product2.ProductCode == code && i.SBQQ__Contract__c == null) { return true; } } }
    return false;
}
Boolean amended(Map<String, List<Order>> os, String k, Date effective) {
    for (String key : os.keySet()) {
        if (key != k + ' AMEND') { continue; }
        for (Order o : os.get(key)) { if (o.Type == 'Amendment' && o.EffectiveDate == effective && o.SBQQ__Contracted__c) { return true; } }
    }
    return false;
}
Boolean allContracted(Map<String, List<Order>> os) {
    for (List<Order> l : os.values()) { for (Order o : l) { if (o.Status != 'Activated' || !o.SBQQ__Contracted__c) { return false; } } }
    return true;
}
