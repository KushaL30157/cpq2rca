"""SOQL helpers for the contract pipeline: Id lists are sent in chunks (rest.query is a GET; long IN lists would
exceed the URL length - Phase 22 R10)."""
from app.migration.extract import soql_in
from app.sf import rest
from app.sf.auth import SalesforceClient

CHUNK = 150


def query_in(sf: SalesforceClient, template: str, ids) -> list[dict]:
    """template contains one '{ids}' placeholder, e.g. "SELECT Id FROM OrderItem WHERE OrderId IN {ids}"."""
    values = sorted({i for i in ids if i})
    rows: list[dict] = []
    for start in range(0, len(values), CHUNK):
        rows += rest.query(sf, template.format(ids=soql_in(values[start:start + CHUNK])))
    return rows


def lit(value: str) -> str:
    """The escaped value WITHOUT quotes, for use inside '...' in a SOQL string."""
    return soql_in([value])[2:-2]
