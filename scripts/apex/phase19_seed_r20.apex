// Phase 19 R20 cohort: 20 tagged CPQ quotes (ramp, bundle, mix) for console review and migration.
// Reuses the C1130 test catalog (MIG19C-*) and the Phase 4 standalone products (P-CPQ-*). No catalog writes.
// Idempotent: labels that already exist are skipped. Set ONLY to a subset of labels to split the run.
System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
final String tag = 'MIGTEST Phase 19 R20';
final Set<String> ONLY = new Set<String>();   // empty = all

// Spec tokens (one quote = list of tokens):
//   RAMP:<qty,qty,..>[:<disc,disc,..>]  annual line ramp of MIG19C-SUB (one segment per year)
//   GRAMP:<qty,qty,..>                  annual ramp with one CPQ group per segment
//   BUNDLE:<n>:<controllerDisc|->[:<kitDisc>]  kit n / controller n / module 2n
//   FEE                                 P-CPQ-ONE one-time, qty 1
//   SUB:<qty>                           P-CPQ-SUB, 12 months
List<String> order = new List<String>{
    'RAMP2', 'RAMP3', 'RAMP3FLAT', 'RAMP4', 'RAMPAPR', 'RAMPDISC', 'GRPRAMP',
    'BUNDLE1', 'BUNDLE3', 'BUNDLENOATTR', 'BUNDLE2ROOT', 'BUNDLE5', 'BUNDLEKITDISC', 'BUNDLE4',
    'MIX-RAMP-FEE', 'MIX-RAMP-SUB', 'MIX-BUNDLE-FEE', 'MIX-BUNDLE-SUB', 'MIX-2RAMPS-FEE', 'MIX-RAMP-BUNDLE'
};
Map<String, List<String>> specs = new Map<String, List<String>>{
    'RAMP2' => new List<String>{ 'RAMP:2,3' },
    'RAMP3' => new List<String>{ 'RAMP:1,2,3' },
    'RAMP3FLAT' => new List<String>{ 'RAMP:5,5,5' },
    'RAMP4' => new List<String>{ 'RAMP:1,2,3,4' },
    'RAMPAPR' => new List<String>{ 'RAMP:2,4' },
    'RAMPDISC' => new List<String>{ 'RAMP:2,3:0,10' },
    'GRPRAMP' => new List<String>{ 'GRAMP:2,3' },
    'BUNDLE1' => new List<String>{ 'BUNDLE:1:10' },
    'BUNDLE3' => new List<String>{ 'BUNDLE:3:15' },
    'BUNDLENOATTR' => new List<String>{ 'BUNDLE:2:-' },
    'BUNDLE2ROOT' => new List<String>{ 'BUNDLE:1:10', 'BUNDLE:2:10' },
    'BUNDLE5' => new List<String>{ 'BUNDLE:5:20' },
    'BUNDLEKITDISC' => new List<String>{ 'BUNDLE:2:10:10' },
    'BUNDLE4' => new List<String>{ 'BUNDLE:4:5' },
    'MIX-RAMP-FEE' => new List<String>{ 'RAMP:2,3', 'FEE' },
    'MIX-RAMP-SUB' => new List<String>{ 'RAMP:1,2,3', 'SUB:2' },
    'MIX-BUNDLE-FEE' => new List<String>{ 'BUNDLE:1:10', 'FEE' },
    'MIX-BUNDLE-SUB' => new List<String>{ 'BUNDLE:2:10', 'SUB:3' },
    'MIX-2RAMPS-FEE' => new List<String>{ 'RAMP:2,3', 'RAMP:1,4', 'FEE' },
    'MIX-RAMP-BUNDLE' => new List<String>{ 'RAMP:2,3', 'BUNDLE:1:10' }
};

Account account = [SELECT Id FROM Account WHERE Name = 'MIGTEST Phase 19' LIMIT 1];
Id book = [SELECT Id FROM Pricebook2 WHERE IsStandard = true LIMIT 1].Id;
Id opp = [SELECT Id FROM Opportunity WHERE AccountId = :account.Id AND Pricebook2Id = :book ORDER BY CreatedDate LIMIT 1].Id;
Map<String, PricebookEntry> pbe = new Map<String, PricebookEntry>();
for (PricebookEntry e : [
    SELECT Id, Product2Id, Product2.ProductCode, UnitPrice FROM PricebookEntry
    WHERE Pricebook2Id = :book AND CurrencyIsoCode = 'USD' AND IsActive = true AND ProductSellingModelId = null
    AND Product2.ProductCode IN ('MIG19C-SUB', 'MIG19C-KIT', 'MIG19C-CONTROLLER', 'MIG19C-MODULE', 'P-CPQ-ONE', 'P-CPQ-SUB')
]) {
    System.assert(!pbe.containsKey(e.Product2.ProductCode), 'Duplicate source price for ' + e.Product2.ProductCode);
    pbe.put(e.Product2.ProductCode, e);
}
System.assertEquals(6, pbe.size(), 'C1130 and Phase 4 test catalogs are required');
Map<String, Id> option = new Map<String, Id>();
for (SBQQ__ProductOption__c o : [
    SELECT Id, SBQQ__OptionalSKU__r.ProductCode FROM SBQQ__ProductOption__c
    WHERE SBQQ__ConfiguredSKU__r.ProductCode IN ('MIG19C-KIT', 'MIG19C-CONTROLLER')
    AND SBQQ__OptionalSKU__r.ProductCode IN ('MIG19C-CONTROLLER', 'MIG19C-MODULE')
]) { option.put(o.SBQQ__OptionalSKU__r.ProductCode, o.Id); }
System.assertEquals(2, option.size(), 'C1130 bundle options are required');

Set<String> todo = new Set<String>(order);
if (!ONLY.isEmpty()) { todo.retainAll(ONLY); }
String pattern = tag + ' %';
for (SBQQ__Quote__c old : [SELECT SBQQ__BillingName__c FROM SBQQ__Quote__c
                           WHERE SBQQ__Account__c = :account.Id AND SBQQ__BillingName__c LIKE :pattern]) {
    todo.remove(old.SBQQ__BillingName__c.substring(tag.length() + 1));
}
if (todo.isEmpty()) { System.debug(LoggingLevel.ERROR, 'R20: nothing to create'); return; }

Map<String, SBQQ__Quote__c> quotes = new Map<String, SBQQ__Quote__c>();
for (String label : order) {
    if (!todo.contains(label)) { continue; }
    Date start = label == 'RAMPAPR' ? Date.newInstance(2027, 4, 1) : Date.newInstance(2027, 1, 1);
    quotes.put(label, new SBQQ__Quote__c(
        SBQQ__Account__c = account.Id, SBQQ__Opportunity2__c = opp, SBQQ__PricebookId__c = book, SBQQ__PriceBook__c = book,
        CurrencyIsoCode = 'USD', SBQQ__Type__c = 'Quote', SBQQ__Status__c = 'Draft', SBQQ__Primary__c = false,
        SBQQ__StartDate__c = start, SBQQ__SubscriptionTerm__c = 12, SBQQ__ExpirationDate__c = Date.newInstance(2027, 1, 31),
        SBQQ__BillingName__c = tag + ' ' + label, SBQQ__LineItemsGrouped__c = label == 'GRPRAMP'
    ));
}
insert quotes.values();

// Pass 0: groups. Pass 1: roots and standalone lines. Pass 2: controllers. Pass 3: modules.
List<SBQQ__QuoteLineGroup__c> groups = new List<SBQQ__QuoteLineGroup__c>();
List<SBQQ__QuoteLine__c> roots = new List<SBQQ__QuoteLine__c>();
List<Integer> groupOf = new List<Integer>();            // roots[i] -> groups index or -1
List<SBQQ__QuoteLine__c> kits = new List<SBQQ__QuoteLine__c>();
List<String> bundleSpecs = new List<String>();           // kits[i] -> its BUNDLE token
for (String label : quotes.keySet()) {
    SBQQ__Quote__c q = quotes.get(label);
    Integer position = 1;
    Integer series = 0;
    for (String token : specs.get(label)) {
        List<String> part = token.split(':');
        if (part[0] == 'RAMP' || part[0] == 'GRAMP') {
            List<String> qtys = part[1].split(',');
            List<String> discs = part.size() > 2 ? part[2].split(',') : new List<String>();
            for (Integer year = 0; year < qtys.size(); year++) {
                Date periodStart = q.SBQQ__StartDate__c.addMonths(12 * year);
                SBQQ__QuoteLine__c line = r20Line(q.Id, pbe.get('MIG19C-SUB'), Decimal.valueOf(qtys[year]), position, true);
                line.SBQQ__SegmentKey__c = 'R20-' + label + '-' + series;   // field max length 30
                line.SBQQ__SegmentIndex__c = year + 1;
                line.SBQQ__SegmentLabel__c = 'Year ' + (year + 1);
                line.SBQQ__StartDate__c = periodStart;
                line.SBQQ__EndDate__c = periodStart.addMonths(12).addDays(-1);
                if (!discs.isEmpty() && Decimal.valueOf(discs[year]) != 0) { line.SBQQ__Discount__c = Decimal.valueOf(discs[year]); }
                Integer g = -1;
                if (part[0] == 'GRAMP') {
                    groups.add(new SBQQ__QuoteLineGroup__c(SBQQ__Quote__c = q.Id, Name = 'Year ' + (year + 1),
                        SBQQ__Number__c = year + 1, SBQQ__StartDate__c = line.SBQQ__StartDate__c, SBQQ__EndDate__c = line.SBQQ__EndDate__c));
                    g = groups.size() - 1;
                }
                roots.add(line);
                groupOf.add(g);
            }
            series++;
        } else if (part[0] == 'BUNDLE') {
            SBQQ__QuoteLine__c kit = r20Line(q.Id, pbe.get('MIG19C-KIT'), Decimal.valueOf(part[1]), position, false);
            kit.SBQQ__Bundle__c = true;
            if (part.size() > 3) { kit.SBQQ__Discount__c = Decimal.valueOf(part[3]); }
            roots.add(kit);
            groupOf.add(-1);
            kits.add(kit);
            bundleSpecs.add(token);
        } else if (part[0] == 'FEE') {
            roots.add(r20Line(q.Id, pbe.get('P-CPQ-ONE'), 1, position, false));
            groupOf.add(-1);
        } else if (part[0] == 'SUB') {
            roots.add(r20Line(q.Id, pbe.get('P-CPQ-SUB'), Decimal.valueOf(part[1]), position, true));
            groupOf.add(-1);
        }
        position++;
    }
}
insert groups;
for (Integer i = 0; i < roots.size(); i++) {
    if (groupOf[i] >= 0) { roots[i].SBQQ__Group__c = groups[groupOf[i]].Id; }
}
insert roots;

List<SBQQ__QuoteLine__c> controllers = new List<SBQQ__QuoteLine__c>();
for (Integer i = 0; i < kits.size(); i++) {
    List<String> part = bundleSpecs[i].split(':');
    SBQQ__QuoteLine__c c = r20Line(kits[i].SBQQ__Quote__c, pbe.get('MIG19C-CONTROLLER'), kits[i].SBQQ__Quantity__c,
        Integer.valueOf(kits[i].SBQQ__Number__c) * 10 + 1, false);
    c.SBQQ__Bundle__c = true;
    c.SBQQ__Bundled__c = true;
    c.SBQQ__RequiredBy__c = kits[i].Id;
    c.SBQQ__ProductOption__c = option.get('MIG19C-CONTROLLER');
    c.SBQQ__OptionLevel__c = 1;
    c.SBQQ__OptionType__c = 'Component';
    if (part[2] != '-') { c.SBQQ__Discount__c = Decimal.valueOf(part[2]); }
    controllers.add(c);
}
insert controllers;
List<SBQQ__QuoteLine__c> modules = new List<SBQQ__QuoteLine__c>();
for (SBQQ__QuoteLine__c c : controllers) {
    SBQQ__QuoteLine__c m = r20Line(c.SBQQ__Quote__c, pbe.get('MIG19C-MODULE'), 2 * c.SBQQ__Quantity__c,
        Integer.valueOf(c.SBQQ__Number__c) + 1, false);
    m.SBQQ__RequiredBy__c = c.Id;
    m.SBQQ__ProductOption__c = option.get('MIG19C-MODULE');
    m.SBQQ__OptionLevel__c = 2;
    m.SBQQ__OptionType__c = 'Component';
    modules.add(m);
}
insert modules;
System.debug(LoggingLevel.ERROR, 'R20 quotes inserted: ' + quotes.size() + ', groups: ' + groups.size() + ', lines: '
    + (roots.size() + controllers.size() + modules.size()));

SBQQ__QuoteLine__c r20Line(Id q, PricebookEntry e, Decimal qty, Integer position, Boolean recurring) {
    SBQQ__QuoteLine__c line = new SBQQ__QuoteLine__c(SBQQ__Quote__c = q, SBQQ__Product__c = e.Product2Id,
        SBQQ__PricebookEntryId__c = e.Id, SBQQ__Quantity__c = qty, SBQQ__Number__c = position,
        SBQQ__ListPrice__c = e.UnitPrice, SBQQ__OriginalPrice__c = e.UnitPrice, SBQQ__PricingMethod__c = 'List',
        SBQQ__ChargeType__c = recurring ? 'Recurring' : 'One-Time');
    if (recurring) {
        line.SBQQ__BillingFrequency__c = 'Annual';
        line.SBQQ__BillingType__c = 'Advance';
        line.SBQQ__SubscriptionPricing__c = 'Fixed Price';
        line.SBQQ__DefaultSubscriptionTerm__c = 12;
        line.SBQQ__SubscriptionTerm__c = 12;
    }
    return line;
}
