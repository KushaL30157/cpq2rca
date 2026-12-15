r"""Showcase: delete old migration test data in cpq2rca (user decision 2026-12-07: "delete + hide").

    python scripts/showcase/cleanup.py            # dry run: counts only
    python scripts/showcase/cleanup.py --delete   # delete
    python scripts/showcase/cleanup.py --delete --showcase   # delete the showcase account's records instead (to re-seed it)

Scope: accounts named 'MIGTEST%' except the showcase ('MIGTEST Showcase' and, since Phase 40, the 'MIGTEST Demo ...'
accounts of TQ-24..TQ-34; the catalog, docs/TEST-CASES.md), plus the migration's own
tracking records (all Migration_Job__c / Migration_Batch__c). Records of other accounts are never touched.
Deletes in chunks with allOrNone = false: Salesforce refuses activated orders, contracts with activated orders and
RCA contracts with assets; those stay and are counted as "kept" (the console's "Test cases only" filter hides them).
Deleted records go to the Recycle Bin (recoverable for 15 days). Runs as the sf CLI admin of alias cpq2rca.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ORG = "cpq2rca"
SF = shutil.which("sf") or shutil.which("sf.cmd")
# The showcase = 'MIGTEST Showcase' plus the 'MIGTEST Demo ...' accounts of TQ-24..TQ-34 (Phase 40, seed_accounts.apex)
# {a} = the path to the account: "Account" on Order/Contract/Opportunity/Quote, "SBQQ__Account__r" on a CPQ quote
SHOWCASE = "({a}.Name = 'MIGTEST Showcase' OR {a}.Name LIKE 'MIGTEST Demo%')"
# relationship filter (a sub-select on Quote.AccountId fails)
# (SOQL has no NOT (a OR b): spelled out)
MIG = "Account.Name LIKE 'MIGTEST%' AND Account.Name != 'MIGTEST Showcase' AND (NOT Account.Name LIKE 'MIGTEST Demo%')"
if "--showcase" in sys.argv:                     # only the showcase accounts (Accounts and Contact stay, seed.py re-uses them)
    MIG = SHOWCASE.format(a="Account")
QMIG = MIG.replace("Account.", "SBQQ__Account__r.")
# --showcase: only the jobs of the showcase records, and batches left without jobs; otherwise every job and batch
JOBS = (f"({SHOWCASE.format(a='CPQ_Quote__r.SBQQ__Account__r')} OR {SHOWCASE.format(a='CPQ_Contract__r.Account')})"
        if "--showcase" in sys.argv else "Id != null")
BATCHES = ("Id NOT IN (SELECT Migration_Batch__c FROM Migration_Job__c)" if "--showcase" in sys.argv else "Id != null")
# (label, sObject, filter, chunk, CPQ triggers off) - in dependency order
CATEGORIES = [
    ("migration jobs", "Migration_Job__c", JOBS, 200, False),
    ("migration batches", "Migration_Batch__c", BATCHES, 200, False),
    ("migrated RCA quotes", "Quote", f"Legacy_Quote__c != null AND {MIG}", 50, False),
    ("migrated RCA Draft orders", "Order", f"Legacy_CPQ_Order__c != null AND Status = 'Draft' AND {MIG}", 50, False),
    ("migrated RCA contracts", "Contract", f"Legacy_CPQ_Contract__c != null AND {MIG}", 50, False),
    ("CPQ quotes", "SBQQ__Quote__c", QMIG, 100, True),
    ("CPQ Draft orders", "Order", f"Legacy_CPQ_Order__c = null AND Status = 'Draft' AND {MIG}", 50, True),
    ("CPQ contracts", "Contract", f"Legacy_CPQ_Contract__c = null AND {MIG}", 50, True),
    ("opportunities", "Opportunity", MIG, 100, True),
    ("other RCA quotes", "Quote", MIG, 50, False),
]

APEX = """System.assert(UserInfo.getOrganizationId().startsWith('00DdN000012SXAg'), 'Run only in cpq2rca');
List<SObject> rows = Database.query('SELECT Id FROM {obj} WHERE {where} AND Id > \\'{cursor}\\' ORDER BY Id LIMIT {chunk}');
Integer ok = 0, kept = 0; String why = '';
if ({cpq}) {{ SBQQ.TriggerControl.disable(); }}
try {{
    for (Database.DeleteResult r : Database.delete(rows, false)) {{
        if (r.isSuccess()) {{ ok++; }} else {{ kept++; if (why == '') {{ why = r.getErrors()[0].getMessage().left(160); }} }}
    }}
}} finally {{ if ({cpq}) {{ SBQQ.TriggerControl.enable(); }} }}
System.debug(LoggingLevel.ERROR, 'SC CLEAN ' + JSON.serialize(new Map<String, Object>{{'n' => rows.size(), 'ok' => ok,
    'kept' => kept, 'why' => why, 'last' => rows.isEmpty() ? '' : String.valueOf(rows[rows.size() - 1].Id)}}));
"""


def apex(code: str) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".apex", delete=False, encoding="utf-8") as f:
        f.write(code)
    out = subprocess.run([SF, "apex", "run", "--file", f.name, "--target-org", ORG], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    Path(f.name).unlink()
    text = out.stdout + out.stderr
    m = re.findall(r"SC CLEAN (\{.*\})", text)
    if not m:
        raise SystemExit(f"apex failed: {text[-800:]}")
    return json.loads(m[-1])


def count(obj: str, where: str) -> int:
    out = subprocess.run([SF, "data", "query", "--query", f"SELECT COUNT() FROM {obj} WHERE {where}", "--target-org", ORG,
                          "--json"], capture_output=True, text=True, encoding="utf-8")
    return json.loads(out.stdout)["result"]["totalSize"]


def main():
    delete = "--delete" in sys.argv
    for label, obj, where, chunk, cpq in CATEGORIES:
        if not delete:
            print(f"{label:<28} {count(obj, where):>5}", flush=True)
            continue
        cursor, ok, kept, why = "", 0, 0, ""
        while True:
            r = apex(APEX.format(obj=obj, where=where.replace("'", "\\'"), cursor=cursor, chunk=chunk, cpq="true" if cpq else "false"))
            ok, kept, why = ok + r["ok"], kept + r["kept"], why or r["why"]
            if r["n"] < chunk:
                break
            cursor = r["last"]
        print(f"{label:<28} deleted {ok:>5}  kept {kept:>4}  {why}", flush=True)


if __name__ == "__main__":
    main()
