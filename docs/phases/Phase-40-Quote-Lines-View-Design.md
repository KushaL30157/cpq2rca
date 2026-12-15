# Phase 40: quote lines view on the Quotes tab (design)

Status: **design approved (D-162), 14 December 2026.** 40d (Apex and permission set) and 40e (LWC) are deployed to
cpq2rca (14 December 2026, deploy 0AfdN00000KqvWXSAZ, from validation 0AfdN00000Kqv6jSAB: 15 of 15 tests pass); the
live check of the server side passed (section 9). The on-screen check is yours. Clickable mockup, built from the real CPQ lines in cpq2rca
(private page; press Play, then click the eye icon next to a row's checkbox; in a ramp quote, try the
"Year blocks / Year columns" toggle):
https://claude.ai/artifact/P8o11wKeEbAnixY6A1diS9

Already done in this phase (D-161, deployed): the Quotes tab is grouped in one collapsible section per account, with
an Account lookup filter ([Phase-40-Quotes-By-Account.md](Phase-40-Quotes-By-Account.md)).

## 1. Why

The Quotes tab shows one row per CPQ quote, but not its lines. To see them today you open the CPQ quote in its own
tab and read the line editor, where the ramp years of one product are spread over separate segment columns or groups.

The pop-up shows the CPQ quote lines, and nothing else:
- **ramp lines in their own section, divided into Year 1, Year 2, …**, with a subtotal per year;
- **regular lines in another section**, with bundles shown as a tree and a subtotal.

The quote's details and the migration result stay in the Quotes tab row, so the pop-up stays short (your decision:
"it should have quote lines from CPQ only").

This is a view only. The quote migration, the reprice and the service don't change.

## 2. What the user sees

Each quote row in every account section has a small eye icon next to its checkbox (tooltip "View lines"), as the
Contracts tab has its family icon (Phase 38). It opens a pop-up over the tab:
- **Title:** "Quote lines: <quote>", with the test case under it.
- **Ramp lines** (only when the quote has ramp lines). One block per year, titled with the segment label and the
  year's period, for example "Year 1 · 2027-01-01 → 2027-12-31 · 2 lines", and the year subtotal on the right.
  Each block lists that year's lines: line number, product, quantity, list price, discount, net unit, net total and
  the CPQ group. Under the product, in grey:
  - "Series n", only when the quote has more than one ramp series;
  - "MDQ <dimension>" for an MDQ line;
  - "in bundle <parent product>" for a ramped bundle option.
- **Ramp layout toggle** "Year blocks | Year columns", on the right of the "Ramp lines" title. Year blocks is the
  default. Year columns shows one row per series (product, "Series n", MDQ, "in bundle …") and one column per year;
  each cell has the year's net total and "qty × net unit" under it; the last column is the series total and the
  footer row has the year subtotals and the ramp total. The choice lasts while the pop-up is open, and resets to Year
  blocks the next time it opens.
- **Regular lines:** every other line, bundle options indented under their parent ("option of <parent>"), with
  charge type, billing frequency, dates (start → end, or the start only for one-time lines), quantity, prices,
  discount, net total, CPQ group, and a subtotal.
- A quote without ramp lines shows one section, titled **"Quote lines"**. A quote with only ramp lines shows only the
  ramp section.
- **Close** button.

Not in the pop-up: quote header fields, the RCA side (migration and reprice status, RCA quote, error) and a grand
total check. Opening the pop-up doesn't change the selection; Migrate Selected and Reprice
Selected work as today.

**Example:** TQ-02 "Subscription + one-time", Q-00867 (no ramp):

```
Quote lines: Q-00867
TQ-02 Subscription + one-time
  Quote lines  2 lines
    #  Product    Charge     Billing  Dates                     Qty  List     Disc.  Net unit  Net total  Group
    1  P-CPQ-SUB  Recurring  Annual   2027-01-01 → 2027-12-31    5   $100.00  —      $100.00   $500.00    —
    2  P-CPQ-ONE  One-Time   —        2027-01-01                 1   $500.00  —      $500.00   $500.00    —
    Subtotal                                                                                   $1,000.00
```

**Example:** TQ-16 "Two ramp series + fee", Q-00891:

```
Quote lines: Q-00891
TQ-16 Two ramp series + fee (B4)
  Ramp lines  2 series · 2 years · 4 lines                         [Year blocks | Year columns]
  ┌ Year 1 · 2027-01-01 → 2027-12-31 · 2 lines                      Year subtotal $300.00
  │ 1  MIG19C-SUB  Series 1     qty 2   $100.00   $200.00
  │ 2  MIG19C-SUB  Series 2     qty 1   $100.00   $100.00
  ┌ Year 2 · 2028-01-01 → 2028-12-31 · 2 lines                      Year subtotal $700.00
  │ 1  MIG19C-SUB  Series 1     qty 3   $100.00   $300.00
  │ 2  MIG19C-SUB  Series 2     qty 4   $100.00   $400.00
  Regular lines  1 line
    3  P-CPQ-ONE  One-Time  2027-01-01  qty 1  $500.00                Subtotal $500.00
```

The same ramp with **Year columns**:

```
  Product / series        Year 1 (2027)     Year 2 (2028)     Series total
  MIG19C-SUB  Series 1    $200.00  2 × $100  $300.00  3 × $100  $500.00
  MIG19C-SUB  Series 2    $100.00  1 × $100  $400.00  4 × $100  $500.00
  Year subtotal           $300.00           $700.00           $1,000.00
```

**Example:** TQ-20 "Bundle with a ramped option", Q-00895:

```
  Ramp lines  1 series · 2 years · 2 lines
  ┌ Year 1 · 2027-01-01 → 2027-12-31      2  MIG20-CPQ-MDQ  MDQ MIG20 Annual · in bundle MIG20-CPQ-PARENT  qty 2  $200.00
  ┌ Year 2 · 2028-01-01 → 2028-12-31      2  MIG20-CPQ-MDQ  MDQ MIG20 Annual · in bundle MIG20-CPQ-PARENT  qty 3  $300.00
  Regular lines  2 lines
    1  MIG20-CPQ-PARENT                         2027-01-01 → 2028-12-31  qty 1  $100.00
    3    MIG20-CPQ-SIBLING  option of MIG20-CPQ-PARENT                   qty 1  $120.00     Subtotal $220.00
```

## 3. Data rules

1. **Lines:** every `SBQQ__QuoteLine__c` of the quote, sorted by `SBQQ__Number__c`, then `SBQQ__SegmentIndex__c`.
2. **Ramp line:** `SBQQ__SegmentKey__c`, `SBQQ__SegmentIndex__c` or `SBQQ__Dimension__c` is set. This is the same rule
   the quote migration uses ([validate.py:169](../../migration-service/app/migration/validate.py)), so the pop-up's
   sections match what the migration treats as a ramp.
3. **Year:** `SBQQ__SegmentIndex__c`. The block title is `SBQQ__SegmentLabel__c` ("Year 1"), or "Year n" when the
   label is blank. A ramp line without a segment index (not in the showcase) goes into a last block, "No segment
   index".
4. **Series:** one `SBQQ__SegmentKey__c` is one series. Series are numbered by their first line number. "Series n" is
   shown only when the quote has more than one series.
5. **Year period:** the earliest `SBQQ__EffectiveStartDate__c` to the latest `SBQQ__EffectiveEndDate__c` of that
   year's lines.
6. **Bundles:** `SBQQ__RequiredBy__c`.
   - Regular lines form a tree: a root, then its options, indented, at any depth (TQ-18 KIT → CONTROLLER → MODULE).
   - A ramped option stays in its year block, marked "in bundle <parent>" (TQ-20).
   - A regular line whose parent is a ramp line is a root of the regular section, marked "in bundle <parent>".
7. **Amounts:** list price `SBQQ__ListPrice__c`, discount `SBQQ__Discount__c` (%), net unit `SBQQ__NetPrice__c`, net
   total `SBQQ__NetTotal__c`. The year subtotals and the regular subtotal add up `SBQQ__NetTotal__c`.
8. **CPQ group:** `SBQQ__Group__r.Name`, or "—". TQ-17 has one group per year; the year block still comes from the
   segment index, and the group name is shown on each line.

**Checked against the showcase lines** (read-only, cpq2rca, 14 December 2026). In every case the year subtotals plus
the regular subtotal equal the quote's net amount:

| Case | Quote | Ramp section | Regular section |
|---|---|---|---|
| TQ-02 | Q-00867 | none | SUB 5 = 500; ONE 1 = 500 |
| TQ-08 | Q-00873 | MDQ "MIG20 Annual": Year 1 qty 5 = 500 (2027), Year 2 qty 8 = 800 (2028) | none |
| TQ-10 | Q-00875 | none | P-CPQ-UNMAPPED 1 = 200 |
| TQ-14 | Q-00889 | 1 series: Year 1 = 200, Year 2 = 300 | ONE 500 |
| TQ-16 | Q-00891 | 2 series: Year 1 = 200 + 100 = 300, Year 2 = 300 + 400 = 700 | ONE 500 |
| TQ-17 | Q-00892 | Year 1 = 200 (group "Year 1"), Year 2 = 300 (group "Year 2") | none |
| TQ-18 | Q-00893 | none | KIT 500 → CONTROLLER 0 (10%) → MODULE 2 × 50 = 100 |
| TQ-20 | Q-00895 | MDQ option in bundle PARENT: Year 1 = 200, Year 2 = 300 | PARENT 100 → SIBLING 120 |
| TQ-21 | Q-00896 | none | SUB 2 × 90 = 180, group "Year 2027" |
| TQ-23 | Q-00898 | Year 1 = 200, Year 2 = 300 | KIT 500 → CONTROLLER 0 → MODULE 100 |

The 11 demo quotes (TQ-24 to TQ-34) have only regular lines (P-CPQ-SUB and P-CPQ-ONE).

## 4. Options (chosen: A by default, with a toggle to B)

| | A. Year blocks | B. Year columns (matrix) | C. One flat table with a Year column |
|---|---|---|---|
| What it is | one block per year, each with its lines and subtotal | one row per series, one column per year | one table of all lines, ramp lines tagged "Year n" |
| Reads best for | "what is sold in Year 2?" | "how does each product ramp?" | sorting and scanning |
| Many years (5+) | grows downwards, stays readable | gets wide; scrolls sideways | long table |

**Chosen: A as the default, with a toggle to B** (your choices: "One block per year", then "keep the toggle"). C
doesn't separate ramp and regular lines.

**Opening the pop-up:** the icon next to the checkbox, as in Phase 38 (a `button-icon` column, about 44 px). Icon
`utility:preview`, tooltip "View lines".

## 5. Server side

The pop-up shows one quote at a time, so its lines are loaded when it opens, not with the list. New Apex method
`MigrationConsoleController.getQuoteLines(Id quoteId)`:
- `@AuraEnabled`, **not cacheable**: every open reads the current lines.
- It returns a flat list of `QuoteLineRow`: Id, number, product code, quantity, list price, discount, net unit, net
  total, effective start and end, segment key, index and label, dimension name, group name, required-by Id, charge
  type, billing frequency, and `isRamp` (section 3 rule 2, worked out in Apex so the rule lives in one place).
- It refuses a record that isn't a CPQ quote ("This is not a CPQ quote.").
- The sections, years, series, tree and subtotals are built in the LWC from the flat list, as in the mockup. The title
  (quote and test case) comes from the row that was clicked, so no extra query.
- `getQuotes` is unchanged. No job or RCA data is read.

**Queries:** 1, the quote's lines (a quote with no lines returns an empty list; the pop-up says "This quote has no
lines.").

**Apex, not the Python service:** the view works when the service is down, as the rest of the console does.

## 6. Permissions

`Migration_Console_User` already reads `SBQQ__QuoteLine__c`, with field read on `SBQQ__Product__c`,
`SBQQ__SegmentIndex__c`, `SBQQ__RequiredBy__c` and `SBQQ__Bundle__c`. Added in 40d:
- **Field read on** `SBQQ__QuoteLine__c`: `SBQQ__Number__c`, `SBQQ__Quantity__c`, `SBQQ__ListPrice__c`,
  `SBQQ__Discount__c`, `SBQQ__NetPrice__c`, `SBQQ__NetTotal__c`, `SBQQ__EffectiveStartDate__c`,
  `SBQQ__EffectiveEndDate__c`, `SBQQ__SegmentKey__c`, `SBQQ__SegmentLabel__c`, `SBQQ__Dimension__c`, `SBQQ__Group__c`,
  `SBQQ__ChargeType__c`, `SBQQ__BillingFrequency__c`, `SBQQ__ProductCode__c` (only those that are not required
  fields; the deploy says which);
- **Read on** `SBQQ__QuoteLineGroup__c` and `SBQQ__Dimension__c` (for the names).

The Apex reads with `with sharing`, as the rest of the console does.

## 7. Decisions

| Id | Decision | Status |
|---|---|---|
| D-162 | "View lines" pop-up on the Quotes tab, opened by an icon next to the checkbox; CPQ quote lines only (no header, no RCA side, no grand total); ramp lines in one block per year with a toggle to year columns, regular lines in a bundle tree, each with subtotals; the rules of section 3 and the Apex method of section 5; view only | Recorded in DECISIONS.md |
| — | Quote lines only; the quote details and RCA summary are removed | Your decision ("it should have quotelines from cpq only … remove other things") |
| — | Ramp layout: one block per year by default, with a "Year blocks / Year columns" toggle | Your choices ("One block per year"; "there was toggle that we can keep it") |

## 8. Implementation steps (after approval; stop for review after each)

1. **40d, Apex** (written; validated check-only in cpq2rca on 14 December 2026, 0AfdN00000KqsorSAB: 15 of 15 tests
   of `MigrationConsoleControllerTest` pass; deployed with 40e):
   - `getQuoteLines` with `QuoteLineRow`;
   - tests in `MigrationConsoleControllerTest`, 2 new:
     - two ramp series (Year 1, Year 2, inserted out of order), an MDQ option in a bundle, a one-time fee as the
       bundle parent, a discounted option, and a line in a CPQ group: order by line number then year, the ramp flag,
       segment, dimension, group, parent and price fields;
     - a quote with no lines, and a null Id or an Account Id ("This is not a CPQ quote.");
   - the permission set changes (section 6);
   - check-only validation (`RunSpecifiedTests MigrationConsoleControllerTest`).
2. **40e, LWC** (written; validated check-only together with 40d in cpq2rca on 14 December 2026,
   0AfdN00000Kqv6jSAB; deployed on 14 December 2026, 0AfdN00000KqvWXSAZ):
   - `migrationConsole`: a `button-icon` column next to the checkbox in every account section (icon
     `utility:preview`, tooltip "View lines"); its row action opens the pop-up;
   - new `quoteLinesModal` (`lightning/modal`, size large): calls `getQuoteLines` on every open; the title, ramp and
     regular sections as in the mockup, with the Year blocks / Year columns toggle (`lightning-button-group`); Retry on an error; Close;
   - selection, Migrate Selected and Reprice Selected unchanged;
   - check-only validation, then deploy after your OK.
3. **40f, live:** check the pop-up on screen for the cases of section 3's table; docs.

## 9. Verification

- **Apex tests:** the data rules in section 3.
- **Live (anonymous Apex, read-only):** `getQuoteLines` for TQ-16 and TQ-20 returns the lines of section 3's table.
- **On screen:** the pop-up for TQ-02, TQ-08, TQ-10, TQ-16, TQ-17, TQ-18, TQ-20 and TQ-23 shows the sections, year
  blocks and subtotals of section 3's table; Year columns shows the same totals for TQ-08, TQ-16 and TQ-20.
- **Quotes tab:** selection, Migrate Selected and Reprice Selected unchanged; opening the pop-up doesn't change the
  selection.

**Live result, 14 December 2026 (after the deploy):** `getQuoteLines` on the 10 showcase quotes of section 3's table,
run read-only as the admin, returns the lines of that table. In every one, the ramp lines plus the regular lines equal
the quote's net amount:

| Case | Ramp lines | Regular lines | Total = CPQ net |
|---|---|---|---|
| TQ-02 | none | 1,000.00 | 1,000.00 |
| TQ-08 | 1,300.00 (series SC-TQ08, Year 1 and Year 2, MDQ "MIG20 Annual") | none | 1,300.00 |
| TQ-10 | none | 200.00 | 200.00 |
| TQ-14 | 500.00 | 500.00 | 1,000.00 |
| TQ-16 | 1,000.00 (series SC-TQ-16-0 and SC-TQ-16-1) | 500.00 | 1,500.00 |
| TQ-17 | 500.00 (groups "Year 1", "Year 2") | none | 500.00 |
| TQ-18 | none | 600.00 (CONTROLLER and MODULE with a parent; CONTROLLER discount 10) | 600.00 |
| TQ-20 | 500.00 (MDQ option with a parent) | 220.00 (SIBLING with a parent) | 720.00 |
| TQ-21 | none | 180.00 (group "Year 2027") | 180.00 |
| TQ-23 | 500.00 | 600.00 | 1,100.00 |
