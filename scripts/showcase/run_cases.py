r"""Showcase catalog (docs/TEST-CASES.md): migrate the test cases the way the console does, then report the results.

    python scripts/showcase/run_cases.py contracts   # Contracts tab "Migrate Selected" on every labelled contract not yet
                                                      # migrated in place (RCA_Managed__c), except "leave unmigrated" (TQ-11's base)
    python scripts/showcase/run_cases.py quotes      # Quotes tab "Migrate Selected" on every labelled quote
    python scripts/showcase/run_cases.py report      # latest job of every labelled record, compared with CPQ
    python scripts/showcase/run_cases.py wait <id>   # wait for a batch already started, then report

Starting a batch calls the same Apex methods as the console buttons (ContractMigrationController.startContractMigration,
MigrationConsoleController.startMigration). Everything runs as the sf CLI admin of alias cpq2rca; the report only reads.
Results are also written to scripts/showcase/out/results.json.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ORG = "cpq2rca"
SF = shutil.which("sf") or shutil.which("sf.cmd")
ACCOUNT = "MIGTEST Showcase"
# quote cases: the showcase account plus the 'MIGTEST Demo ...' accounts of TQ-24..TQ-34 (Phase 40)
QUOTE_ACCOUNTS = "({p}.Name = 'MIGTEST Showcase' OR {p}.Name LIKE 'MIGTEST Demo%')"
OUT = Path(__file__).resolve().parent / "out"

START = {
    "contracts": """List<Id> ids = new List<Id>(new Map<Id, Contract>([SELECT Id FROM Contract WHERE Account.Name = 'MIGTEST Showcase'
    AND Migration_Test_Case__c != null AND Legacy_CPQ_Contract__c = null AND RCA_Managed__c = false
    AND (NOT Migration_Test_Case__c LIKE '%leave unmigrated%')]).keySet());
System.debug(LoggingLevel.ERROR, 'SC RUN batch=' + ContractMigrationController.startContractMigration(ids) + ' n=' + ids.size());""",
    "quotes": """List<Id> ids = new List<Id>(new Map<Id, SBQQ__Quote__c>([SELECT Id FROM SBQQ__Quote__c
    WHERE (SBQQ__Account__r.Name = 'MIGTEST Showcase' OR SBQQ__Account__r.Name LIKE 'MIGTEST Demo%')
    AND Migration_Test_Case__c != null AND SBQQ__Ordered__c = false]).keySet());
System.debug(LoggingLevel.ERROR, 'SC RUN batch=' + MigrationConsoleController.startMigration(ids) + ' n=' + ids.size());""",
}


NETWORK = re.compile(r"fetch failed|ECONNRESET|ETIMEDOUT|ENOTFOUND|socket hang up", re.I)


def q(soql: str) -> list[dict]:
    for _ in range(8):                       # a dropped connection is retried (reads only)
        out = subprocess.run([SF, "data", "query", "--query", soql, "--target-org", ORG, "--json"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        try:
            data = json.loads(out.stdout)
        except json.JSONDecodeError:
            data = {"status": 1, "message": out.stdout[-300:] + out.stderr[-300:]}
        if data.get("status") == 0:
            return data["result"]["records"]
        if not NETWORK.search(str(data.get("message"))):
            break
        time.sleep(30)
    raise SystemExit(f"query failed: {data.get('message')}\n{soql}")


def start(kind: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".apex", delete=False, encoding="utf-8") as f:
        f.write(START[kind])
    out = subprocess.run([SF, "apex", "run", "--file", f.name, "--target-org", ORG], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    Path(f.name).unlink()
    text = out.stdout + out.stderr
    m = re.search(r"SC RUN batch=(\w+) n=(\d+)", text)
    if not m:
        raise SystemExit(f"start failed: {text[-800:]}")
    print(f"batch {m.group(1)} started with {m.group(2)} records", flush=True)
    return m.group(1)


def wait(batch_id: str) -> None:
    for _ in range(150):
        b = q(f"SELECT Status__c, Reprice_Status__c, Type__c FROM Migration_Batch__c WHERE Id = '{batch_id}'")[0]
        done = b["Status__c"] in ("Completed", "Completed With Errors", "Dispatch Failed")
        reprice_done = b["Type__c"] != "Migration" or b["Status__c"] == "Dispatch Failed" \
            or b["Reprice_Status__c"] in ("Completed", "Completed With Errors", "Skipped")
        if done and reprice_done:
            print(f"batch {batch_id}: {b['Status__c']} / reprice {b['Reprice_Status__c']}", flush=True)
            return
        time.sleep(10)
    print(f"batch {batch_id}: still running; reporting what is there", flush=True)


def latest(jobs: list[dict], key: str) -> dict:
    by = {}
    for j in jobs:                      # ordered newest first
        by.setdefault(j[key], j)
    return by


def money(v) -> str | None:
    return None if v is None else f"{Decimal(str(v)):.2f}"


def contract_rows() -> list[dict]:
    contracts = q("SELECT Id, ContractNumber, SBQQ__Quote__c, Migration_Test_Case__c FROM Contract "
                  f"WHERE Account.Name = '{ACCOUNT}' AND Migration_Test_Case__c != null AND Legacy_CPQ_Contract__c = null "
                  "ORDER BY Migration_Test_Case__c")
    jobs = latest(q("SELECT CPQ_Contract__c, Name, Status__c, Stage__c, Error_Code__c, Error_Message__c, Amount_Variance__c, "
                    "Order_Count__c, Asset_Count__c, RCA_Contract__c, RCA_Contract__r.ContractNumber FROM Migration_Job__c "
                    f"WHERE CPQ_Contract__r.Account.Name = '{ACCOUNT}' ORDER BY CreatedDate DESC"), "CPQ_Contract__c")
    cpq_by_quote, cpq_by_master, rca_by_contract = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
    for o in q("SELECT TotalAmount, SBQQ__Quote__c, SBQQ__Quote__r.SBQQ__MasterContract__c FROM Order "
               f"WHERE Account.Name = '{ACCOUNT}' AND Status = 'Activated' AND Legacy_CPQ_Order__c = null"):
        cpq_by_quote[o["SBQQ__Quote__c"]] += Decimal(str(o["TotalAmount"]))
        master = (o.get("SBQQ__Quote__r") or {}).get("SBQQ__MasterContract__c")
        if master:
            cpq_by_master[master] += Decimal(str(o["TotalAmount"]))
    for o in q(f"SELECT TotalAmount, ContractId FROM Order WHERE Legacy_CPQ_Order__c != null AND Account.Name = '{ACCOUNT}'"):
        rca_by_contract[o["ContractId"]] += Decimal(str(o["TotalAmount"]))
    rows = []
    for c in contracts:
        j = jobs.get(c["Id"], {})
        cpq = cpq_by_quote[c["SBQQ__Quote__c"]] + cpq_by_master[c["Id"]]
        rca = rca_by_contract.get(j.get("RCA_Contract__c")) if j.get("RCA_Contract__c") else None
        rows.append({"case": c["Migration_Test_Case__c"], "cpq": c["ContractNumber"], "job": j.get("Name"),
                     "status": j.get("Status__c") or "Not migrated", "stage": j.get("Stage__c"), "code": j.get("Error_Code__c"),
                     "message": j.get("Error_Message__c"), "variance": j.get("Amount_Variance__c"),
                     "rca": (j.get("RCA_Contract__r") or {}).get("ContractNumber"), "orders": j.get("Order_Count__c"),
                     "assets": j.get("Asset_Count__c"), "cpqTotal": money(cpq), "rcaTotal": money(rca)})
    return rows


def quote_rows() -> list[dict]:
    quotes = q("SELECT Id, Name, SBQQ__Type__c, SBQQ__Ordered__c, SBQQ__NetAmount__c, Migration_Test_Case__c FROM SBQQ__Quote__c "
               f"WHERE {QUOTE_ACCOUNTS.format(p='SBQQ__Account__r')} AND Migration_Test_Case__c != null "
               "ORDER BY Migration_Test_Case__c")
    jobs = latest(q("SELECT CPQ_Quote__c, Name, Status__c, Stage__c, Error_Code__c, Error_Message__c, Reprice_Status__c, "
                    "Reprice_Error__c, RCA_Quote__c FROM Migration_Job__c "
                    f"WHERE {QUOTE_ACCOUNTS.format(p='CPQ_Quote__r.SBQQ__Account__r')} ORDER BY CreatedDate DESC"),
                  "CPQ_Quote__c")
    rca = {r["Id"]: r for r in q(f"SELECT Id, QuoteNumber, TotalPrice FROM Quote WHERE {QUOTE_ACCOUNTS.format(p='Account')}")}
    rows = []
    for c in quotes:
        if c.get("SBQQ__Ordered__c"):       # D-156: never listed or migrated as a quote (an older job may still exist)
            rows.append({"case": c["Migration_Test_Case__c"], "cpq": c["Name"], "type": c["SBQQ__Type__c"], "job": None,
                         "status": "Not listed (ordered)", "stage": None, "code": None, "message": None, "reprice": None,
                         "repriceError": None, "cpqTotal": money(c["SBQQ__NetAmount__c"]), "rca": None, "rcaTotal": None})
            continue
        j = jobs.get(c["Id"], {})
        r = rca.get(j.get("RCA_Quote__c")) or {}
        rows.append({"case": c["Migration_Test_Case__c"], "cpq": c["Name"], "type": c["SBQQ__Type__c"], "job": j.get("Name"),
                     "status": j.get("Status__c") or "Not migrated", "stage": j.get("Stage__c"), "code": j.get("Error_Code__c"),
                     "message": j.get("Error_Message__c"), "reprice": j.get("Reprice_Status__c"),
                     "repriceError": j.get("Reprice_Error__c"), "cpqTotal": money(c["SBQQ__NetAmount__c"]),
                     "rca": r.get("QuoteNumber"), "rcaTotal": money(r.get("TotalPrice"))})
    return rows


def report() -> None:
    OUT.mkdir(exist_ok=True)
    data = {"contracts": contract_rows(), "quotes": quote_rows()}
    (OUT / "results.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    for kind, rows in data.items():
        print(f"\n{kind.upper()}")
        for r in rows:
            extra = f"variance={r['variance']}" if kind == "contracts" else f"reprice={r['reprice']}"
            print(f"{r['case'][:58]:<58} {r['cpq']:<10} {r['status']:<12} {r['code'] or '':<27} cpq={r['cpqTotal']} "
                  f"rca={r['rcaTotal']} {extra} -> {r['rca'] or '-'}  {(r['message'] or r.get('repriceError') or '')[:240]}")
    print(f"\nwritten {OUT / 'results.json'}")


def main() -> None:
    kind = sys.argv[1] if len(sys.argv) > 1 else "report"
    if kind in START:
        wait(start(kind))
    elif kind == "wait":                     # a batch already started, e.g. after the watcher lost its connection
        wait(sys.argv[2])
    report()


if __name__ == "__main__":
    main()
