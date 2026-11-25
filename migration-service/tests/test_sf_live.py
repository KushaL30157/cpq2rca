"""Phase 9: basic positive-flow LIVE test against cpq2rca as the integration user (D-50).
Run:  .venv\\Scripts\\python -m pytest -m live
Needs migration-service/.env (see .env.example). Creates one SPIKE quote and deletes it again."""
import pytest

from app.sf.auth import SalesforceAuth, SalesforceClient
from app.sf.bulk import BulkClient
from app.sf.rest import patch_records

pytestmark = pytest.mark.live
EXPECTED_ORG = "00DdN000012SXAg"
SPIKE_KEY = "SPIKEQ000000000009"


@pytest.fixture(scope="module")
def sf():
    client = SalesforceClient(SalesforceAuth())
    org = client.auth.token().org_id
    assert org.startswith(EXPECTED_ORG), f"connected to the wrong org: {org}"
    return client


def test_jwt_login(sf):
    tok = sf.auth.token()
    assert tok.access_token and tok.instance_url.endswith("cpq2rca-dev-ed.develop.my.salesforce.com")


def test_bulk_query_migtest_quotes(sf):
    rows, job_id = BulkClient(sf).query(
        "SELECT Id, Name, SBQQ__BillingName__c, SBQQ__NetAmount__c FROM SBQQ__Quote__c WHERE SBQQ__Account__r.Name = 'MIGTEST Account'")
    assert job_id
    assert sorted(r["SBQQ__BillingName__c"] for r in rows) == [f"MIGTEST Q{i}" for i in range(1, 6)]


def test_bulk_upsert_rest_patch_bulk_delete(sf):
    bulk = BulkClient(sf)
    pb, _ = bulk.query("SELECT Id FROM Pricebook2 WHERE IsStandard = true")

    up = bulk.ingest("Quote", "upsert", [{"Legacy_Quote__c": SPIKE_KEY, "Name": "SPIKE Phase9 live test",
                                           "Pricebook2Id": pb[0]["Id"], "IsMigrated__c": "false"}], external_id="Legacy_Quote__c")
    assert up.state == "JobComplete" and len(up.successful) == 1, up.failed
    quote_id = up.by_key("Legacy_Quote__c")[SPIKE_KEY]["sf__Id"]

    try:
        res = patch_records(sf, "Quote", [{"Id": quote_id, "Payment_Term__c": "Net 15"}])
        assert res[0]["success"], res
    finally:
        rm = bulk.ingest("Quote", "delete", [{"Id": quote_id}])
        assert len(rm.successful) == 1, rm.failed

    left, _ = bulk.query(f"SELECT Id FROM Quote WHERE Legacy_Quote__c = '{SPIKE_KEY}'")
    assert left == []
