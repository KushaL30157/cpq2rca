r"""Showcase catalog: read-only preview of what the quote migration will do with each labelled CPQ quote.

    migration-service\.venv\Scripts\python.exe scripts\showcase\preview_quotes.py

Lists the labelled quotes of account "MIGTEST Showcase" (as the sf CLI admin: the integration user can't read the label),
then extracts and validates them exactly as the worker does, as the integration user: shape key, hold reason or
"would migrate", plus any missing target access. Amendment quotes go to the Phase 34 path, which is not previewed here.
Writes nothing. Replaces scripts/phase19/verify_fixtures.py (D-150).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))

from app.core.config import get_settings  # noqa: E402
from app.migration.extract import CapabilityCache, extract  # noqa: E402
from app.migration.load_plan import target_access_errors  # noqa: E402
from app.migration.transform import transform_phase19  # noqa: E402
from app.migration.validate import validate_phase19  # noqa: E402
from app.sf.bulk import BulkClient  # noqa: E402

SF = shutil.which("sf") or shutil.which("sf.cmd")


def labelled_quotes() -> dict[str, str]:
    out = subprocess.run([SF, "data", "query", "--target-org", "cpq2rca", "--json", "--query",
                          "SELECT Id, Migration_Test_Case__c FROM SBQQ__Quote__c WHERE (SBQQ__Account__r.Name = 'MIGTEST Showcase' "
                          "OR SBQQ__Account__r.Name LIKE 'MIGTEST Demo%') "
                          "AND Migration_Test_Case__c != null"], capture_output=True, text=True, encoding="utf-8")
    return {r["Id"]: r["Migration_Test_Case__c"] for r in json.loads(out.stdout)["result"]["records"]}


def main() -> None:
    labels = labelled_quotes()
    if not labels:
        raise SystemExit("No labelled showcase quotes found")
    settings = get_settings()
    bulk = BulkClient()
    caps = CapabilityCache(bulk.sf)
    data = extract(bulk, list(labels), caps, settings)
    for qid in sorted(labels, key=labels.get):
        source = data.quotes.get(qid)
        if source is None:
            print(f"{labels[qid]:<62} | not readable by the integration user")
            continue
        if source.get("SBQQ__Type__c") == "Amendment" and settings.quote_amendment_enabled:
            print(f"{labels[qid]:<62} | {source['Name']} | Amendment quote -> Phase 34 path (not previewed)")
            continue
        check = validate_phase19(source, data.lines.get(qid, []), data, settings)
        result = check.error_message() if not check.ok else ""
        if check.ok:
            result = ", ".join(target_access_errors(transform_phase19(source, check, "PREVIEW"), caps)) or "would migrate"
        print(f"{labels[qid]:<62} | {source['Name']} | {check.shape or '-'} | {result}")


if __name__ == "__main__":
    main()
