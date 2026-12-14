r"""Showcase catalog (docs/TEST-CASES.md): seed the CPQ records behind every test case on account "MIGTEST Showcase".

    python scripts/showcase/seed.py          # seed.apex + seed_quotes.apex, then the CPQ lifecycle loop
    python scripts/showcase/seed.py --loop   # the lifecycle loop only

The loop runs advance.apex (recalc -> order -> redate -> activate -> contract, plus contract labels); when it is idle,
changes.apex (one CPQ amendment step). CPQ calculates, contracts and amends asynchronously, so the loop waits between
rounds and stops after --idle-rounds consecutive idle rounds. Every script is idempotent: a re-run continues where the
last one stopped. Runs as the sf CLI admin of alias cpq2rca (CPQ licence), never the integration user.
Clean the old data first with scripts/showcase/cleanup.py.
"""
import argparse
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

ORG = "cpq2rca"
HERE = Path(__file__).resolve().parent
SF = shutil.which("sf") or shutil.which("sf.cmd")
NETWORK = re.compile(r"fetch failed|ECONNRESET|ETIMEDOUT|ENOTFOUND|socket hang up", re.I)


def run_apex(name: str, marker: str) -> str:
    for attempt in range(1, 9):          # up to ~4 minutes of network trouble
        proc = subprocess.run([SF, "apex", "run", "--file", str(HERE / name), "--target-org", ORG],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = proc.stdout + proc.stderr
        if "Executed successfully" in out or not NETWORK.search(out):
            break
        print(f"  network error on {name} (attempt {attempt}); retrying", flush=True)
        time.sleep(30)
    if "Executed successfully" not in out:
        errors = [line for line in out.splitlines() if re.search(r"Error|Exception", line)][:3]
        raise SystemExit(f"{name} failed: {' | '.join(errors) or out[-500:]}")
    lines = [line for line in out.splitlines() if "|USER_DEBUG|" in line and marker in line]
    return re.sub(r"^.*\|ERROR\|", "", lines[-1]).strip() if lines else ""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true", help="skip seed.apex")
    parser.add_argument("--max-rounds", type=int, default=120)
    parser.add_argument("--idle-rounds", type=int, default=6)
    parser.add_argument("--wait", type=int, default=15)
    args = parser.parse_args()
    if not SF:
        raise SystemExit("sf CLI not found on PATH")
    if not args.loop:
        print(run_apex("seed.apex", "SC SEED"), flush=True)
        print(run_apex("seed_quotes.apex", "SC SEED-Q"), flush=True)      # TQ-13..TQ-23 (D-150)
        print(run_apex("seed_accounts.apex", "SC SEED-A"), flush=True)    # TQ-24..TQ-34 on four more accounts (Phase 40)
    idle = 0
    for round_no in range(1, args.max_rounds + 1):
        message = run_apex("advance.apex", "SC ADVANCE")
        if "step=idle" in message:
            change = run_apex("changes.apex", "SC CHANGES")
            message = f"{message} ; {change}"
            idle = idle + 1 if "action=idle" in change else 0
        else:
            idle = 0
        print(f"[{datetime.now():%H:%M:%S}] round {round_no}: {message}", flush=True)
        if idle >= args.idle_rounds:
            break
        time.sleep(args.wait)
    print("Done.", flush=True)


if __name__ == "__main__":
    main()
