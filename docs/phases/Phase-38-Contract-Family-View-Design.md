# Phase 38: contract family view on the Contracts tab (design)

Status: **design approved (D-157): option B, a "View family" pop-up opened by an icon next to the checkbox.**
38b (Apex) and 38c (LWC) are deployed to cpq2rca (10 December 2026, deploy 0AfdN00000KjB73SAF); the live check of
the server side passed (section 9). The on-screen check is yours. Clickable mockup, built from the showcase data (private page;
screens: option A tree grid, option B pop-up, and the four ways to open the pop-up):
https://claude.ai/artifact/MmXgG8xzpzR9gkGS7x2uQw

Already done in this phase: on the Contracts tab, the Status column is removed and "RCA Contract" is renamed
"Contract" (`contractMigrationPanel.js`, deployed to cpq2rca).

## 1. Why

The Contracts tab lists one flat row per CPQ contract: number, account, dates, status, migration status and RCA
contract. It doesn't show what makes up the contract:
- the original sale;
- each later change, in order;
- the customer, sales deal and order behind each of them;
- what the migration made of each one in RCA.

The family view puts all of that under the contract row, so a contract's history, and how far its migration got, can
be read at a glance. This helps a demo or a review.

This is a view only. The contract and quote migrations don't change.

## 2. What the user sees

Each contract row has a small family icon next to its checkbox (tooltip "View family"). It opens a pop-up over the
tab:
- **Header:** contract number and test case, account, dates, migration status and the RCA contract.
- **Timeline:** one card per member of the family, oldest first. The card shows the date, the label, the amount,
  the quote, opportunity and order links (or "not ordered"), the products, and the RCA side.
- A draft amendment has a dashed outline, because it was never ordered.

The members of a family:

| Member | When | Quote | Opportunity | Order | RCA side |
|---|---|---|---|---|---|
| **Original sale** | always | `Contract.SBQQ__Quote__c` | its `SBQQ__Opportunity2__c` | its order | RCA order made by the contract migration |
| **Amend 1, Amend 2, …** | one per ordered amendment | the amendment quote | its amendment opportunity | its amendment order | RCA order made by the contract migration (amendment replay) |
| **Draft amendment** | an amendment quote that was never ordered | the draft quote | its opportunity | none | RCA amendment quote made on the Quotes tab (Phase 34), and its job status |

**What each member shows:**
- Family label;
- Quote (link), Type, Quote status, Start date, Quote net amount;
- Opportunity (link) and stage;
- Order (link), Order status, Effective date, Order total;
- Products of the order (product code, quantity and contract action);
- RCA record (link) and its migration status.

The account (link) is in the pop-up header, because the whole family belongs to one account.

**The contract row** keeps today's columns (Test Case, CPQ Contract, Account, Start, End, Migration Status, Stage,
Reason, Contract) and checkbox. **Migrate Selected** keeps working on contracts only.

**Example:** the pop-up of TC-06 "Increase then cancel", contract 00000241:

```
Contract 00000241 · TC-06 Increase then cancel        MIGTEST Showcase · 2026-01-01 → 2026-12-31 · Not migrated
  ● 2026-01-01  Original sale  Q-00839  Quote      Opp: …  Order 00000313  Activated   RCA: not migrated
  ● 2026-04-01  Amend 1        Q-00859  Amendment  Opp: …  Order 00000326  Activated   RCA: not migrated
  ● 2026-10-01  Amend 2        Q-00860  Amendment  Opp: …  Order 00000327  Activated   RCA: not migrated
```

**Example:** the TQ-05 base contract, 00000245:

```
Contract 00000245 · TQ-05 base contract …
  ● 2026-01-01  Original sale    Q-00826  Quote      Opp: …  Order 00000317  Activated   RCA: not migrated
  ○ …           Draft amendment  Q-00862  Amendment  Opp: …  not ordered                 RCA quote: not migrated
```

## 3. Data rules

The rules mirror contract discovery ([discover.py](../../migration-service/app/contracts/discover.py), Phase 22
R1–R11).

1. **The contract list:** unchanged.
   - CPQ contracts (`SBQQ__Quote__c != null`) that aren't RCA copies (`Legacy_CPQ_Contract__c = null`).
   - Same filters, *Test cases only* included.
2. **Original sale:** the quote in `Contract.SBQQ__Quote__c`, and the orders where `Order.SBQQ__Quote__c` is that
   quote (R1).
3. **Amendments:** quotes where `SBQQ__MasterContract__c` is the contract and `SBQQ__Type__c = 'Amendment'` (R2).
   - **Ordered** (`SBQQ__Ordered__c = true`): one row per order (`Order.SBQQ__Quote__c`), sorted by order
     `EffectiveDate`, then `CreatedDate`, as discovery replays them. The labels are Amend 1..n in that order.
   - **Not ordered:** "Draft amendment", after the ordered ones, by `CreatedDate`. No order.
   - **Ordered, but no order found** (rare): "Amendment (no order)", with the drafts. Discovery has nothing to replay
     for it.
   - Discovery's rule is followed exactly: every non-renewal quote with `SBQQ__MasterContract__c` = the contract,
     whatever its type.
4. **Not used:** `Contract.SBQQ__Order__c`, because CPQ moves it to the latest order (R3).
5. **Several orders for one quote:** each order is its own row with the same label. This is rare: an order split.
6. **Renewals** (`SBQQ__Opportunity2__r.SBQQ__RenewedContract__c = contract`) are never migrated (R2), so they are
   **hidden** (your decision). The showcase has none.
7. **RCA side:**
   - **Contract:** `Migration_Job__c.RCA_Contract__c` (the job keyed by the CPQ contract Id), shown today.
   - **Order:** the RCA order whose `Legacy_CPQ_Order__c` is the CPQ order Id. When the contract job succeeded but a
     CPQ order has no RCA order, the member says "No RCA order". A failed contract shows its error in the header only.
   - **Draft amendment:** `Migration_Job__c.RCA_Quote__c` and `Status__c` of the job keyed by the CPQ quote Id, as the
     Quotes tab shows them.

**Checked against the showcase data** (read-only, 9 December 2026: 14 contracts, 25 quotes, 21 orders):

| Contracts | Family |
|---|---|
| TC-01, TC-08, TC-09, TC-10 | Original sale only |
| TC-02 … TC-05, TC-07 | Original sale + Amend 1 |
| TC-06 | Original sale + Amend 1 + Amend 2 |
| TQ-05, TQ-06, TQ-07 base, TQ-11 base | Original sale + Draft amendment (Q-00862 … Q-00865) |

## 4. Options (chosen: B, opened by an icon next to the checkbox)

| | A. Tree grid on the Contracts tab | B. "View family" modal | C. Contract record page |
|---|---|---|---|
| What it is | `lightning-tree-grid` replaces the flat table; each contract expands in place | the flat table stays; a row action opens a modal with a vertical timeline, one card per quote and order | a component on the CPQ Contract page with the same timeline |
| Demo | best: expand any contract next to its migration status, without leaving the tab | good: one contract at a time | outside the console |
| Change to the tab | larger: new grid, selection limited to contract rows | small: one row action and one modal | none |
| Effort | medium | medium | medium; needs a page layout change |
| Risk | tree-grid selection: child rows must be ignored when migrating; tree grid has no built-in sorting | none for the tab | page activation per org |

**Chosen: B** (your decision, D-157). The table and Migrate Selected stay as they are, and the pop-up gives each
contract's story room.

**Opening the pop-up:** four ways were mocked up, all standard `lightning-datatable` cell types: a row menu ▾, an
icon next to the checkbox, a "Family" summary link, and the test case name as a link. **Chosen: the icon next to the
checkbox** (a `button-icon` column, about 44 px, tooltip "View family").

## 5. Server side

With option B, the pop-up shows one contract at a time, so the family is loaded per contract when it opens, not for
the whole list. New Apex method `ContractMigrationController.getContractFamily(Id contractId)`:
- `@AuraEnabled`, **not cacheable**: every open reads the latest migration result.
- It returns `ContractFamily`: the contract row (as `getContracts` builds it), `accountId`, `rcaContractNumber`, and
  `members`, a list of `FamilyMember` (label, kind, quote, opportunity, order, products, migration status, error code,
  RCA record).
- It refuses a record that isn't a CPQ contract ("This is not a CPQ contract.").
- `getContracts` is unchanged; only the row building moved into a shared helper.

**Queries:** 6, all for one contract, none inside a loop:
1. the contract;
2. its quotes: `Id = :originalQuote OR (SBQQ__MasterContract__c = :contract AND SBQQ__Type__c != 'Renewal')`, with the
   opportunity name and stage;
3. their CPQ orders: `SBQQ__Quote__c IN :quotes AND Legacy_CPQ_Order__c = null`, by `EffectiveDate, CreatedDate`;
4. the order lines (products);
5. the RCA orders: `Legacy_CPQ_Order__c IN :cpqOrderIds`;
6. the jobs: the contract's job and the drafts' Quotes tab jobs, by `Idempotency_Key__c`.

The list itself costs nothing extra: the Contracts tab still loads only `getContracts`.

**Apex, not the Python service:** the view works when the service is down, as the rest of the console does.

## 6. Permissions

`Migration_Console_User` could read Account, Contract, Opportunity, `SBQQ__Quote__c` and Quote, **but not Order**.
Added in 38b, so the links in the pop-up open for a console user:
- **Read on Order.**
- **Field read on** `Order.SBQQ__Quote__c`, `Order.Legacy_CPQ_Order__c`, `OrderItem.SBQQ__ContractAction__c`,
  `SBQQ__Quote__c.SBQQ__MasterContract__c`, `SBQQ__Quote__c.SBQQ__Opportunity2__c` and
  `SBQQ__Quote__c.SBQQ__StartDate__c`.

The Apex reads the family as the rest of the console does (`with sharing`), so it needs no more than this.

## 7. Decisions

| Id | Decision | Status |
|---|---|---|
| D-157 | Family pop-up (option B), opened by an icon next to the checkbox; the rules of section 3 and the Apex method of section 5; view only, the migrations don't change | Recorded in DECISIONS.md |
| — | Renewal quotes are hidden | Your decision ("Hide them") |
| — | Contracts tab: the Status column is removed and "RCA Contract" is renamed "Contract" | Your decision; done and deployed, part of Phase 38 |

## 8. Implementation steps (after approval; stop for review after each)

1. **38b, Apex** (written; validated check-only in cpq2rca on 10 December 2026: 9 of 9 tests pass, 99.5% coverage
   of `ContractMigrationController`; not deployed):
   - `getContractFamily` with `ContractFamily` and `FamilyMember`;
   - `ContractMigrationControllerTest`, 2 new tests:
     - original, Amend 1..n by order date (not creation), an order split, an ordered quote without an order, a draft
       with its failed job, a hidden renewal, products, the RCA order link, and "No RCA order";
     - a contract without orders, and a record that isn't a CPQ contract;
   - the permission set changes (section 6).
2. **38c, LWC** (written; validated check-only together with 38b in cpq2rca on 10 December 2026; not deployed):
   - `contractMigrationPanel`: a `button-icon` column next to the checkbox (icon `utility:hierarchy`, tooltip
     "View family"); its row action opens the pop-up;
   - new `contractFamilyModal` (`lightning/modal`, size medium): calls `getContractFamily` on every open; header
     with contract, account, dates, migration status and RCA contract; the timeline as in the mockup; Retry on an
     error; Close;
   - the table, selection and Migrate Selected unchanged.
3. **38d, live** (deployed on 10 December 2026 from the validated run, deploy 0AfdN00000KjB73SAF):
   - deploy to cpq2rca;
   - check the showcase families in the pop-up before and after migrating the contracts;
   - docs.

## 9. Verification

- **Apex tests:** the data rules in section 3, and the RCA side before and after migration.
- **Live:** the 14 showcase contracts show the families in section 3's table. After migrating them:
  - every Original and Amend row shows its RCA order;
  - every Draft amendment shows its RCA quote once the Quotes tab has migrated it.
- **Migrate Selected:** unchanged; opening the pop-up doesn't change the selection.

**Live result, 10 December 2026 (before any migration):** `getContractFamily` on the 14 showcase contracts, run
read-only as the admin, matches section 3's table:

| Contract | Family returned |
|---|---|
| TC-01, TC-08, TC-09, TC-10 | Original sale only (TC-08: three MDQ lines; TC-10: the bundle's four lines) |
| TC-02 … TC-05, TC-07 | Original sale + Amend 1, with the amendment's contract action (Quantity Increase, Quantity Decrease, New, Cancel) |
| TC-06 (00000241) | Original 00000313 (2026-01-01, 1,000.00) + Amend 1 00000326 (2026-04-01, 375.00) + Amend 2 00000327 (2026-10-01, −375.00) |
| TQ-05, TQ-06, TQ-07 base, TQ-11 base | Original sale + Draft amendment Q-00862 … Q-00865, no order |

Every member had its opportunity, and every one was "Not migrated", as expected before migration. The after-migration
check (RCA orders and RCA quotes in the pop-up) runs when the showcase is next migrated.
