# Phase 40: Quotes tab grouped by account (UI only)

Status: **deployed to cpq2rca on 14 December 2026: account sections (deploy `0AfdN00000Kqb82SAB`), then the
Account lookup (deploy `0AfdN00000Kqe5tSAB`).** The on-screen check (section 5) is yours. Decision: D-161.

## 1. Why

The Quotes tab showed every quote in one flat table, with Account as one column. With many accounts it was hard to
see what belongs to whom and how each account's migration is going. Your request: quotes account by account, in
collapsible sections, and a filter by account, **without any backend change**.

## 2. What changes on the Quotes tab

- **Account filter** (first in the filter row): a lookup that searches every account by name
  (`lightning-record-picker`, object Account). The chosen account is sent to the `accountId` parameter that
  `getQuotes` already had, so only its quotes are listed; clearing the lookup lists every account again. It combines
  with the other filters (Migration Status, Reprice Status, Test cases only): with *Test cases only* on, only the
  showcase account has quotes. (First built as a dropdown of the listed accounts; replaced by the lookup at your
  request, so any account can be searched.)
- **One collapsible section per account**, ordered by account name; the quotes inside keep their usual order.
  - Header: account name, quote count, badges with the counts by status (Succeeded, Failed, In progress,
    Not migrated, Repriced, Reprice failed; a badge shows only when its count is above 0), and "n selected".
  - Body: the same quote table as before, without the Account column (the header says it).
  - All sections are open when the tab opens. **Expand all** / **Collapse all** sit above the sections. Open or
    closed stays as you left it after a refresh or a filter change.
- **Selection:** each section has its own checkboxes, and its header checkbox selects the whole account. The
  selections of all sections add up: Migrate Selected and Reprice Selected send exactly those quotes, as before.
  Closing a section keeps its selection. Changing any filter clears the selection, so a hidden quote is never sent.
- The count line reads `N quotes in M accounts, K selected`. With no rows: "No quotes match the filters."

## 3. What doesn't change

- `MigrationConsoleController` (Apex) and its tests, the migration service, the batch, the reprice, Retry Failed and
  the progress panel.
- The Contracts tab (your decision: Quotes tab only).

## 4. Files

- `force-app/main/default/lwc/migrationConsole/migrationConsole.js`: account grouping (`groups`), the account
  lookup (`accountId`, `handleAccountChange`), status badges, per-account selection (`selectedByAccount`), expand / collapse.
- `migrationConsole.html`: Account lookup, account sections, Expand all / Collapse all, empty state.
- `migrationConsole.css` (new): section header layout.

## 5. Verification

- Check-only validation in cpq2rca: bundle compiles; MigrationConsoleControllerTest 13/13 (the Apex is unchanged).
- 40b, on screen:
  1. *Test cases only* on: "MIGTEST Showcase (22 quotes)" with the counts of the last run, plus the demo accounts.
  2. *Test cases only* on: five sections (MIGTEST Showcase and the four "MIGTEST Demo" accounts, TQ-24 to
     TQ-34). Search one in the Account lookup: only its section stays; clear it: all come back.
  3. Collapse / expand one section; Expand all / Collapse all.
  4. Select quotes in two sections: the count line and both headers show it; Migrate Selected sends exactly those.
     A filter change clears the selection.
  5. The batch panel, Retry Failed and Reprice Selected work as before.

## 6. Test cases on several accounts (TQ-24 to TQ-34)

Four accounts, "MIGTEST Demo Alpha Retail / Beta Logistics / Gamma Health / Delta Energy", with 11 simple Draft
quotes (`P-CPQ-SUB`, `P-CPQ-ONE`), created in cpq2rca on 14 December 2026 (Q-00910 to Q-00920). At your request
("we can add these test cases in test cases only") they are showcase test cases TQ-24 to TQ-34
([TEST-CASES](../TEST-CASES.md)), so *Test cases only* shows five account sections.

- `scripts/showcase/seed_accounts.apex` creates them, or labels them if they exist (found by opportunity
  `<account> deal <n>`); `seed.py` runs it after `seed_quotes.apex`. `advance.apex`'s recalc step also covers them.
- The showcase scripts treat the "MIGTEST Demo" accounts as part of the showcase: `cleanup.py --showcase` cleans
  them (accounts kept), plain `cleanup.py` leaves them alone; `run_cases.py quotes` / `report` and
  `preview_quotes.py` include them.

## 7. Status tabs instead of the status filters (D-163)

Status: **deployed to cpq2rca on 14 December 2026 (deploy 0AfdN00000KqxlFSAR, from validation 0AfdN00000Kqx0TSAR).**

The Migration Status and Reprice Status filters are replaced by four tabs, a segmented control with a count on each,
in the filter row right after the Account search (your decision: "tab sit on right side of account search"), then
*Test cases only*. The action buttons stay on their own row above, on the right. Every quote is in exactly one of the first three tabs:

| Tab | Rule (job of the quote) |
|---|---|
| **Pending** | everything not in the next two: no job yet, a migration still running (Queued … Loading), or migrated with a reprice that has not succeeded (none, Not Run, Queued, In Progress, Skipped) |
| **Successful** | migration `Succeeded` **and** reprice `Succeeded` |
| **Failed** | migration `Failed` **or** reprice `Failed` |
| **All** | every quote |

- The tabs filter in `migrationConsole`, on the rows `getQuotes` already returns (called with `All` / `All`), so each
  tab can show its count. No Apex change; `getFilterOptions` stays for the Contracts tab.
- The counts follow the Account lookup and *Test cases only*. Changing tab clears the selection, as any filter does.
- The tabs are a tab list for the keyboard: Tab reaches the selected one, the left and right arrows move between them.
- Opens on **All**, as the page did with both filters at All.
- The tab labels are just Pending, Successful, Failed and All (your decision: "remove migration from each tab");
  deployed 14 December 2026, deploy 0AfdN00000Kr01ZSAR.
- Expected with *Test cases only* on today's showcase: Pending 11 (TQ-24 … TQ-34), Successful 18, Failed 4
  (TQ-10, TQ-11, TQ-22, TQ-23), All 33.

## 8. Quote Status filter, Status column removed (D-164)

Status: **deployed to cpq2rca on 14 December 2026 (deploy 0AfdN00000KqrBHSAZ, from validation 0AfdN00000KqvzbSAB).**

- A **Quote Status** dropdown sits beside the Account search: All, then the values of the CPQ quote's Status picklist
  (`SBQQ__Quote__c.SBQQ__Status__c`, default record type), read in the browser with `getPicklistValues`.
- The chosen value goes to the `statusFilter` parameter `getQuotes` always had (blank = all), so no Apex change.
  The status tab counts follow it, as they follow the Account search and *Test cases only*. Changing it clears the
  selection.
- The **Status** column is removed from the quote table; the Type column stays (`SBQQ__Type__c`).
- Filter row: Account search, Quote Status, the four status tabs, *Test cases only*.
- Today every showcase quote is Draft (33 of 33), so any other status lists none.
