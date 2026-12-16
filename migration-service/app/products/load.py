"""Apply the approved plan in stage order with recoverable Bulk and atomic REST writes."""
from collections import defaultdict, deque
from itertools import groupby

from app.contracts.soql import query_in
from app.migration.values import fmt, number
from app.sf.bulk import BulkClient, BulkJobError

from .ledger import BULK_DONE_TITLE, BULK_TITLE, MutationRejected

NATURAL_KEYS = {
    "Product2": ("Legacy_CPQ_Product__c",),
    "ProductSellingModel": ("SellingModelType", "PricingTerm", "PricingTermUnit"),
    "ProductSellingModelOption": ("Product2Id", "ProductSellingModelId"),
    "ProductComponentGroup": ("ParentProductId", "Code"),
    "ProductRelatedComponent": ("ParentProductId", "ChildProductId", "ProductComponentGroupId"),
    "ProductCatalog": ("Name", "CatalogType"),
    "ProductCategory": ("CatalogId", "Name", "ParentCategoryId"),
    "ProductCategoryProduct": ("ProductId", "ProductCategoryId"),
    "Pricebook2": ("Name",),
    "PricebookEntry": ("Product2Id", "Pricebook2Id", "ProductSellingModelId", "CurrencyIsoCode"),
}


def identity(obj, fields):
    def value(name):
        raw = fields.get(name)
        if name == "PricingTerm":
            return fmt(number(raw)) or ""
        if name in {"Name", "Code"}:
            return str(raw or "").casefold()
        return str(raw or "")
    return tuple(value(name) for name in NATURAL_KEYS[obj])


def target_rows(sf, obj, ids, fields):
    cols = ", ".join(sorted({"Id", *fields} - {"attributes"}))
    return query_in(sf, f"SELECT {cols} FROM {obj} WHERE Id IN {{ids}}", ids)


def existing_identities(sf, obj, fields):
    key_fields = NATURAL_KEYS[obj]
    if obj == "PricebookEntry" and not any("CurrencyIsoCode" in row for row in fields):
        key_fields = tuple(name for name in key_fields if name != "CurrencyIsoCode")
    primary = key_fields[0]
    query = f"SELECT Id, {', '.join(key_fields)} FROM {obj} WHERE {primary} IN {{ids}}"
    return {identity(obj, row) for row in query_in(sf, query, [row.get(primary) for row in fields])}


def resolve(values, ids):
    resolved = {}
    for name, value in values.items():
        if isinstance(value, dict):
            ref = value["ref"]
            if ref not in ids:
                raise KeyError(ref)
            value = ids[ref]
        resolved[name] = value
    return resolved


def bundle_parents(preview):
    parents = defaultdict(set)
    for row in preview["products"]:
        for option in row["source"]["options"]:
            child = option.get("SBQQ__OptionalSKU__c")
            if child:
                parents[child].add(row["sourceId"])
    return parents


class Loader:
    def __init__(self, sf, ledger, preview, *, bulk_min_rows=10, bulk=None):
        self.sf, self.ledger, self.preview = sf, ledger, preview
        self.bulk = bulk or BulkClient(sf)
        self.bulk_min_rows = bulk_min_rows
        self.changes = {row["key"]: row for row in preview["records"]}
        self.ids = {}
        self.failures = {}
        self.failed_products = set()
        self.parents = bundle_parents(preview)
        self.bulk_jobs = set()

    def fail(self, change, code, detail):
        self.failures[change["key"]] = {"code": code, "message": detail, "owners": change["owners"]}
        queue = deque(change["owners"])
        while queue:
            product = queue.popleft()
            if product not in self.failed_products:
                self.failed_products.add(product)
                queue.extend(sorted(self.parents[product]))

    def recover_bulk(self):
        """Reconcile each durable ingest journal before sending any new catalog writes."""
        done = {row["Title"].removeprefix(BULK_DONE_TITLE) for row in self.ledger.versions(BULK_DONE_TITLE)}
        for version in self.ledger.versions(BULK_TITLE):
            job_id = version["Title"].removeprefix(BULK_TITLE)
            if version["Title"].startswith(BULK_DONE_TITLE):
                continue
            self.bulk_jobs.add(job_id)
            if job_id in done:
                continue
            manifest = self.ledger.download(version["Id"])
            if manifest["planHash"] != self.preview["planHash"] or manifest["jobId"] != job_id:
                raise RuntimeError("Bulk manifest does not match the approved plan")
            writes = [(self.changes[key], fields) for key, fields in manifest["writes"]]
            self.record_bulk(self.bulk.recover_ingest(job_id), writes, recovering=True)

    def record_bulk(self, result, writes, *, recovering=False):
        obj = writes[0][0]["object"]
        expected = {identity(obj, fields): change for change, fields in writes}
        successes, observed = [], set()
        for rows, success in ((result.successful, True), (result.failed, False), (result.unprocessed, False)):
            for raw in rows:
                key = identity(obj, raw)
                if key not in expected or key in observed or (success and not raw.get("sf__Id")):
                    raise RuntimeError(f"Bulk result {result.job_id} could not be reconciled safely")
                observed.add(key)
                change = expected[key]
                if success:
                    successes.append((change, raw["sf__Id"]))
                elif not recovering:
                    self.fail(change, "BULK_RECORD_FAILED", raw.get("sf__Error") or "Bulk row was unprocessed")
        # Persist every authoritative success before handling the incomplete result.
        self.ledger.commit(successes)
        self.ids.update((row["key"], record_id) for row, record_id in successes)
        if len(observed) != len(expected) and not (result.state == "Aborted" and not observed):
            raise RuntimeError(f"Bulk job {result.job_id} did not return an outcome for every row")
        self.ledger.upload(BULK_DONE_TITLE + result.job_id, {"jobId": result.job_id, "planHash": self.preview["planHash"]})

    def insert_bulk(self, obj, writes):
        keys = [identity(obj, fields) for _, fields in writes]
        if len(set(keys)) != len(keys):
            raise RuntimeError(f"Duplicate {obj} natural keys in the approved chunk")

        def started(job_id):
            self.bulk_jobs.add(job_id)
            self.ledger.upload(BULK_TITLE + job_id, {
                "jobId": job_id, "planHash": self.preview["planHash"],
                "writes": [[change["key"], fields] for change, fields in writes],
            })

        try:
            result = self.bulk.ingest(obj, "insert", [fields for _, fields in writes], on_started=started)
        except BulkJobError:
            # The manifest is durable. Resume can distinguish processing, failure and complete results.
            raise
        except RuntimeError as exc:
            message = str(exc)
            if "POST " in message and "/jobs/ingest:" in message and any(
                code in message for code in ("InvalidEntity", "INVALID_TYPE", "not supported")
            ):
                return False
            raise
        self.record_bulk(result, writes)
        return True

    def _creates(self, obj, writes):
        collisions = existing_identities(self.sf, obj, [fields for _, fields in writes])
        ready = []
        for change, fields in writes:
            if identity(obj, fields) in collisions:
                self.fail(change, "UNEXPECTED_TARGET", "A natural-key match appeared after preview. Review this target.")
            else:
                ready.append((change, fields))
        # Keep ingest files bounded. Staging order supplies all parent references.
        for start in range(0, len(ready), 2000):
            chunk = ready[start:start + 2000]
            if len(chunk) < self.bulk_min_rows or not self.insert_bulk(obj, chunk):
                for change, fields in chunk:
                    if not self._blocked(change):
                        self._mutate(change, fields)

    def _blocked(self, change):
        return bool(change["owners"]) and set(change["owners"]) <= self.failed_products

    def _mutate(self, change, fields):
        before = None
        if change["action"] == "update":
            field_names = fields.keys() - {"Id"}
            matches = target_rows(self.sf, change["object"], [fields["Id"]], field_names)
            if len(matches) != 1:
                self.fail(change, "TARGET_MISSING", "The planned update target no longer exists")
                return
            before = {name: matches[0].get(name) for name in field_names}
        try:
            self.ids[change["key"]] = self.ledger.mutate(change, fields, before)
        except MutationRejected as exc:
            self.fail(change, "CATALOG_WRITE_REJECTED", str(exc))

    def apply(self):
        self.recover_bulk()
        ordered = sorted(self.changes.values(), key=lambda row: (row["stage"], row["key"]))
        for _, group in groupby(ordered, key=lambda row: row["stage"]):
            creates = defaultdict(list)
            references = []
            for change in group:
                known = self.ledger.get(change)
                if known:
                    if known["Action__c"] == "Rolled Back":
                        raise RuntimeError("A rolled-back batch cannot be resumed")
                    if known["Target_Id__c"]:
                        self.ids[change["key"]] = known["Target_Id__c"]
                    continue
                if self._blocked(change):
                    continue
                try:
                    values = resolve(change["fields"], self.ids)
                except KeyError as exc:
                    self.fail(change, "DEPENDENCY_FAILED", f"Missing resolved dependency {exc.args[0]}")
                    continue
                action = change["action"]
                if action == "create":
                    creates[change["object"]].append((change, values))
                elif action == "update":
                    self._mutate(change, values)
                else:
                    target = change["target_id"] or values.get("Id")
                    if target:
                        self.ids[change["key"]] = target
                    references.append((change, target))
            self.ledger.commit(references)
            for obj, writes in creates.items():
                self._creates(obj, [entry for entry in writes if not self._blocked(entry[0])])
        return self
