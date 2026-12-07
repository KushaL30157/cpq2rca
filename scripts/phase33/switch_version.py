r"""Phase 33: choose the active version of RLM_DefaultPricingProcedure (admin sf CLI login, org cpq2rca).

    python scripts/phase33/switch_version.py status
    python scripts/phase33/switch_version.py v3      # Phase 33 pricing, pin per unit (D-148)
    python scripts/phase33/switch_version.py v2      # Phase 33 pricing, pin per line (wrong when RCA splits a line)
    python scripts/phase33/switch_version.py v1      # roll back to the original procedure

The active version is deactivated first, then the new one activated. If activation fails, the old one is reactivated.
"""
import json
import shutil
import subprocess
import sys

SF = shutil.which("sf") or shutil.which("sf.cmd")
ORG = "cpq2rca"
NAMES = {f"v{n}": f"RLM_DefaultPricingProcedure_V{n}" for n in (1, 2, 3)}


def sf(*args) -> dict:
    out = subprocess.run([SF, *args, "--target-org", ORG, "--json"], capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)


def versions() -> dict[str, dict]:
    rows = sf("data", "query", "--query", "SELECT Id, ApiName, IsActive FROM ExpressionSetVersion "
              "WHERE ApiName LIKE 'RLM_DefaultPricingProcedure_V%'")["result"]["records"]
    return {r["ApiName"]: r for r in rows}


def set_active(record_id: str, active: bool) -> bool:
    r = sf("data", "update", "record", "--sobject", "ExpressionSetVersion", "--record-id", record_id,
           "--values", f"IsActive={'true' if active else 'false'}")
    if r.get("status") != 0:
        print("  failed:", r.get("message"))
    return r.get("status") == 0


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "status"
    v = versions()
    if target in NAMES:
        new = v[NAMES[target]]
        active = [r for r in v.values() if r["IsActive"] and r["Id"] != new["Id"]]
        if new["IsActive"] and not active:
            print(f"{target} is already the active version")
        else:
            for old in active:
                set_active(old["Id"], False)
            if not set_active(new["Id"], True):
                for old in active:
                    print("activation failed; reactivating", old["ApiName"])
                    set_active(old["Id"], True)
        v = versions()
    for name, r in sorted(v.items()):
        print(f"{name}: {'ACTIVE' if r['IsActive'] else 'inactive'}")


if __name__ == "__main__":
    main()
