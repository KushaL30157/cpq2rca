// Showcase catalog, quote cases TQ-13..TQ-23 (D-150): one CPQ quote per row of docs/Quote-Structure-Coverage.md that the
// quote migration supports (plus two held rows), on account "MIGTEST Showcase". Plain Draft quotes ('MIGTEST SC Q <case>'),
// calculated by CPQ, never ordered. Line building follows scripts/apex/phase19_seed_r20.apex (segment-key ramps, groups,
// MIG19C kit -> controller (Discount (%) attribute) -> module) and phase20_seed_ramped_bundle.apex (MIG20 bundle ramp).
// Idempotent: an existing case is skipped. Also relabels TQ-08 / TQ-09 (succeed since D-150) and TQ-12 (not listed, D-156).
// Run through scripts/showcase/seed.py (after seed.apex).
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
Account acc = [SELECT Id FROM Account WHERE Name = 'MIGTEST Showcase' LIMIT 1];
Contact con = [SELECT Id FROM Contact WHERE AccountId = :acc.Id LIMIT 1];
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Database.DMLOptions dml = new Database.DMLOptions();
dml.DuplicateRuleHeader.allowSave = true;
String openStage;
for (Schema.PicklistEntry e : Opportunity.StageName.getDescribe().getPicklistValues()) {
    if (e.isActive() && openStage == null && !e.getValue().startsWith('Closed')) { openStage = e.getValue(); }
}

// ---- relabel the cases that changed: TQ-08 / TQ-09 succeed since D-150; TQ-12 is not listed since D-156 ----
Map<String, String> relabel = new Map<String, String>{
    'MIGTEST SC Q TQ-08' => 'TQ-08 Multi-year MDQ quote (annual ramp)',
    'MIGTEST SC Q TQ-09' => 'TQ-09 Flat bundle (parent + option)',
    'MIGTEST SC O TQ-12' => 'TQ-12 Ordered quote (not listed; migrates with its contract)'
};
List<SBQQ__Quote__c> toRelabel = new List<SBQQ__Quote__c>();
for (SBQQ__Quote__c q : [SELECT Id, SBQQ__BillingName__c, Migration_Test_Case__c FROM SBQQ__Quote__c
                         WHERE SBQQ__Account__c = :acc.Id AND SBQQ__BillingName__c IN :relabel.keySet()]) {
    String label = relabel.get(q.SBQQ__BillingName__c);
    if (q.Migration_Test_Case__c != label) { q.Migration_Test_Case__c = label; toRelabel.add(q); }
}
if (!toRelabel.isEmpty()) {
    SBQQ.TriggerControl.disable();
    try { update toRelabel; } finally { SBQQ.TriggerControl.enable(); }
}

// ---- catalog ----
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry WHERE Pricebook2Id = :book
        AND CurrencyIsoCode = 'USD' AND IsActive = true AND ProductSellingModelId = null AND Product2.ProductCode IN
        ('MIG19C-SUB', 'MIG19C-KIT', 'MIG19C-CONTROLLER', 'MIG19C-MODULE', 'P-CPQ-ONE', 'P-CPQ-SUB',
         'MIG20-CPQ-PARENT', 'MIG20-CPQ-MDQ', 'MIG20-CPQ-SIBLING')]) {
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(9, pbe.size(), 'Missing CPQ price book entries (C1130 / Phase 4 / Phase 20 catalogs)');
Map<String, Id> option = new Map<String, Id>();
for (SBQQ__ProductOption__c o : [SELECT Id, SBQQ__ConfiguredSKU__r.ProductCode, SBQQ__OptionalSKU__r.ProductCode
        FROM SBQQ__ProductOption__c WHERE SBQQ__ConfiguredSKU__r.ProductCode IN ('MIG19C-KIT', 'MIG19C-CONTROLLER', 'MIG20-CPQ-PARENT')]) {
    option.put(o.SBQQ__ConfiguredSKU__r.ProductCode + '>' + o.SBQQ__OptionalSKU__r.ProductCode, o.Id);
}
System.assertEquals(4, option.size(), 'MIG19C and MIG20 bundle options are required');
Id dimension = [SELECT Id FROM SBQQ__Dimension__c WHERE SBQQ__Product__r.ProductCode = 'MIG20-CPQ-MDQ' AND SBQQ__Type__c = 'Year' LIMIT 1].Id;

// case -> {label, quote term in months, tokens}. Tokens (as phase19_seed_r20.apex):
//   RAMP:q,q[:d,d]  MIG20-CPQ-MDQ annual MDQ ramp (Year dimension), one segment per year (optional per-year discount)
//   GRAMP:q,q       MIG19C-SUB, one segment per year in one CPQ group per year
//   BUNDLE:n:disc   MIG19C kit n -> controller n (Discount (%) attribute = disc) -> module 2n
//   FEE             P-CPQ-ONE x1        SUB:q:months   P-CPQ-SUB, one line over <months>
//   GROUPSUB:q      P-CPQ-SUB in one CPQ group with its own dates and a 10% additional discount
//   MIG20RAMP       MIG20 parent (24 months) -> MDQ option 2 / 3 per year + flat sibling (24 months)
Map<String, List<Object>> cases = new Map<String, List<Object>>{
    'TQ-13' => new List<Object>{ 'TQ-13 24-month subscription (A2)', 24, new List<String>{ 'SUB:5:24' } },
    'TQ-14' => new List<Object>{ 'TQ-14 Annual ramp + one-time fee (B2)', 24, new List<String>{ 'RAMP:2,3', 'FEE' } },
    'TQ-15' => new List<Object>{ 'TQ-15 Ramp with a discount in year 2 (B3)', 24, new List<String>{ 'RAMP:2,3:0,10' } },
    'TQ-16' => new List<Object>{ 'TQ-16 Two ramp series + fee (B4)', 24, new List<String>{ 'RAMP:2,3', 'RAMP:1,4', 'FEE' } },
    'TQ-17' => new List<Object>{ 'TQ-17 Group ramp, one group per year (B5)', 12, new List<String>{ 'GRAMP:2,3' } },
    'TQ-18' => new List<Object>{ 'TQ-18 Nested bundle with Discount (%) attribute (C1)', 12, new List<String>{ 'BUNDLE:1:10' } },
    'TQ-19' => new List<Object>{ 'TQ-19 Bundle + one-time fee (C3)', 12, new List<String>{ 'BUNDLE:1:10', 'FEE' } },
    'TQ-20' => new List<Object>{ 'TQ-20 Bundle with a ramped option (D1)', 24, new List<String>{ 'MIG20RAMP' } },
    'TQ-21' => new List<Object>{ 'TQ-21 CPQ group with dates and discount (E1)', 12, new List<String>{ 'GROUPSUB:2' } },
    'TQ-22' => new List<Object>{ 'TQ-22 18-month term (A4, expected fail)', 18, new List<String>{ 'SUB:5:18' } },
    'TQ-23' => new List<Object>{ 'TQ-23 Ramp beside a bundle (D2, expected fail)', 24, new List<String>{ 'RAMP:2,3', 'BUNDLE:1:10' } }
};
Set<String> done = new Set<String>();
for (SBQQ__Quote__c q : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c WHERE SBQQ__Account__c = :acc.Id
                         AND SBQQ__BillingName__c LIKE 'MIGTEST SC Q TQ-%']) {
    done.add(q.SBQQ__BillingName__c.right(5));
}
Date start = Date.newInstance(2027, 1, 1);
Map<String, Opportunity> opps = new Map<String, Opportunity>();
for (String k : cases.keySet()) {
    if (!done.contains(k)) {
        opps.put(k, new Opportunity(Name = 'MIGTEST SC ' + (String) cases.get(k)[0], AccountId = acc.Id, StageName = openStage,
            CloseDate = start, Pricebook2Id = book));
    }
}
if (opps.isEmpty()) { System.debug(LoggingLevel.ERROR, 'SC SEED-Q created=0 relabelled=' + toRelabel.size()); return; }
Database.insert(opps.values(), dml);
Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String k : opps.keySet()) {
    List<Object> c = cases.get(k);
    Boolean grouped = false;
    for (String t : (List<String>) c[2]) { grouped = grouped || t.startsWith('GRAMP') || t.startsWith('GROUPSUB'); }
    quotes.put(k, new SBQQ__Quote__c(SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = true,
        SBQQ__Account__c = acc.Id, SBQQ__Opportunity2__c = opps.get(k).Id, SBQQ__PrimaryContact__c = con.Id,
        SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book, CurrencyIsoCode = 'USD', SBQQ__StartDate__c = start,
        SBQQ__SubscriptionTerm__c = (Integer) c[1], SBQQ__ExpirationDate__c = Date.newInstance(2027, 12, 31),
        SBQQ__PaymentTerms__c = 'Net 30', SBQQ__BillingName__c = 'MIGTEST SC Q ' + k, SBQQ__LineItemsGrouped__c = grouped,
        Migration_Test_Case__c = (String) c[0]));
}
insert quotes.values();

// Pass 0: groups. Pass 1: roots and standalone lines. Pass 2: first-level options. Pass 3: modules.
List<SBQQ__QuoteLineGroup__c> groups = new List<SBQQ__QuoteLineGroup__c>();
List<SBQQ__QuoteLine__c> roots = new List<SBQQ__QuoteLine__c>();
List<Integer> groupOf = new List<Integer>();
List<SBQQ__QuoteLine__c> kits = new List<SBQQ__QuoteLine__c>();
List<Decimal> kitDiscount = new List<Decimal>();
List<SBQQ__QuoteLine__c> mig20Parents = new List<SBQQ__QuoteLine__c>();
for (String k : quotes.keySet()) {
    SBQQ__Quote__c q = quotes.get(k);
    Integer position = 1, series = 0;
    for (String token : (List<String>) cases.get(k)[2]) {
        List<String> part = token.split(':');
        if (part[0] == 'RAMP' || part[0] == 'GRAMP') {
            List<String> qtys = part[1].split(',');
            List<String> discs = part.size() > 2 ? part[2].split(',') : new List<String>();
            for (Integer year = 0; year < qtys.size(); year++) {
                Date periodStart = start.addMonths(12 * year);
                // RAMP is a real CPQ MDQ ramp (MIG20-CPQ-MDQ + its Year dimension), as TQ-08 / TQ-20; GRAMP keeps
                // MIG19C-SUB with one CPQ group per year.
                Boolean mdq = part[0] == 'RAMP';
                SBQQ__QuoteLine__c l = line(q.Id, pbe.get(mdq ? 'MIG20-CPQ-MDQ' : 'MIG19C-SUB'), Decimal.valueOf(qtys[year]), position, true, 12);
                if (mdq) { l.SBQQ__Dimension__c = dimension; }
                l.SBQQ__SegmentKey__c = 'SC-' + k + '-' + series;
                l.SBQQ__SegmentIndex__c = year + 1;
                l.SBQQ__SegmentLabel__c = 'Year ' + (year + 1);
                l.SBQQ__StartDate__c = periodStart;
                l.SBQQ__EndDate__c = periodStart.addMonths(12).addDays(-1);
                if (!discs.isEmpty() && Decimal.valueOf(discs[year]) != 0) { l.SBQQ__Discount__c = Decimal.valueOf(discs[year]); }
                Integer g = -1;
                if (part[0] == 'GRAMP') {
                    groups.add(new SBQQ__QuoteLineGroup__c(SBQQ__Quote__c = q.Id, Name = 'Year ' + (year + 1),
                        SBQQ__Number__c = year + 1, SBQQ__StartDate__c = l.SBQQ__StartDate__c, SBQQ__EndDate__c = l.SBQQ__EndDate__c));
                    g = groups.size() - 1;
                }
                roots.add(l);
                groupOf.add(g);
            }
            series++;
        } else if (part[0] == 'BUNDLE') {
            SBQQ__QuoteLine__c kit = line(q.Id, pbe.get('MIG19C-KIT'), Decimal.valueOf(part[1]), position, false, null);
            kit.SBQQ__Bundle__c = true;
            roots.add(kit);
            groupOf.add(-1);
            kits.add(kit);
            kitDiscount.add(Decimal.valueOf(part[2]));
        } else if (part[0] == 'FEE') {
            roots.add(line(q.Id, pbe.get('P-CPQ-ONE'), 1, position, false, null));
            groupOf.add(-1);
        } else if (part[0] == 'SUB') {
            Integer months = Integer.valueOf(part[2]);
            SBQQ__QuoteLine__c l = line(q.Id, pbe.get('P-CPQ-SUB'), Decimal.valueOf(part[1]), position, true, months);
            l.SBQQ__StartDate__c = start;
            l.SBQQ__EndDate__c = start.addMonths(months).addDays(-1);
            roots.add(l);
            groupOf.add(-1);
        } else if (part[0] == 'GROUPSUB') {      // phase19_seed_quotes.apex GROUP, with a whole-year group period
            groups.add(new SBQQ__QuoteLineGroup__c(SBQQ__Quote__c = q.Id, Name = 'Year 2027', SBQQ__Number__c = 1,
                SBQQ__StartDate__c = start, SBQQ__EndDate__c = start.addMonths(12).addDays(-1), SBQQ__AdditionalDiscountRate__c = 10));
            SBQQ__QuoteLine__c l = line(q.Id, pbe.get('P-CPQ-SUB'), Decimal.valueOf(part[1]), position, true, null);
            roots.add(l);
            groupOf.add(groups.size() - 1);
        } else if (part[0] == 'MIG20RAMP') {     // phase20_seed_ramped_bundle.apex
            SBQQ__QuoteLine__c p = line(q.Id, pbe.get('MIG20-CPQ-PARENT'), 1, position, true, 24);
            p.SBQQ__Bundle__c = true;
            p.SBQQ__StartDate__c = start;
            p.SBQQ__EndDate__c = start.addMonths(24).addDays(-1);
            roots.add(p);
            groupOf.add(-1);
            mig20Parents.add(p);
        }
        position++;
    }
}
insert groups;
for (Integer i = 0; i < roots.size(); i++) {
    if (groupOf[i] >= 0) { roots[i].SBQQ__Group__c = groups[groupOf[i]].Id; }
}
insert roots;

List<SBQQ__QuoteLine__c> level1 = new List<SBQQ__QuoteLine__c>();
for (Integer i = 0; i < kits.size(); i++) {
    SBQQ__QuoteLine__c c = line(kits[i].SBQQ__Quote__c, pbe.get('MIG19C-CONTROLLER'), kits[i].SBQQ__Quantity__c,
        Integer.valueOf(kits[i].SBQQ__Number__c) * 10 + 1, false, null);
    c.SBQQ__Bundle__c = true;
    c.SBQQ__Bundled__c = true;
    c.SBQQ__RequiredBy__c = kits[i].Id;
    c.SBQQ__ProductOption__c = option.get('MIG19C-KIT>MIG19C-CONTROLLER');
    c.SBQQ__OptionLevel__c = 1;
    c.SBQQ__OptionType__c = 'Component';
    c.SBQQ__Discount__c = kitDiscount[i];          // the controller's Discount (%) configuration attribute
    level1.add(c);
}
for (SBQQ__QuoteLine__c p : mig20Parents) {
    Integer n = Integer.valueOf(p.SBQQ__Number__c);
    for (Integer year = 0; year < 2; year++) {
        SBQQ__QuoteLine__c m = line(p.SBQQ__Quote__c, pbe.get('MIG20-CPQ-MDQ'), year == 0 ? 2 : 3, n + 1, true, 12);
        m.SBQQ__StartDate__c = start.addYears(year);
        m.SBQQ__EndDate__c = start.addYears(year + 1).addDays(-1);
        m.SBQQ__Dimension__c = dimension;
        m.SBQQ__SegmentKey__c = 'SC-TQ-20-MDQ';
        m.SBQQ__SegmentIndex__c = year + 1;
        m.SBQQ__SegmentLabel__c = 'Year ' + (year + 1);
        level1.add(optionLine(m, p.Id, option.get('MIG20-CPQ-PARENT>MIG20-CPQ-MDQ')));
    }
    SBQQ__QuoteLine__c s = line(p.SBQQ__Quote__c, pbe.get('MIG20-CPQ-SIBLING'), 1, n + 2, true, 24);
    s.SBQQ__StartDate__c = start;
    s.SBQQ__EndDate__c = start.addMonths(24).addDays(-1);
    level1.add(optionLine(s, p.Id, option.get('MIG20-CPQ-PARENT>MIG20-CPQ-SIBLING')));
}
insert level1;
List<SBQQ__QuoteLine__c> modules = new List<SBQQ__QuoteLine__c>();
for (SBQQ__QuoteLine__c c : level1) {
    if (c.SBQQ__Product__c != pbe.get('MIG19C-CONTROLLER').Product2Id) { continue; }
    SBQQ__QuoteLine__c m = line(c.SBQQ__Quote__c, pbe.get('MIG19C-MODULE'), 2 * c.SBQQ__Quantity__c,
        Integer.valueOf(c.SBQQ__Number__c) + 1, false, null);
    m.SBQQ__RequiredBy__c = c.Id;
    m.SBQQ__ProductOption__c = option.get('MIG19C-CONTROLLER>MIG19C-MODULE');
    m.SBQQ__OptionLevel__c = 2;
    m.SBQQ__OptionType__c = 'Component';
    modules.add(m);
}
insert modules;
System.debug(LoggingLevel.ERROR, 'SC SEED-Q created=' + quotes.size() + ' relabelled=' + toRelabel.size()
    + ' lines=' + (roots.size() + level1.size() + modules.size()) + ' groups=' + groups.size());

// One quote line. months = null: no term (one-time, or a grouped line that takes its group's dates).
SBQQ__QuoteLine__c line(Id q, PricebookEntry e, Decimal qty, Integer position, Boolean recurring, Integer months) {
    SBQQ__QuoteLine__c l = new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id,
        SBQQ__PricebookEntryId__c = e.Id, SBQQ__Quantity__c = qty, SBQQ__Number__c = position,
        SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice, SBQQ__PricingMethod__c = 'List',
        SBQQ__ChargeType__c = recurring ? 'Recurring' : 'One-Time');
    if (recurring) {
        l.SBQQ__BillingFrequency__c = 'Annual';
        l.SBQQ__BillingType__c = 'Advance';
        l.SBQQ__SubscriptionPricing__c = 'Fixed Price';
        l.SBQQ__SubscriptionBase__c = 'List';
        l.SBQQ__DefaultSubscriptionTerm__c = 12;
        l.SBQQ__SubscriptionTerm__c = months;
    }
    return l;
}
SBQQ__QuoteLine__c optionLine(SBQQ__QuoteLine__c l, Id parent, Id opt) {
    l.SBQQ__RequiredBy__c = parent;
    l.SBQQ__ProductOption__c = opt;
    l.SBQQ__OptionLevel__c = 1;
    l.SBQQ__OptionType__c = 'Component';           // MIG20 options are 'Component' (Phase 42)
    l.SBQQ__Bundled__c = false;
    return l;
}
