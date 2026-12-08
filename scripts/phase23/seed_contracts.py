"""Phase 23: seed the CPQ contract fixtures in cpq2rca through the real CPQ flow (D-114).

1. With --seed: run phase23_catalog.apex and phase23_seed_quotes.apex (products, one primary quote per fixture).
2. Loop: phase23_advance.apex (recalc -> order -> activate -> contract); when it is idle, phase23_changes.apex
   (amend / renew). CPQ calculates, contracts and amends asynchronously, so the loop waits between rounds and stops
   after --idle-rounds consecutive rounds with nothing to do, or after --max-rounds.
Every Apex script is idempotent, so a re-run continues where the last one stopped. Runs as the sf CLI user of the
`cpq2rca` alias (an admin with a CPQ licence), never the integration user.

    python scripts/phase23/seed_contracts.py --seed
    python scripts/phase23/seed_contracts.py            # continue the lifecycle only
"""
import argparse
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

ORG = "cpq2rca"
APEX = Path(__file__).resolve().parents[1] / "apex"
SF = shutil.which("sf") or shutil.which("sf.cmd")


NETWORK = re.compile(r"fetch failed|ECONNRESET|ETIMEDOUT|ENOTFOUND|socket hang up", re.I)


def run_apex(name: str, marker: str) -> str:
    for attempt in range(1, 4):
        proc = subprocess.run([SF, "apex", "run", "--file", str(APEX / name), "--target-org", ORG],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = proc.stdout + proc.stderr
        # A dropped connection is retried: every script is idempotent, so a re-run after an unknown outcome is safe.
        if "Executed successfully" in out or not NETWORK.search(out):
            break
        print(f"  network error on {name} (attempt {attempt}); retrying", flush=True)
        time.sleep(10)
    if "Executed successfully" not in out:
        errors = [line for line in out.splitlines() if re.search(r"Error|Exception", line)][:3]
        raise SystemExit(f"{name} failed: {' | '.join(errors) or out[-500:]}")
    lines = [line for line in out.splitlines() if "|USER_DEBUG|" in line and marker in line]
    return re.sub(r"^.*\|ERROR\|", "", lines[-1]).strip() if lines else ""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--max-rounds", type=int, default=90)
    parser.add_argument("--idle-rounds", type=int, default=6)
    parser.add_argument("--wait", type=int, default=15)
    parser.add_argument("--changes", nargs="+", default=["phase23_changes.apex"],
                        help="change scripts run when advance is idle (Phase 30: phase30_changes.apex)")
    args = parser.parse_args()
    if not SF:
        raise SystemExit("sf CLI not found on PATH")
    if args.seed:
        print(run_apex("phase23_catalog.apex", "P23 CATALOG"), flush=True)
        print(run_apex("phase23_seed_quotes.apex", "P23 SEED created"), flush=True)
    idle = 0
    for round_no in range(1, args.max_rounds + 1):
        message = run_apex("phase23_advance.apex", "P23 ADVANCE")
        if "step=idle" in message:
            results = [run_apex(name, "CHANGES action=") for name in args.changes]
            message = f"{message} ; {' ; '.join(results)}"
            idle = idle + 1 if all("action=idle" in r for r in results) else 0
        else:
            idle = 0
        print(f"[{datetime.now():%H:%M:%S}] round {round_no}: {message}", flush=True)
        if idle >= args.idle_rounds:
            break
        time.sleep(args.wait)
    print("Done. Run scripts\\phase23\\Get-ContractProfile.ps1 to see the resulting lineage.", flush=True)


if __name__ == "__main__":
    main()
