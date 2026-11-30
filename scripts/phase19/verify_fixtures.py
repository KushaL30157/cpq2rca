"""Use the integration identity to preview Phase 19 fixture plans or run a prepared fixture batch."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "migration-service"))

from app.api.schemas import MigrationRequest, SF_ID
from app.core.config import Settings
from app.migration.extract import CapabilityCache, extract, soql_in
from app.migration.load_plan import target_access_errors
from app.migration.transform import transform_phase19
from app.migration.validate import validate_phase19
from app.sf import rest
from app.sf.bulk import BulkClient
from app.workers import tasks


def main():
    import re

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-id", help="Explicitly run one tagged fixture batch prepared by the admin")
    parser.add_argument("--tag", default="MIGTEST Phase 19", help="Exact fixture cohort prefix")
    args = parser.parse_args()
    if not re.fullmatch(r"MIGTEST Phase 19(?: [A-Za-z0-9]+)?", args.tag):
        parser.error("Use a Phase 19 fixture tag")
    settings = Settings(phase19_enabled=True)
    bulk = BulkClient()
    sf = bulk.sf
    if sf.auth.token().org_id[:15] != "00DdN000012SXAg":
        parser.error("Fixtures are restricted to cpq2rca")
    rows = rest.query(sf, "SELECT Id, Name, SBQQ__BillingName__c FROM SBQQ__Quote__c "
                         "WHERE SBQQ__Account__r.Name = 'MIGTEST Phase 19' "
                         f"AND SBQQ__BillingName__c LIKE '{args.tag} %'")
    if args.tag == "MIGTEST Phase 19":
        rows = [row for row in rows if " " not in row["SBQQ__BillingName__c"][len(args.tag) + 1:]]
    labels = {row["Id"]: row["SBQQ__BillingName__c"] for row in rows}
    if not labels:
        parser.error("No tagged Phase 19 CPQ fixtures found")

    if args.batch_id:
        if not re.fullmatch(SF_ID, args.batch_id):
            parser.error("Invalid Salesforce batch ID")
        jobs = rest.query(sf, f"SELECT Id, CPQ_Quote__c, Status__c, Attempt__c FROM Migration_Job__c "
                             f"WHERE Migration_Batch__c IN {soql_in([args.batch_id])}")
        if not jobs or any(row["CPQ_Quote__c"] not in labels or row["Status__c"] != "Queued" for row in jobs):
            parser.error("The batch must contain only queued Phase 19 fixtures")
        labels = {row["CPQ_Quote__c"]: labels[row["CPQ_Quote__c"]] for row in jobs}

    caps = CapabilityCache(sf)
    data = extract(bulk, list(labels), caps, settings)
    for qid, source in sorted(data.quotes.items(), key=lambda pair: labels[pair[0]]):
        lines = data.lines.get(qid, [])
        check = validate_phase19(source, lines, data, settings)
        if check.shape:
            settings.phase19_verified_shapes.add(check.shape)
            check = validate_phase19(source, lines, data, settings)
        errors = check.error_message()
        if check.ok:
            access = target_access_errors(transform_phase19(source, check, "PREVIEW"), caps)
            errors = ", ".join(access)
        print(f"{labels[qid]} | {source['Name']} | {check.shape} | {errors or 'Preflight passed'}")
    if args.batch_id:
        request = MigrationRequest(batchId=args.batch_id, orgId="00DdN000012SXAgUAO", requestedBy="fixture",
                                   jobs=[{"jobId": row["Id"], "cpqQuoteId": row["CPQ_Quote__c"],
                                          "attempt": int(row["Attempt__c"])} for row in jobs])
        tasks.get_settings = lambda: settings
        tasks.run_batch(request, "phase19-fixture")
        for row in rest.query(sf, "SELECT CPQ_Quote__c, Status__c, Error_Code__c, Error_Message__c, "
                                  "Reprice_Status__c, Reprice_Error__c FROM Migration_Job__c "
                                  f"WHERE Migration_Batch__c IN {soql_in([args.batch_id])}"):
            print(labels[row["CPQ_Quote__c"]], row["Status__c"], row["Error_Code__c"],
                  row["Error_Message__c"], row["Reprice_Status__c"], row["Reprice_Error__c"])


if __name__ == "__main__":
    main()
